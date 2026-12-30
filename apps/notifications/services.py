import logging

from django.db import transaction
from django.utils import timezone

from apps.brands.services import brand_name
from apps.integrations.sms import sms_gateway
from core.money import display
from core.tenancy import brand_db, require_brand

from .models import Message

log = logging.getLogger(__name__)
TEXTS = {
    "Confirmed": "is confirmed. Paid {paid}. Balance on delivery {balance}.",
    "Booked": "is packed and will leave soon.",
    "Dispatched": "is on the way with {courier}. Tracking {awb}. Pay on delivery {balance}.",
    "Delivered": "is delivered. Thank you for shopping with us.",
    "Failed delivery": "could not be delivered. We will contact you about a new attempt.",
    "Retry": "will be delivered again soon.",
    "RTO": "is on its way back to us.",
    "Return received": "came back to us. We are checking the item.",
    "Cancelled": "is cancelled.",
}


def message_for(order, kind: str) -> None:
    """Prepare one message for a customer who agreed to updates."""
    if not order.address.get("whatsapp"):  # The website's name for this consent.
        return
    shipment = getattr(order, "shipment", None)
    detail = TEXTS[kind].format(
        paid=display(order.due), balance=display(order.balance),
        courier=shipment.courier if shipment else "", awb=shipment.awb if shipment else "",
    )  # fmt: skip
    _store(
        f"{order.id}-{kind}-{order.attempts.count()}", kind, order.reference,
        order.address["phone"], f"{brand_name()}: your order {order.reference} {detail}",
    )  # fmt: skip


def remind(draft) -> None:
    text = f"{brand_name()}: you left items in your bag. Open our website to finish your order."
    _store(f"draft-{draft.id}", "Cart reminder", str(draft.id)[:8].upper(), draft.phone, text)


def _store(key: str, kind: str, reference: str, phone: str, text: str) -> None:
    message, created = Message.objects.get_or_create(
        key=key,
        defaults={"kind": kind, "reference": reference, "phone": phone, "text": text,
                  "created_at": timezone.now()},
    )  # fmt: skip
    if created and sms_gateway():
        from core.tasks import send_message

        brand, pk = require_brand(), message.pk
        transaction.on_commit(lambda: _queue(send_message, brand, pk), using=brand_db())


def _queue(task, brand: str, message_id: int) -> None:
    """A broker failure must never undo a business operation."""
    try:
        task.delay(brand, message_id)
    except Exception:
        log.exception("Message was not queued")


def deliver(message_id: int) -> None:
    """Send one message at most once. A failure stays visible on the Messages page."""
    gateway = sms_gateway()
    if gateway is None:
        return
    # Claim the message first, so a repeated job cannot send it twice.
    waiting = Message.objects.filter(pk=message_id, status=Message.Status.UNSENT)
    if not waiting.update(status=Message.Status.FAILED):
        return
    message = Message.objects.get(pk=message_id)
    try:
        gateway.send(message.phone, message.text)
    except Exception:
        log.exception("Message was not sent")
        return
    Message.objects.filter(pk=message_id).update(status=Message.Status.SENT)
