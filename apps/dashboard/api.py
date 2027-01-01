"""JSON for the React dashboard. Session cookies and CSRF tokens protect every request."""

import json
import secrets
from datetime import timedelta
from functools import wraps
from urllib.parse import parse_qsl, urlencode

import qrcode
import qrcode.image.svg
from django import forms
from django.conf import settings
from django.contrib.auth import login as start_session
from django.contrib.auth import logout as end_session
from django.contrib.auth import update_session_auth_hash
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.validators import validate_slug
from django.http import Http404, JsonResponse, QueryDict
from django.middleware.csrf import get_token
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_GET, require_POST

from apps.accounts import services as accounts
from apps.accounts.models import SavedView, User
from apps.analytics.services import SOLD, cash, orders_between
from apps.audit.services import record
from apps.brands.models import Brand
from apps.catalog.services import upload_image
from apps.invoices.services import invoice_ready
from apps.notifications import push
from apps.notifications.alerts import alerts
from apps.orders.models import Order
from apps.returns.models import ReturnCase
from apps.shipments import services as shipments
from apps.shipments.models import Shipment
from apps.storefront_api import contract
from core.errors import OmsError, check
from core.tenancy import require_brand, use_brand

from .access import signed_in, stage
from .actions import ACTIONS, DISPATCH, OWNER, Action, perform
from .encode import encode
from .pages import PAGES, navigation, next_step, order_query, period

DEVICE = "oms_device"
BAD = "Please check your entries."


def reply(request, data: dict, status=200) -> JsonResponse:
    return JsonResponse(encode(data, request.actor), status=status)


def body(view):
    """Read a JSON object and turn business errors into messages."""

    @require_POST
    @wraps(view)
    def inner(request, *args, **kwargs):
        try:
            data = json.loads(request.body or b"{}")
            if not isinstance(data, dict):
                raise TypeError
            return view(request, data, *args, **kwargs)
        except OmsError as e:
            return JsonResponse({"error": str(e)}, status=422)
        except (contract.EntryError, KeyError, TypeError, ValueError, AttributeError):
            return JsonResponse({"error": BAD}, status=400)

    return inner


def words(data: dict, name: str, limit=256) -> str:
    value = data.get(name, "")
    check(isinstance(value, str) and len(value) <= limit, BAD)
    return value


# Session ------------------------------------------------------------------------------


def _field(name: str, f: forms.Field) -> dict:
    kinds: list[tuple[type, str]] = [
        (forms.BooleanField, "checkbox"), (forms.MultipleChoiceField, "multiple"),
        (forms.ChoiceField, "select"), (forms.DateField, "date"), (forms.EmailField, "email"),
        (forms.IntegerField, "number"),
    ]  # fmt: skip
    kind = next((k for t, k in kinds if isinstance(f, t)), "text")
    if isinstance(f.widget, forms.HiddenInput):
        kind = "hidden"
    elif isinstance(f.widget, forms.Textarea):
        kind = "textarea"
    out = {
        "name": name, "label": str(f.label or name.replace("_", " ").capitalize()), "type": kind,
        "required": f.required, "placeholder": f.widget.attrs.get("placeholder", ""),
    }  # fmt: skip
    if isinstance(f, forms.ChoiceField):
        out["choices"] = [[str(k), str(v)] for k, v in f.choices]  # type: ignore[misc, union-attr]
    limits = {"min": "min_value", "max": "max_value", "minLength": "min_length",
              "maxLength": "max_length"}  # fmt: skip
    for key, attr in limits.items():
        if (value := getattr(f, attr, None)) is not None:
            out[key] = value
    return out


def _form(action: Action) -> dict:
    fields = [_field(k, f) for k, f in action.form().fields.items()]
    return {"label": action.label, "confirm": action.confirm, "danger": action.danger,
            "fields": fields}  # fmt: skip


def _session(request) -> dict:
    at = stage(request)
    data: dict = {"stage": at, "csrf": get_token(request)}
    if at in {"signed_out", "code"}:
        return data
    data |= {
        "name": request.user.display_name or request.user.username,
        "username": request.user.username, "brands": accounts.brands_for(request.user),
    }  # fmt: skip
    if at == "brand":
        return data
    actor = request.actor
    data |= {"role": actor.role, "brand": Brand.objects.get(pk=require_brand())}
    data |= {"can": {"owner": actor.owner, "dispatch": actor.dispatch, "returns": actor.returns}}
    if at != "ready":
        return data
    return data | {
        "nav": [
            {"group": g, "items": [{"key": k, "title": p.title, "icon": p.icon} for k, p in items]}
            for g, items in navigation(actor)
        ],
        "unread": sum(not n["read"] for n in alerts(actor)),
        "home": "overview" if actor.owner else "work",
        "storefront": settings.STOREFRONT_URL if require_brand() == "gogully" else "",
        "forms": {k: _form(a) for k, a in ACTIONS.items() if actor.role in a.roles},
    }  # fmt: skip


@require_GET
@ensure_csrf_cookie
def session(request):
    return reply(request, _session(request))


def _enter(request, user):
    request.session.pop("pending_user", None)
    start_session(request, user, backend="django.contrib.auth.backends.ModelBackend")
    request.session.set_expiry(None)
    brands = accounts.brands_for(user)
    if len(brands) == 1:
        request.session["brand"] = brands[0].slug
    return JsonResponse({"ok": True})


@body
def login(request, data):
    pending = request.session.get("pending_user")
    if data.get("restart"):
        request.session.flush()
        return JsonResponse({"ok": True})
    if pending:
        user = User.objects.filter(pk=pending, is_active=True).first()
        if user is None:
            request.session.flush()
            raise OmsError("Sign in again.")
        accounts.verify_factor(user, words(data, "code", 32))
        return _enter(request, user)
    user = accounts.sign_in(
        request, words(data, "username", 150), words(data, "password"),
        request.META.get("REMOTE_ADDR", ""),
    )  # fmt: skip
    if not accounts.has_factor(user):
        return _enter(request, user)
    request.session.cycle_key()
    request.session["pending_user"] = user.pk
    request.session.set_expiry(300)
    return JsonResponse({"ok": True})


def _forget_device(request):
    token = request.COOKIES.get(DEVICE)
    if token and request.actor:
        push.disable(token)


@body
def logout(request, data):
    _forget_device(request)
    end_session(request)
    return JsonResponse({"ok": True})


@body
def choose_brand(request, data):
    if not request.user.is_authenticated:
        return JsonResponse({"error": "Sign in again.", "stage": "signed_out"}, status=401)
    slug = data.get("brand")
    if slug not in {b.slug for b in accounts.brands_for(request.user)}:
        raise Http404
    _forget_device(request)
    # Keep the session key. A page still loading with the old key would sign the user out.
    request.session["brand"] = slug
    return JsonResponse({"ok": True})


@signed_in(setup=True)
@body
def password(request, data):
    old, new = words(data, "old"), words(data, "new")
    check(request.user.check_password(old), "Check your current password.")
    check(new == data.get("again"), "The new passwords do not match.")
    check(new != old, "Choose a different password.")
    try:
        validate_password(new, request.user)
    except ValidationError as e:
        raise OmsError(" ".join(e.messages)) from e
    request.user.set_password(new)
    request.user.must_change_password = False
    request.user.save()
    update_session_auth_hash(request, request.user)
    return JsonResponse({"message": "Password changed. Other sessions were signed out."})


@require_GET
@signed_in(setup=True)
def factor_setup(request):
    """The secret for a new enrolment, or only the fact that protection is on."""
    if accounts.has_factor(request.user):
        return JsonResponse({"enabled": True})
    secret = request.session.setdefault("new_factor", accounts.new_secret())
    image = qrcode.make(accounts.provisioning_uri(request.user, secret),
                        image_factory=qrcode.image.svg.SvgPathImage)  # fmt: skip
    return JsonResponse({"enabled": False, "secret": secret,
                         "qr": image.to_string(encoding="unicode")})  # fmt: skip


@signed_in(setup=True)
@body
def factor(request, data):
    old, code = words(data, "password"), words(data, "code", 32)
    codes: list[str] = []
    if accounts.has_factor(request.user):
        accounts.disable_factor(request.user, old, code)
    else:
        secret = request.session.get("new_factor")
        check(secret, "Reload the page and scan the new code.")
        codes = accounts.enable_factor(request.user, old, secret, code)
        request.session.pop("new_factor", None)
    update_session_auth_hash(request, request.user)
    return JsonResponse({"codes": codes})


# Pages --------------------------------------------------------------------------------


@require_GET
@signed_in
def page(request, name):
    found = PAGES.get(name)
    if found is None:
        raise Http404
    if request.actor.role not in found.roles:
        return JsonResponse({"error": "Your role cannot open this page."}, status=403)
    return reply(request, found.data(request))


@require_GET
@signed_in(roles=OWNER)
def portfolio(request):
    """Combine brands in Python. Each brand is read inside its own context."""
    p = period(request)
    rows: list[dict] = []
    for b in accounts.brands_for(request.user):
        actor = accounts.membership_for(request.user, b.slug)
        if not actor or not actor.owner:
            continue
        with use_brand(b.slug):
            found = [o for o in orders_between(p["start"], p["end"])
                     if o.purpose == "sale" and o.fulfilment in SOLD]  # fmt: skip
            rows.append({
                "brand": b, "count": len(found), "value": sum(o.total for o in found),
                "delivered": sum(o.total for o in found if o.fulfilment == "delivered"),
                "pending": cash()["cod_pending"], "open_returns": ReturnCase.objects.filter(
                    order__returns__in=["inbound", "refund_due"]).count(),
                "transit": Shipment.objects.filter(order__fulfilment__in=["shipped", "out"]
                                                   ).count(),
            })  # fmt: skip
    total = {k: sum(r[k] for r in rows) for k in ("count", "value", "delivered", "pending")}
    return reply(request, {**p, "rows": rows, "total": total})


@require_GET
@signed_in
def order(request, order_id):
    rows = order_query().select_related("replacement_for", "replacement")
    o = get_object_or_404(rows, pk=order_id)
    if not (request.actor.dispatch or (request.actor.returns and hasattr(o, "case"))):
        raise Http404
    o.next_step = next_step(o)
    data = {
        "order": o, "address": o.address, "coupon": o.coupon, "discount": o.discount,
        "events": o.events.all(), "tracking": o.shipment.tracking.all()
        if hasattr(o, "shipment") else [], "replaces": o.replacement_for and
        o.replacement_for.reference, "tomorrow": timezone.localdate() + timedelta(days=1),
    }  # fmt: skip
    data["invoice_ready"] = invoice_ready(o)
    problem = shipments.problems().filter(shipment__order=o).last()
    data["problem"] = problem.status if problem else ""
    if request.actor.owner:
        data["other_cost"] = o.other_cost
    if request.actor.dispatch and o.fulfilment == Order.Fulfilment.PACKING:
        data |= _rates(o, shipments.default_parcel(o))
    return reply(request, data)


def _rates(o: Order, parcel) -> dict:
    p = shipments.policy()
    size = {k: getattr(parcel, k) for k in ("grams", "length", "width", "height")}
    provider = shipments.courier_provider()
    try:
        found = shipments.compare(p, parcel, o.address["pin"], o.is_cod, o.total)
    except OmsError as e:  # The rest of the order must stay readable.
        found = shipments.Comparison([], "", str(e))
    return {"parcel": {**size, "volumetric": parcel.volumetric, "chargeable": parcel.chargeable},
            "revision": p.revision, "override": p.override, "rates": found,
            "connected": provider is not None,
            "live": bool(provider and provider.live)}  # fmt: skip


@require_GET
@signed_in(roles=DISPATCH)
def rates(request, order_id):
    """Compare couriers for the entered parcel."""
    o = get_object_or_404(Order, pk=order_id)
    try:
        size = [int(request.GET[k]) for k in ("grams", "length", "width", "height")]
        if not (0 < size[0] <= 30000 and all(0 < n <= 200 for n in size[1:])):
            raise ValueError
    except (KeyError, ValueError):
        return JsonResponse({"error": "Check the weight and dimensions."}, status=422)
    return reply(request, _rates(o, shipments.Parcel(*size)))


# Writes -------------------------------------------------------------------------------


@signed_in
@body
def act(request, data, name):
    """Run one action. The key makes a repeated submission safe."""
    entry = QueryDict(mutable=True)
    for k, v in data["data"].items():
        if isinstance(v, list):
            entry.setlist(k, [str(x) for x in v])
        elif v is not None and v is not False:
            entry[k] = "on" if v is True else str(v)
    message = perform(request.actor, name, entry, str(data["key"]))
    return JsonResponse({"message": message, "ok": not message.startswith("Rejected")})


@signed_in
@body
def save_view(request, data):
    query, name = urlencode(parse_qsl(words(data, "query", 500))), words(data, "name", 40).strip()
    mine = SavedView.objects.filter(user=request.user, brand=require_brand())
    if data.get("delete"):
        mine.filter(pk=int(data["delete"])).delete()
        return JsonResponse({"message": "Filter deleted"})
    check(name and query, "Name the filter.")
    SavedView.objects.update_or_create(user=request.user, brand=require_brand(), name=name,
                                       defaults={"query": query})  # fmt: skip
    return JsonResponse({"message": "Filter saved"})


@signed_in(roles=OWNER)
@body
def create_staff(request, data):
    name, username = words(data, "name").strip(), words(data, "username").strip()
    check(2 <= len(name) <= 48 and 3 <= len(username) <= 40, "Enter a name and a username.")
    try:
        validate_slug(username)
    except ValidationError as e:
        raise OmsError("Check the username.") from e
    issued = accounts.create_staff(
        request.actor, brand=require_brand(), name=name, username=username,
        role=words(data, "role", 20),
    )  # fmt: skip
    record(request.actor, "Created staff access", f"{name} · {username}")
    return JsonResponse({"username": username, "password": issued})


@require_POST
@signed_in(roles=OWNER)
def upload(request):
    try:
        f = request.FILES.get("file")
        if not f or f.size > 8 * 1024 * 1024:
            raise OmsError("Choose an image up to 8 MB.")
        return JsonResponse({"url": upload_image(f.read())})
    except OmsError as e:
        return JsonResponse({"error": str(e)}, status=422)


@signed_in
@body
def device(request, data, mode):
    token = request.COOKIES.get(DEVICE) or secrets.token_urlsafe(24)
    if mode == "enable":
        push.enable(request.actor, token, data["subscription"])
    elif mode == "disable":
        push.disable(token)
    elif mode == "test":
        found = push.PushDevice.objects.filter(
            device=push.device_id(token), person=request.actor.id).first()  # fmt: skip
        if not found:
            raise OmsError("Enable notifications on this device first.")
        sent = push.send(found, "GoGully OMS", "Notifications work on this device.",
                         "mobile")  # fmt: skip
        check(sent, "Delivery failed. Check the connection or enable notifications again.")
    response = JsonResponse({"publicKey": push.keys().public_key})
    response.set_cookie(DEVICE, token, max_age=180 * 86400, httponly=True, samesite="Lax",
                        secure=not settings.DEBUG and request.is_secure())  # fmt: skip
    return response
