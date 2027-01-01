"""Legacy request rules and response shapes, shared by /api/store, /api/channel and /api/v1."""

import re
import uuid
from contextlib import suppress

from apps.catalog.models import Product, Review
from apps.customers.services import capture, convert
from apps.integrations.payments import payment_gateway
from apps.invoices.services import invoice_ready
from apps.orders import invitations
from apps.orders import services as orders
from apps.orders.models import Order
from apps.payments import services as payments
from core.actors import STOREFRONT
from core.errors import OmsError, check
from core.money import rupees, whole
from core.ratelimit import limit
from core.tenancy import brand_atomic, require_brand

F = Order.Fulfilment
ORDER_ID = re.compile(r"[a-f0-9]{48}")
EMAIL = re.compile(r"[A-Za-z0-9_'+\-.]*[A-Za-z0-9_+-]@([A-Za-z0-9][A-Za-z0-9-]*\.)+[A-Za-z]{2,}")


class EntryError(ValueError):
    """The request does not match the contract."""


def _need(ok: object) -> None:
    if not ok:
        raise EntryError


def _text(body: dict, key: str, low: int, high: int, trim: bool = True) -> str:
    v = body.get(key)
    if not isinstance(v, str):
        raise EntryError
    v = v.strip() if trim else v
    _need(low <= len(v) <= high)
    return v


def _match(body: dict, key: str, pattern: str) -> str:
    v = body.get(key)
    if not isinstance(v, str) or not re.fullmatch(pattern, v):
        raise EntryError
    return v


def _integer(v: object, low: int, high: int) -> int:
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    if not isinstance(v, int) or isinstance(v, bool) or not low <= v <= high:
        raise EntryError
    return v


def _flag(body: dict, key: str) -> bool:
    v = body.get(key)
    if not isinstance(v, bool):
        raise EntryError
    return v


def _email(body: dict, key: str = "email") -> str:
    v = body.get(key)
    if not isinstance(v, str) or len(v) > 200 or ".." in v or v.startswith("."):
        raise EntryError
    _need(EMAIL.fullmatch(v))
    return v


def _uuid(v: object) -> uuid.UUID:
    pattern = (
        r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[1-8][0-9a-fA-F]{3}-[89abAB][0-9a-fA-F]{3}-[0-9a-fA-F]{12}"
    )
    if not isinstance(v, str) or not re.fullmatch(pattern, v):
        raise EntryError
    return uuid.UUID(v)


def _cart(body: dict) -> dict:
    raw = body.get("items")
    if not isinstance(raw, list) or not 1 <= len(raw) <= 99:
        raise EntryError
    items = []
    for i in raw:
        _need(isinstance(i, dict))
        items.append(
            {"slug": _text(i, "slug", 0, 60, trim=False),
             "quantity": _integer(i.get("quantity"), 1, 99)}
        )  # fmt: skip
    return {
        "items": items,
        "coupon": _text(body, "coupon", 0, 32).upper(),
        "partial": _flag(body, "partial"),
    }


def quote(body: dict) -> dict:
    cart = _cart(body)
    orders.expire_reservations(STOREFRONT)
    q = orders.quote(**cart)
    return {
        "items": [
            {"slug": x.product.slug, "quantity": x.quantity, "price": whole(x.price),
             "title": x.title}
            for x in q.lines
        ],
        "coupon": q.coupon, "total": whole(q.total), "discount": whole(q.discount),
        "due": whole(q.due),
    }  # fmt: skip


def _address(body: dict) -> dict:
    a = body.get("address")
    if not isinstance(a, dict):
        raise EntryError
    out: dict = {k: _text(a, k, 2, 150) for k in ("name", "street", "city", "state")}
    out |= {
        "email": _email(a), "phone": _match(a, "phone", r"[6-9][0-9]{9}"),
        "pin": _match(a, "pin", r"[1-9][0-9]{5}"), "notes": _text(a, "notes", 0, 300, trim=False),
    }  # fmt: skip
    if "whatsapp" in a:
        out["whatsapp"] = _flag(a, "whatsapp")
    return out


def purchase(body: dict) -> dict:
    cart, address = _cart(body), _address(body)
    request = str(_uuid(body.get("request")))
    expected = _integer(body.get("expected"), -(2**53), 2**53)
    check(payment_gateway(), payments.CLOSED)  # Do not hold stock that nobody can pay for.
    limit(f"{require_brand()}:purchase", 100, 600)
    orders.expire_reservations(STOREFRONT)
    with brand_atomic():
        order = orders.reserve(
            STOREFRONT, request=request, expected=rupees(expected), address=address, **cart
        )
        with suppress(EntryError):  # The draft ID is optional.
            convert(_uuid(body.get("draft")), order)
    return payments.start(order)


def verify(body: dict) -> dict:
    """The payment window returned a signed answer."""
    payload = {k: v for k, v in body.items() if k.startswith("razorpay_") and isinstance(v, str)}
    order_id = _match(body, "id", ORDER_ID.pattern)
    payments.confirm(STOREFRONT, order_id=order_id, payload=payload)
    return {"id": order_id}


def draft(body: dict) -> dict:
    limit(f"{require_brand()}:drafts", 300, 600)
    draft_id = _uuid(body.get("id"))
    phone = _match(body, "phone", r"[6-9][0-9]{9}") if body.get("phone") else ""
    capture(draft_id, consent=_flag(body, "consent"), phone=phone, **_cart(body))
    return {}


def review(body: dict) -> dict:
    buyer = _email(body).lower()
    slug = _match(body, "slug", r"[a-z0-9-]{1,60}")
    limit(f"{require_brand()}:review:{buyer}", 8, 600)
    order_id = _match(body, "id", ORDER_ID.pattern)
    order = Order.objects.filter(pk=order_id, fulfilment=F.DELIVERED).first()
    line = order.lines.filter(product__slug=slug).first() if order else None
    if not order or not line or order.address["email"].lower() != buyer:
        raise OmsError("Check your reference and email. Reviews require a delivered purchase.")
    stars = body.get("stars")
    if isinstance(stars, str) and re.fullmatch(r"\s*[0-9]+\s*", stars):
        stars = int(stars)
    values = {
        "name": _text(body, "name", 1, 50), "stars": _integer(stars, 1, 5),
        "body": _text(body, "body", 5, 1000), "approved": False,
    }  # fmt: skip
    Review.objects.update_or_create(product_id=line.product_id, email=buyer, defaults=values)
    return {"message": "Review submitted for moderation."}


def private_order(body: dict) -> dict:
    """An invited customer opens a private link, then orders with full cash on delivery."""
    limit(f"{require_brand()}:invitations", 300, 600)
    secret = _text(body, "invite", 1, 100)
    if body.get("op") == "view":
        return invitations.view(secret)
    _need(body.get("op") == "place" and body.get("confirm") is True)
    price = rupees(_integer(body.get("price"), 1, 9_999_999))
    return invitations.place(secret, address=_address(body), price=price)


ACTIONS = {
    "quote": quote, "purchase": purchase, "verify": verify, "draft": draft, "review": review,
    "pilotShop": private_order,
}  # fmt: skip


def status() -> dict:
    """What the website may offer now: `payments` is off, test or live."""
    gateway = payment_gateway()
    return {"payments": gateway.mode if gateway else "off"}


def catalogue() -> list[dict]:
    orders.expire_reservations(STOREFRONT)
    return [
        {
            **p.extra, "slug": p.slug, "old": p.legacy_slug, "name": p.name, "color": p.color,
            "originalPrice": whole(p.original_price), "price": whole(p.price),
            "description": p.description, "images": p.images, "features": p.features,
            "stock": p.stock.available, "archived": p.archived, "revision": p.revision,
        }
        for p in Product.objects.filter(archived=False).select_related("stock")
    ]  # fmt: skip


def reviews(slug: str) -> list[dict]:
    found = Review.objects.filter(product__slug=slug, approved=True)
    return [dict(r) for r in found.values("name", "body", "stars")]


def legacy_status(o: Order) -> str:
    """The storefront knows fewer states than the OMS."""
    if o.payment == Order.Payment.REVIEW:
        return "needs review"
    return {
        F.UNPAID: "pending", F.VERIFY: "confirmed", F.PACKING: "confirmed",
        F.BOOKED: "confirmed", F.SHIPPED: "shipped", F.OUT: "shipped",
        F.DELIVERED: "delivered", F.RTO: "cancelled", F.CANCELLED: "cancelled",
        F.EXPIRED: "expired",
    }[F(o.fulfilment)]  # fmt: skip


def receipt(order_id: str) -> dict | None:
    if not ORDER_ID.fullmatch(order_id):
        return None
    orders.expire_reservations(STOREFRONT)
    o = (
        Order.objects.filter(pk=order_id)
        .select_related("case", "shipment", "replacement").first()
    )  # fmt: skip
    if o is None:
        return None
    shipment, case = getattr(o, "shipment", None), getattr(o, "case", None)
    data = {
        "id": o.id, "status": legacy_status(o), "invoice": invoice_ready(o),
        "awb": shipment.awb if shipment else None,
        "items": [
            {"slug": x.product.slug, "quantity": x.quantity, "price": whole(x.price),
             "title": x.title}
            for x in o.lines.select_related("product")
        ],
        "discount": whole(o.discount), "total": whole(o.total), "due": whole(o.due),
        "email": o.address["email"],
    }  # fmt: skip
    if case:
        data["aftercare"] = {
            "kind": case.kind,
            "state": Order.Returns(o.returns).label,
            "amount": whole(case.amount),
        }
        if hasattr(o, "replacement"):
            data["aftercare"]["replacement"] = o.replacement.id
    attempts = list(o.attempts.all())
    if attempts:
        data["attempts"] = [{"resolution": a.resolution} if a.resolution else {} for a in attempts]
    if o.verified_at:
        data["fulfilment"] = {}
        if shipment:
            data["fulfilment"]["courier"] = shipment.courier
            data["fulfilment"]["provider"] = shipment.provider
            if shipment.days is not None:
                data["fulfilment"]["days"] = shipment.days
    return data
