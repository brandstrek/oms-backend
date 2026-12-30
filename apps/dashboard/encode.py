"""Turn page data into JSON. Only the fields named here can leave the server."""

from dataclasses import fields as dataclass_fields
from dataclasses import is_dataclass
from datetime import date
from decimal import Decimal
from typing import Any
from uuid import UUID

from django.core.paginator import Page
from django.db.models import Model, QuerySet
from django.templatetags.static import static

from apps.accounts.models import SavedView
from apps.audit.models import Activity
from apps.brands.models import Brand, Membership
from apps.catalog.models import Coupon, Product, Review
from apps.customers.models import CheckoutDraft, Customer
from apps.finance.models import Capital, DailyReport, Expense
from apps.inventory.models import Location, Movement, StockItem
from apps.notifications.models import Message
from apps.orders.models import Order, OrderEvent, OrderLine
from apps.payments.models import PaymentEntry
from apps.purchasing.models import PurchaseLine, PurchaseOrder, Supplier, SupplierPayment
from apps.returns.models import ReturnCase
from apps.settlements.models import Remittance
from apps.shipments.models import CourierPolicy, DeliveryAttempt, Shipment, TrackingEvent
from core.actors import Actor


def photo(path: str) -> str:
    """Map a storefront image path to a dashboard URL."""
    if not path:
        return static("pwa/icon-192.png")
    return f"{path}?thumb=1" if path.startswith("/media/") else static("products" + path)


FIELDS: dict[type[Model], str] = {
    Activity: "id created_at actor operation target",
    Brand: "slug name",
    Capital: "id day amount memo voided",
    CheckoutDraft: "id items total consent updated_at reminded_at order",
    Coupon: "code percent minimum",
    CourierPolicy: "revision cod prepaid enabled override require_scan",
    Customer: "id name email phone city tag notes",
    DailyReport: "date data closed",
    DeliveryAttempt: "reason note resolution instruction created_at",
    Expense: "id spent category memo amount voided",
    Location: "name",
    Message: "id kind reference text status created_at",
    Movement: "id created_at product delta balance reason reference actor",
    OrderEvent: "axis before after note actor_name created_at",
    OrderLine: "title quantity price amount product",
    PaymentEntry: "id created_at kind amount provider reference order",
    PurchaseLine: "product quantity received remaining unit_cost",
    PurchaseOrder: "id supplier due phase version total paid balance lines payments",
    Remittance: "ref awb amount outcome created_at",
    ReturnCase: "kind reason amount inspection",
    Review: "id product name email stars body approved",
    SavedView: "id name query",
    StockItem: "available damaged low_at product",
    Supplier: "id name contact phone email active",
    TrackingEvent: "status note created_at",
}
# Values that a page function adds to a record.
EXTRAS = {
    Customer: "summary initial",
    Order: "next_step flags done",
    StockItem: "places",
    Supplier: "owed initial",
}


def cached(record: Model, name: str) -> Any:
    """A related record that was already loaded. This never runs a query."""
    return record._state.fields_cache.get(name)


def loaded(record: Model, name: str) -> bool:
    return name in getattr(record, "_prefetched_objects_cache", {})


def encode(value: Any, actor: Actor) -> Any:
    if value is None or isinstance(value, bool | int | float):
        return value
    if isinstance(value, str):
        return str(value)
    if isinstance(value, date):  # Also covers datetime.
        return value.isoformat()
    if isinstance(value, Decimal | UUID):
        return str(value)
    if isinstance(value, dict):
        return {str(k): encode(v, actor) for k, v in value.items()}
    if isinstance(value, Page):
        return {
            "rows": [encode(v, actor) for v in value], "page": value.number,
            "pages": value.paginator.num_pages, "total": value.paginator.count,
            "start": value.start_index(), "end": value.end_index(),
        }  # fmt: skip
    if isinstance(value, Model):
        return _record(value, actor)
    if is_dataclass(value) and not isinstance(value, type):
        names = [f.name for f in dataclass_fields(value)]
        return {n: encode(getattr(value, n), actor) for n in names}
    if isinstance(value, list | tuple | set | QuerySet) or hasattr(value, "__iter__"):
        return [encode(v, actor) for v in value]
    raise TypeError(f"{type(value).__name__} is not allowed in page data.")


def _record(r: Model, actor: Actor) -> dict:
    kind = type(r)
    special = {Order: _order, Product: _product, Shipment: _shipment, Membership: _membership}
    if kind in special:
        out = special[kind](r, actor)  # type: ignore[operator]
    elif kind in FIELDS:
        out = {}
        for name in FIELDS[kind].split():
            v = getattr(r, name)
            out[name] = encode(v.all() if hasattr(v, "get_queryset") else v, actor)
    else:
        raise TypeError(f"{kind.__name__} is not allowed in page data.")
    if isinstance(r, SupplierPayment):
        out["reversible"] = r.amount > 0 and not hasattr(r, "supplierpayment")
    for name in EXTRAS.get(kind, "").split():
        if name in r.__dict__:
            out[name] = encode(r.__dict__[name], actor)
    return out


FIELDS[SupplierPayment] = "id amount memo created_at"


def _product(p: Product, actor: Actor) -> dict:
    out: dict = {
        "slug": p.slug, "title": str(p), "price": p.price, "mrp": p.original_price,
        "image": photo(p.image), "archived": p.archived, "revision": p.revision,
    }  # fmt: skip
    if stock := cached(p, "stock"):
        out["stock"] = {"available": stock.available, "low_at": stock.low_at}
        if actor.owner:
            out["stock"]["unit_cost"] = stock.unit_cost
    return out


def _shipment(s: Shipment, actor: Actor) -> dict:
    out = {k: getattr(s, k) for k in ("awb", "courier", "days", "manual", "provider", "link")}
    out |= {k: encode(getattr(s, k), actor) for k in ("booked_at", "pickup_at", "dispatched_at")}
    if actor.owner:
        out["fee"] = s.fee
    return out


def _membership(m: Membership, actor: Actor) -> dict:
    return {"id": m.pk, "role": m.role, "active": m.active, "name": m.user.display_name,
            "username": m.user.username}  # fmt: skip


def _order(o: Order, actor: Actor) -> dict:
    a = o.address
    out: dict = {
        "id": o.id, "reference": o.reference, "created_at": o.created_at.isoformat(),
        "fulfilment": [o.fulfilment, o.get_fulfilment_display()],
        "payment": [o.payment, o.get_payment_display()],
        "returns": [o.returns, o.get_returns_display()],
        "settlement": [o.settlement, o.get_settlement_display()],
        "purpose": [o.purpose, o.get_purpose_display()],
        "total": o.total, "due": o.due, "balance": o.balance, "cod": o.is_cod,
        "completed": o.completed, "invoice": o.invoice_number, "risk_note": o.risk_note,
        "customer": {"name": a["name"], "city": a["city"], "state": a["state"]},
        "shipment": encode(cached(o, "shipment"), actor), "case": encode(cached(o, "case"), actor),
    }  # fmt: skip
    if actor.dispatch:
        out["customer"] |= {"phone": a["phone"], "pin": a["pin"]}
    if loaded(o, "lines"):
        out["lines"] = encode(o.lines.all(), actor)
    if loaded(o, "attempts"):
        out["attempts"] = encode(o.attempts.all(), actor)
    if replacement := cached(o, "replacement"):
        out["replacement"] = replacement.reference
    if "units" in o.__dict__:
        out["units"] = [n for _, n in o.__dict__["units"]]
    return out
