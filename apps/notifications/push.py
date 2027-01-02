"""Web Push for signed-in devices. Messages never contain customer or order details."""

import base64
import json
import logging
from urllib.parse import urlsplit

import requests
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from pywebpush import WebPushException, webpush

from core.actors import Actor
from core.crypto import keyed_digest, seal, unseal
from core.errors import check
from core.ratelimit import limit
from core.tenancy import require_brand

from .models import PushDevice, PushKey

log = logging.getLogger(__name__)
HOSTS = {"fcm.googleapis.com", "updates.push.services.mozilla.com", "web.push.apple.com"}
SUFFIXES = (".push.apple.com", ".notify.windows.com")
NOTICES = {
    # action: (title, body, page, roles besides the owner)
    "new_order": ("New order", "A new order is ready for shipping.", "orders", "dispatch"),
    "verify": ("Ready to pack", "A verified order is waiting.", "packing", "dispatch"),
    "ndr": ("Delivery needs attention", "Review the latest delivery issue.", "ndr", "dispatch"),
    "problem": (
        "Parcel problem",
        "The courier lost, damaged or cancelled a parcel.",
        "alerts",
        "dispatch",
    ),
    "open_case": ("New return case", "Open Returns to review it.", "returns", "returns"),
    "receive": ("Return inspected", "Review any refund due.", "returns", ""),
    "deliver": ("Delivery completed", "Review the settlement status.", "finance", ""),
}
AUDIENCE = {
    "dispatch": ["Owner", "Operations", "Fulfilment"],
    "returns": ["Owner", "Operations", "Returns"],
    "": ["Owner"],
}


def keys() -> PushKey:
    found = PushKey.objects.filter(pk=1).first()
    if found:
        return found
    pair = ec.generate_private_key(ec.SECP256R1())
    raw = pair.private_numbers().private_value.to_bytes(32, "big")
    point = pair.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)

    def b64(value: bytes) -> str:
        return base64.urlsafe_b64encode(value).rstrip(b"=").decode()

    key, _ = PushKey.objects.get_or_create(
        pk=1, defaults={"public_key": b64(point), "private_key": seal("push", b64(raw))}
    )
    return key


def device_id(token: str) -> str:
    return keyed_digest("device", token)


def enable(actor: Actor, token: str, subscription: dict) -> None:
    limit(f"push:{actor.id}", 15, 300)
    endpoint = str(subscription.get("endpoint", ""))
    url = urlsplit(endpoint)
    host = url.hostname or ""
    # The allow-list stops the server from calling arbitrary addresses.
    check(
        url.scheme == "https" and not url.username and not url.port and len(endpoint) < 3000
        and (host in HOSTS or host.endswith(SUFFIXES)),
        "This push service is not supported.",
    )  # fmt: skip
    k = subscription.get("keys") or {}
    check(isinstance(k.get("p256dh"), str) and isinstance(k.get("auth"), str), "Invalid device.")
    PushDevice.objects.filter(endpoint=endpoint).delete()
    PushDevice.objects.update_or_create(
        device=device_id(token),
        defaults={
            "person": actor.id, "role": actor.role, "endpoint": endpoint,
            "subscription": {"endpoint": endpoint,
                             "keys": {"p256dh": k["p256dh"], "auth": k["auth"]}},
        },
    )  # fmt: skip


def disable(token: str) -> None:
    PushDevice.objects.filter(device=device_id(token)).delete()


def send(device: PushDevice, title: str, body: str, page: str) -> bool:
    try:
        webpush(
            device.subscription, json.dumps({"title": title, "body": body, "path": f"/{page}/"}),
            vapid_private_key=unseal("push", keys().private_key),
            vapid_claims={"sub": "mailto:oms@example.com"}, ttl=300, timeout=7,
        )  # fmt: skip
        return True
    except WebPushException as e:
        if e.response is not None and e.response.status_code in {404, 410}:
            device.delete()
        return False
    except (requests.RequestException, ValueError):
        return False


def allowed(device: PushDevice) -> bool:
    """Check access again when sending. It may have been revoked."""
    from apps.brands.models import Membership

    return Membership.objects.filter(
        user_id=device.person, brand_id=require_brand(), role=device.role, active=True
    ).exists()


def notify(action: str) -> int:
    title, body, page, audience = NOTICES[action]
    devices = PushDevice.objects.filter(role__in=AUDIENCE[audience])
    return sum(send(d, title, body, page) for d in devices if allowed(d))
