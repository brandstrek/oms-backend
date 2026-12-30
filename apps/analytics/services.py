"""Read-only reports. docs/metrics.md defines every formula used here."""

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from django.db.models import F, Sum
from django.utils import timezone

from apps.audit.models import WorkEvent
from apps.catalog.models import Product
from apps.finance.models import NOT_COSTS, Expense
from apps.finance.services import policy
from apps.orders.models import Order, OrderLine
from apps.payments.models import PaymentEntry
from apps.purchasing.models import PurchaseLine, PurchaseOrder
from apps.returns.models import ReturnCase
from core.money import allocate

St, R, S = Order.Fulfilment, Order.Returns, Order.Settlement
SOLD = [St.VERIFY, St.PACKING, St.BOOKED, St.SHIPPED, St.OUT, St.DELIVERED]
MOVING = [St.SHIPPED, St.OUT]
DISPATCHED = [*MOVING, St.DELIVERED, St.RTO]


@dataclass(frozen=True)
class LineResult:
    slug: str
    quantity: int
    sales: int
    goods: int
    fees: int
    missing: bool

    @property
    def profit(self) -> int:
        return self.sales - self.goods - self.fees


def order_results(order: Order) -> list[LineResult]:
    """Split revenue and order costs between lines. All totals stay exact."""
    lines = list(order.lines.all())
    case = getattr(order, "case", None)
    if order.returns == R.INBOUND:
        case = None  # The parcel has not come back yet.
    delivered = order.fulfilment == St.DELIVERED
    refunded = case is not None and case.kind == ReturnCase.Kind.RETURN
    net = order.total if delivered and not refunded else 0
    if case is not None and case.kind != ReturnCase.Kind.CANCELLATION:
        consumed = not case.restocked
    else:
        consumed = delivered
    shipment = getattr(order, "shipment", None)
    overhead = order.other_cost + ((shipment.fee or 0) if shipment else 0)
    weights = [x.amount for x in lines]
    if not any(weights):
        weights = [x.quantity for x in lines]
    result = []
    for x, sales, fees in zip(
        lines, allocate(net, weights), allocate(overhead, weights), strict=True
    ):
        goods = (x.unit_cost or 0) * x.quantity if consumed else 0
        result.append(
            LineResult(x.product.slug, x.quantity if net else 0, sales, goods, fees,
                       consumed and x.unit_cost is None)
        )  # fmt: skip
    return result


def orders_between(start: date, end: date):
    return (
        Order.objects.filter(created_at__date__range=(start, end))
        .select_related("case", "shipment", "customer")
        .prefetch_related("lines__product")
    )


def profit_and_loss(start: date, end: date) -> dict:
    lines = [r for o in orders_between(start, end) for r in order_results(o)]
    sales, goods, fees = (sum(getattr(r, k) for r in lines) for k in ("sales", "goods", "fees"))
    spend = dict(
        Expense.objects.filter(voided=False, spent__range=(start, end))
        .exclude(category__in=NOT_COSTS).order_by()
        .values_list("category").annotate(Sum("amount"))
    )  # fmt: skip
    categories = [(c, spend.get(c, 0)) for c in Expense.Category.values if c not in NOT_COSTS]
    overhead = sum(spend.values())
    return {
        "sales": sales, "goods": goods, "gross": sales - goods, "fees": fees,
        "categories": categories, "overhead": overhead,
        "net": sales - goods - fees - overhead, "missing": sum(r.missing for r in lines),
    }  # fmt: skip


def ratio(part: int, whole: int) -> float | None:
    """A display percentage. None means there is nothing to measure."""
    return round(part * 100 / whole, 1) if whole else None


def cash() -> dict:
    """All-time cash and receivables. This is separate from revenue and profit."""
    K = PaymentEntry.Kind
    sums = dict(PaymentEntry.objects.order_by().values_list("kind").annotate(Sum("amount")))
    pending = Order.objects.filter(
        fulfilment=St.DELIVERED, settlement__in=[S.PENDING, S.MISMATCH]
    ).aggregate(n=Sum(F("total") - F("due")))["n"]
    due = ReturnCase.objects.filter(order__returns=R.REFUND_DUE).aggregate(n=Sum("amount"))["n"]
    online = sums.get(K.CAPTURE, 0) + sums.get(K.REVERSAL, 0)
    refunded, settled = -sums.get(K.REFUND, 0), sums.get(K.COD, 0)
    return {
        "online": online, "settled": settled, "refunded": refunded,
        "collected": online + settled - refunded,
        "cod_pending": pending or 0, "refund_due": due or 0,
    }  # fmt: skip


def low_stock():
    return Product.objects.filter(
        archived=False, stock__available__lte=F("stock__low_at")
    ).select_related("stock").order_by("stock__available")  # fmt: skip


def couriers() -> list[dict]:
    rows: dict[str, Counter] = defaultdict(Counter)
    for name, state in (
        Order.objects.filter(fulfilment__in=DISPATCHED)
        .values_list("shipment__courier", "fulfilment")
        .exclude(shipment=None)
    ):
        rows[name]["sent"] += 1
        rows[name]["rto"] += state == St.RTO
        rows[name]["delivered"] += state == St.DELIVERED
    return [
        {"name": n, **{k: c[k] for k in ("sent", "rto", "delivered")},
         "rate": ratio(c["rto"], c["sent"]),
         "success": ratio(c["delivered"], c["delivered"] + c["rto"])}
        for n, c in sorted(rows.items())
    ]  # fmt: skip


def staff_performance(start: date, end: date, actor_id: str = "") -> list[dict]:
    events = WorkEvent.objects.filter(created_at__date__range=(start, end))
    if actor_id:
        events = events.filter(actor_id=actor_id)
    people: dict[str, dict] = {}
    for e in events:
        p = people.setdefault(e.actor, {"name": e.actor, "kinds": Counter(), "times": []})
        p["kinds"][e.kind] += 1
        if e.seconds is not None:
            p["times"].append(e.seconds)
    for p in people.values():
        p["average"] = round(sum(p["times"]) / len(p["times"])) if p["times"] else None
        p["total"] = sum(p["kinds"].values())
        p["work"] = p["kinds"].most_common()
    return sorted(people.values(), key=lambda p: -p["total"])


def margins() -> list[dict]:
    totals: dict[str, Counter] = defaultdict(Counter)
    orders = Order.objects.select_related("case", "shipment").prefetch_related("lines__product")
    for o in orders:
        for r in order_results(o):
            for k in ("quantity", "sales", "goods", "fees", "profit", "missing"):
                totals[r.slug][k] += getattr(r, k)
    return [
        {"product": p, **{k: totals[p.slug][k] for k in ("quantity", "sales", "goods", "fees",
                                                        "profit", "missing")},
         "margin": ratio(totals[p.slug]["profit"], totals[p.slug]["sales"])}
        for p in Product.objects.select_related("stock")
    ]  # fmt: skip


def forecast() -> list[dict]:
    rule = policy()
    since = timezone.now() - timedelta(days=rule.forecast_days)
    sold = dict(
        OrderLine.objects.filter(
            order__created_at__gte=since, order__fulfilment__in=SOLD, order__replacement_for=None
        ).exclude(order__case__kind="Return").order_by()
        .values_list("product_id").annotate(Sum("quantity"))
    )  # fmt: skip
    inbound = dict(
        PurchaseLine.objects.filter(
            purchase__phase__in=[PurchaseOrder.Phase.ORDERED, PurchaseOrder.Phase.PARTIAL]
        ).order_by().values("product_id").annotate(n=Sum(F("quantity") - F("received")))
        .values_list("product_id", "n")
    )  # fmt: skip
    rows = []
    for p in Product.objects.filter(archived=False).select_related("stock"):
        units, coming, stock = sold.get(p.pk, 0), inbound.get(p.pk, 0), p.stock.available
        # Integer ceiling of daily demand x cover days.
        demand = -(-units * (rule.lead_days + rule.buffer_days) // rule.forecast_days)
        rows.append({
            "product": p, "stock": stock, "sold": units, "inbound": coming,
            "need": max(0, demand - stock - coming),
            "cover": stock * rule.forecast_days // units if units else None,
        })  # fmt: skip
    return sorted(rows, key=lambda r: -r["need"])


def risk(order: Order, high: int) -> list[str]:
    """Advisory COD flags. They never block an order."""
    earlier = Order.objects.filter(
        customer=order.customer_id, created_at__lte=order.created_at
    ).exclude(pk=order.pk)  # fmt: skip
    day = order.created_at - timedelta(days=1)
    recent = list(earlier.filter(created_at__gt=day).prefetch_related("lines"))
    basket = sorted((x.product_id, x.quantity) for x in order.lines.all())
    reasons = []
    if earlier.filter(fulfilment=St.RTO).exists():
        reasons.append("Previous RTO")
    if any(
        o.fulfilment in SOLD[:-1]
        and sorted((x.product_id, x.quantity) for x in o.lines.all()) == basket
        for o in recent
    ):
        reasons.append("Duplicate basket within 24h")
    if sum(o.created_at > order.created_at - timedelta(hours=1) for o in recent) >= 2:
        reasons.append("Three or more orders in one hour")
    if order.balance >= high:
        reasons.append("High COD balance")
    return reasons


def tax_split(order: Order) -> dict:
    """Split the included tax into base, CGST, SGST and IGST, in paise.

    A business without a GSTIN may not charge GST, so its orders carry no tax.
    """
    rule = {"rate": "0", "state": "", "hsn": "", "registration": "", "seller": "", "address": "",
            **(order.tax or {})}  # fmt: skip
    rate = Decimal(rule["rate"] if rule["registration"] else 0)
    tax = int((order.total * rate / (100 + rate)).quantize(Decimal(1), ROUND_HALF_UP))
    local = rule["state"].strip().lower() == order.address["state"].strip().lower()
    cgst = tax // 2 if local else 0
    return {**rule, "tax": tax, "base": order.total - tax, "cgst": cgst,
            "sgst": tax - cgst if local else 0, "igst": 0 if local else tax}  # fmt: skip


def daily(day: date) -> dict:
    p = profit_and_loss(day, day)
    return {
        "orders": Order.objects.filter(created_at__date=day).count(),
        "sales": p["sales"], "profit": p["net"], "overhead": p["overhead"],
        "missing": p["missing"],
        "open": Order.objects.filter(fulfilment__in=[St.VERIFY, St.PACKING, St.BOOKED]).count(),
        "transit": Order.objects.filter(fulfilment__in=MOVING).count(),
        "cod": cash()["cod_pending"],
    }  # fmt: skip


def save_daily(actor, day: date | None = None, closed: bool = False) -> str:
    from apps.finance.models import DailyReport

    day = day or timezone.localdate()
    DailyReport.objects.update_or_create(date=day, defaults={"data": daily(day), "closed": closed})
    return f"Report saved · {day}"
