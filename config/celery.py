import os

from celery import Celery
from celery.schedules import crontab

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.development")
app = Celery("oms")
app.config_from_object("django.conf:settings", namespace="CELERY")
app.autodiscover_tasks(["core"])
app.conf.beat_schedule = {
    # Times are Asia/Kolkata. The legacy cron also ran at 00:10 IST.
    "daily-close": {"task": "core.tasks.fan_out", "schedule": crontab(hour=0, minute=10),
                    "args": ["daily_close"]},
    "expire-reservations": {"task": "core.tasks.fan_out", "schedule": 300.0,
                            "args": ["expire_reservations"]},
    "tracking": {"task": "core.tasks.fan_out", "schedule": 1800.0, "args": ["sync_tracking"]},
    # Marketing messages may be sent only in the daytime.
    "cart-reminders": {"task": "core.tasks.fan_out", "schedule": crontab(hour=11, minute=0),
                       "args": ["send_reminders"]},
}  # fmt: skip
