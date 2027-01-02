"""Online payments. Without keys for a brand, its website cannot take payments."""

from typing import Protocol

from django.conf import settings

from core.tenancy import require_brand

from .razorpay import Razorpay


class PaymentGateway(Protocol):
    name: str
    mode: str  # "test" or "live"
    key: str  # Public. The payment window needs it.

    def start(self, order_id: str, amount: int) -> str:
        """Open a payment for an amount in paise. Return its ID."""
        ...

    def confirm(self, provider_order: str, payload: dict) -> str:
        """Check the signed answer of the payment window. Return the payment reference."""
        ...

    def paid(self, provider_order: str) -> str | None:
        """Ask the service about a payment. Return its reference when the money arrived."""
        ...

    def event(self, body: bytes, signature: str) -> tuple[str, str] | None:
        """Read a signed webhook. Return the payment ID and reference of captured money."""
        ...


def payment_gateway() -> PaymentGateway | None:
    """The gateway of the current brand. None means that online payment is not open."""
    keys = settings.RAZORPAY[require_brand()]
    return Razorpay(**keys) if keys["key"] and keys["secret"] else None
