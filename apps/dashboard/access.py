"""Where a visitor stands between signing in and working."""

from functools import wraps

from django.conf import settings
from django.http import HttpResponse, JsonResponse
from django.shortcuts import redirect

from apps.accounts import services as accounts


def stage(request) -> str:
    """signed_out, code, brand, password, factor or ready."""
    if not request.user.is_authenticated:
        return "code" if request.session.get("pending_user") else "signed_out"
    if request.actor is None:
        return "brand"
    if request.user.must_change_password:
        return "password"
    needs = request.actor.owner and settings.REQUIRE_OWNER_2FA
    return "factor" if needs and not accounts.has_factor(request.user) else "ready"


def signed_in(view=None, *, roles=None, setup=False):
    """Require a brand role. Password and two-factor setup come before anything else."""

    def wrap(fn):
        @wraps(fn)
        def inner(request, *args, **kwargs):
            at, api = stage(request), request.path.startswith("/api/")
            open_for_setup = setup and at in {"password", "factor"}
            if at != "ready" and not open_for_setup:
                if api:
                    return JsonResponse({"error": "Sign in again.", "stage": at}, status=401)
                return redirect("/")
            if roles and request.actor.role not in roles:
                error = "Your role cannot open this."
                if api:
                    return JsonResponse({"error": error}, status=403)
                return HttpResponse(error, status=403, content_type="text/plain")
            return fn(request, *args, **kwargs)

        return inner

    return wrap(view) if view else wrap
