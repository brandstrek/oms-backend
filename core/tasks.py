import logging
from datetime import timedelta

from celery import shared_task
from django.conf import settings
from django.db import OperationalError
from django.utils import timezone

from apps.integrations.sms import sms_gateway

from .actors import SYSTEM
from .tenancy import brand_atomic, use_brand

log = logging.getLogger(__name__)


def daily_close() -> None:
    """Close the previous day once. The locked row makes a repeated run harmless."""
    from apps.analytics.services import daily, save_daily
    from apps.finance.models import DailyReport

    day = timezone.localdate() - timedelta(days=1)
    with brand_atomic():
        DailyReport.objects.get_or_create(date=day, defaults={"data": daily(day)})
        if DailyReport.objects.select_for_update().get(date=day).closed:
            return
        save_daily(SYSTEM, day, closed=True)


def expire_reservations() -> None:
    from apps.orders.services import expire_reservations as expire
    from apps.payments.services import find_payments

    find_payments(SYSTEM)  # First, so a paid order never loses its stock.
    expire()


def send_reminders() -> None:
    from apps.customers.services import send_reminders as send

    if sms_gateway():
        send(SYSTEM)


def sync_tracking() -> None:
    from apps.shipments.services import sync_tracking as sync

    sync(SYSTEM)


JOBS = {f.__name__: f for f in (daily_close, expire_reservations, send_reminders, sync_tracking)}


@shared_task(
    autoretry_for=(OperationalError,), retry_backoff=True, retry_backoff_max=300, max_retries=5
)
def brand_job(brand: str, name: str) -> None:
    """Every background job names its brand explicitly."""
    with use_brand(brand):
        JOBS[name]()
        log.info("Job finished: %s", name)


@shared_task
def fan_out(name: str) -> None:
    for brand in settings.BRAND_SLUGS:
        brand_job.delay(brand, name)


@shared_task
def push_notice(brand: str, action: str) -> None:
    from apps.notifications.push import notify

    with use_brand(brand):
        notify(action)


@shared_task
def send_message(brand: str, message_id: int) -> None:
    from apps.notifications.services import deliver

    with use_brand(brand):
        deliver(message_id)


def announce(brand: str, action: str) -> None:
    """Queue a push message. A broker failure must never undo a business operation."""
    from apps.notifications.models import PushDevice

    try:
        with use_brand(brand):
            if not PushDevice.objects.exists():
                return
        push_notice.delay(brand, action)
    except Exception:
        log.exception("Push message was not queued")
