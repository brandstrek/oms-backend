"""Addresses for hosting: the health check and the scheduler fallback."""

import secrets

from django.conf import settings
from django.db import connections
from django.http import Http404, HttpResponse, JsonResponse
from django.views.decorators.http import require_GET

from .tasks import brand_job


@require_GET
def healthz(request):
    """Report each database without showing connection details."""
    state = {}
    for alias in settings.DATABASES:
        try:
            with connections[alias].cursor() as c:
                c.execute("SELECT 1")
            state[alias] = "ok"
        except Exception:
            state[alias] = "unavailable"
    healthy = all(v == "ok" for v in state.values())
    return JsonResponse({"databases": state}, status=200 if healthy else 503)


@require_GET
def cron_close(request):
    """Run the daily jobs on hosts without a Celery scheduler. It needs CRON_SECRET."""
    given = request.headers.get("Authorization", "").encode()
    expected = f"Bearer {settings.CRON_SECRET}".encode()
    if len(settings.CRON_SECRET) < 32 or not secrets.compare_digest(given, expected):
        raise Http404
    for b in settings.BRAND_SLUGS:
        for job in ("expire_reservations", "send_reminders", "daily_close"):
            brand_job(b, job)
    return HttpResponse(status=204)
