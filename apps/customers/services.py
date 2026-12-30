import uuid
from datetime import timedelta

from django.utils import timezone

from apps.integrations.sms import sms_gateway
from apps.notifications.services import remind
from apps.orders.services import quote
from core.actors import Actor
from core.errors import check
from core.tenancy import brand_atomic

from .models import CheckoutDraft, Customer

IDLE = timedelta(minutes=30)


def capture(draft_id: uuid.UUID, items: list[dict], coupon: str, partial: bool, consent: bool,
            phone: str = ""):  # fmt: skip
    with brand_atomic():
        old = CheckoutDraft.objects.select_for_update().filter(pk=draft_id).first()
        if old and old.order_id:
            return
        values = {
            "items": items, "total": quote(items, coupon, partial).total, "consent": consent,
            "phone": phone if consent else "", "updated_at": timezone.now(),
        }  # fmt: skip
        CheckoutDraft.objects.update_or_create(pk=draft_id, defaults=values)


def convert(draft_id: uuid.UUID, order) -> None:
    CheckoutDraft.objects.filter(pk=draft_id, order=None).update(order=order)


def send_reminders(actor: Actor) -> str:
    """Send one reminder for each idle checkout with consent and a phone number."""
    check(sms_gateway(), "SMS is not connected yet. No reminder was sent.")
    count = 0
    with brand_atomic():
        for draft in (
            CheckoutDraft.objects.select_for_update()
            .filter(
                order=None, consent=True, reminded_at=None, updated_at__lte=timezone.now() - IDLE
            )
            .exclude(phone="")
        ):
            draft.reminded_at = timezone.now()
            draft.save(update_fields=["reminded_at"])
            remind(draft)
            count += 1
    return f"Reminders sent · {count}"


def save_profile(actor: Actor, *, customer_id: int, tag: str, notes: str) -> str:
    check(Customer.objects.filter(pk=customer_id).update(tag=tag, notes=notes), "Unknown customer.")
    return "Customer saved"
