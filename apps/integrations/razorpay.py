"""Razorpay. https://razorpay.com/docs/payments/payment-gateway/web-integration/standard/"""

import base64
import hashlib
import hmac
import json
import logging
import re
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from core.errors import OmsError, check

log = logging.getLogger(__name__)
API = "https://api.razorpay.com/v1/"
SECONDS = 10
UNVERIFIED = "The payment could not be verified."
# Late payments have 12 minutes to be captured. After that, Razorpay returns the money.
CAPTURE = {
    "capture": "automatic",
    "capture_options": {
        "automatic_expiry_period": 12, "manual_expiry_period": 7200, "refund_speed": "optimum",
    },
}  # fmt: skip


def signature_matches(secret: str, body: bytes, signature: str) -> bool:
    """Check an HMAC-SHA256 signature in constant time."""
    expected = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return bool(secret) and hmac.compare_digest(expected.encode(), signature.encode())


class Razorpay:
    name = "Razorpay"

    def __init__(self, key: str, secret: str, webhook_secret: str = "") -> None:
        self.key, self._secret, self._webhook_secret = key, secret, webhook_secret
        self.mode = "live" if key.startswith("rzp_live_") else "test"

    def _call(self, path: str, body: dict | None = None) -> dict:
        token = base64.b64encode(f"{self.key}:{self._secret}".encode()).decode()
        request = Request(  # noqa: S310 - the address is always https.
            API + path, data=json.dumps(body).encode() if body else None,
            headers={"Authorization": f"Basic {token}", "Content-Type": "application/json"},
        )  # fmt: skip
        try:
            with urlopen(request, timeout=SECONDS) as response:  # noqa: S310
                return json.load(response)
        except HTTPError as e:
            log.error("Razorpay refused %s: %s", path.split("/")[0], e.code)
        except (URLError, TimeoutError, ValueError) as e:
            log.error("Razorpay did not answer %s: %s", path.split("/")[0], type(e).__name__)
        raise OmsError("The payment service did not answer. Please try again.")

    def start(self, order_id: str, amount: int) -> str:
        """Create a Razorpay order. A receipt holds at most 40 characters."""
        opened = self._call("orders", {
            "amount": amount, "currency": "INR", "receipt": order_id[:40], "payment": CAPTURE,
        })  # fmt: skip
        return opened["id"]

    def confirm(self, provider_order: str, payload: dict) -> str:
        """Check the signature, then make sure that Razorpay holds the money."""
        payment = payload.get("razorpay_payment_id", "")
        signed = f"{provider_order}|{payment}".encode()
        check(re.fullmatch(r"pay_\w{1,40}", payment, re.ASCII), UNVERIFIED)
        check(
            signature_matches(self._secret, signed, payload.get("razorpay_signature", "")),
            UNVERIFIED,
        )
        found = self._call(f"payments/{payment}")
        check(found["order_id"] == provider_order, UNVERIFIED)
        check(self._captured(found), "The payment is not complete yet.")
        return payment

    def paid(self, provider_order: str) -> str | None:
        """Look for money that Razorpay holds for an order. Failed attempts do not count."""
        tries = self._call(f"orders/{provider_order}/payments")["items"]
        tries.sort(key=lambda p: p["status"] != "captured")
        return next((p["id"] for p in tries if self._captured(p)), None)

    def _captured(self, found: dict) -> bool:
        payment = found["id"]
        if found["status"] == "authorized":
            money = {"amount": found["amount"], "currency": found["currency"]}
            try:
                found = self._call(f"payments/{payment}/capture", money)
            except OmsError:  # Automatic capture may have finished first.
                found = self._call(f"payments/{payment}")
        return found["status"] == "captured"

    def event(self, body: bytes, signature: str) -> tuple[str, str] | None:
        """Read a webhook. Return the payment ID and its reference when money was captured."""
        check(signature_matches(self._webhook_secret, body, signature), UNVERIFIED)
        data = json.loads(body)
        if data.get("event") != "payment.captured":
            return None
        payment = data["payload"]["payment"]["entity"]
        return (payment["order_id"], payment["id"]) if payment.get("order_id") else None
