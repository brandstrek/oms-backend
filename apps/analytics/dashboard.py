"""Figures and charts of the owner's overview. docs/metrics.md defines each of them."""

from collections import Counter, defaultdict
from datetime import date, timedelta

from django.db.models import Count, F, Min, Q, Sum
from django.utils import timezone

from apps.catalog.models import Product
from apps.finance.models import Capital, Expense
from apps.inventory.models import Movement, StockItem
from apps.orders.models import Order
from apps.purchasing.models import PurchaseOrder, SupplierPayment

from . import services as reports
from .services import DISPATCHED, SOLD, ratio

St, Purpose = Order.Fulfilment, Order.Purpose
STOCK_PAYMENTS = "Stock payments"
# Movements that change how much stock the business owns. All others are orders and returns.
SUPPLY = ["Opening balance", "Purchase receipt", "Correction", "Adjustment"]
OUTCOMES = ["Sale · Delivered", "Sale · In progress", "Returned", "Promotion · Delivered",
            "Promotion · In progress", "Shooting"]  # fmt: skip


def first_day() -> date | None:
    """The date of the oldest record. It starts the "all time" period."""
    placed = Order.objects.aggregate(d=Min("created_at"))["d"]
    found = [
        timezone.localdate(placed) if placed else None,
        Expense.objects.aggregate(d=Min("spent"))["d"],
        Capital.objects.aggregate(d=Min("day"))["d"],
    ]
    return min((d for d in found if d), default=None)


def outcome(o: Order) -> str | None:
    """The chart group of an order. None leaves it out: it was never paid, or was cancelled."""
    if o.replacement_for_id or o.fulfilment in {St.UNPAID, St.CANCELLED, St.EXPIRED}:
        return None
    if o.purpose == Purpose.SHOOT:
        return "Shooting"
    case = getattr(o, "case", None)
    if o.fulfilment == St.RTO or (case and case.kind == "Return"):
        return "Returned"
    done = "Delivered" if o.fulfilment == St.DELIVERED else "In progress"
    return f"{Purpose(o.purpose).label} · {done}"


def balance() -> dict:
    """The money the business holds now, and where it came from."""
    cash = reports.cash()
    spent = Expense.objects.filter(voided=False).aggregate(n=Sum("amount"))["n"] or 0
    stock = SupplierPayment.objects.aggregate(n=Sum("amount"))["n"] or 0
    capital = Capital.objects.filter(voided=False).aggregate(n=Sum("amount"))["n"] or 0
    return {**cash, "capital": capital, "spent": spent + stock,
            "closing": capital + cash["collected"] - spent - stock}  # fmt: skip


def spending(start: date, end: date) -> list[dict]:
    """Money paid out in each category, largest first."""
    rows = dict(
        Expense.objects.filter(voided=False, spent__range=(start, end)).order_by()
        .values_list("category").annotate(Sum("amount"))
    )  # fmt: skip
    paid = SupplierPayment.objects.filter(created_at__date__range=(start, end))
    rows[STOCK_PAYMENTS] = paid.aggregate(n=Sum("amount"))["n"] or 0
    found = [{"name": k, "amount": v} for k, v in rows.items() if v]
    return sorted(found, key=lambda r: -r["amount"])


def pipeline(orders: list[Order]) -> list[dict]:
    """How far the paid and free orders of the period have come. Each order counts once."""
    steps = [("To verify", [St.VERIFY]), ("Packing", [St.PACKING]), ("Ready to ship", [St.BOOKED]),
             ("On the way", [St.SHIPPED, St.OUT]), ("Delivered", [St.DELIVERED])]  # fmt: skip
    now = Counter(o.fulfilment for o in orders)
    return [{"name": name, "count": sum(now[s] for s in states)} for name, states in steps]


def stock_flow() -> list[dict]:
    """Units received, units gone and units left for each product. In − out = left."""
    supplied = dict(
        Movement.objects.filter(reason__in=SUPPLY).order_by()
        .values_list("product_id").annotate(Sum("delta"))
    )  # fmt: skip
    rows = []
    for p in Product.objects.select_related("stock"):
        came, left = supplied.get(p.pk, 0), p.stock.available
        if came or left:
            rows.append({"name": str(p), "in": came, "out": came - left, "left": left})
    return sorted(rows, key=lambda r: -r["in"])


def batches() -> list[dict]:
    """Goods received, money paid and money owed for each purchase order, oldest first."""
    rows = []
    found = PurchaseOrder.objects.exclude(phase=PurchaseOrder.Phase.CANCELLED)
    for po in found.select_related("supplier").prefetch_related("lines", "payments"):
        received = sum(x.received * x.unit_cost for x in po.lines.all())
        paid = sum(x.amount for x in po.payments.all())
        rows.append({"id": po.id, "supplier": po.supplier.name, "ordered": po.total,
                     "received": received, "paid": paid, "due": max(0, received - paid),
                     "advance": max(0, paid - received),
                     "day": timezone.localdate(po.created_at)})  # fmt: skip
    return rows[::-1]


def cash_flow(sales: dict[date, int]) -> dict:
    """Money paid out and confirmed sales, by month and by year."""
    out: Counter[date] = Counter()
    for spent, amount in Expense.objects.filter(voided=False).values_list("spent", "amount"):
        out[spent] += amount
    for at, amount in SupplierPayment.objects.values_list("created_at", "amount"):
        out[timezone.localdate(at)] += amount
    days = [*out, *(d for d, n in sales.items() if n)]
    today = timezone.localdate()
    first = min(days, default=today)
    months = []
    month = max(first.replace(day=1), date(today.year - 1, today.month, 1))
    while month <= today:
        months.append(month)
        month = date(month.year + month.month // 12, month.month % 12 + 1, 1)
    years = list(range(first.year, today.year + 1))

    def total(source: dict, test) -> int:
        return sum(n for d, n in source.items() if test(d))

    return {
        "months": [
            {"month": m, "spent": total(out, lambda d, m=m: d.replace(day=1) == m),
             "sales": total(sales, lambda d, m=m: d.replace(day=1) == m)}
            for m in months[-12:]
        ],
        "years": [
            {"year": str(y), "spent": total(out, lambda d, y=y: d.year == y),
             "sales": total(sales, lambda d, y=y: d.year == y)}
            for y in years
        ],
    }  # fmt: skip


def overview(start: date, end: date) -> dict:
    """Everything on the overview. The period limits orders; money in hand is always current."""
    history = list(
        Order.objects.select_related("case", "shipment")
        .prefetch_related("lines__product", "attempts")
    )  # fmt: skip
    placed = {o.pk: timezone.localdate(o.created_at) for o in history}
    results = {o.pk: reports.order_results(o) for o in history}
    sales_by_day: Counter[date] = Counter()
    for o in history:
        sales_by_day[placed[o.pk]] += sum(r.sales for r in results[o.pk])

    orders = [o for o in history if start <= placed[o.pk] <= end]
    sold = [o for o in orders if o.purpose == Purpose.SALE and o.fulfilment in SOLD
            and not o.replacement_for_id]  # fmt: skip
    span = (end - start).days + 1
    before = sum(
        o.total for o in history
        if start - timedelta(days=span) <= placed[o.pk] < start and o.fulfilment in SOLD
    )  # fmt: skip
    value = sum(o.total for o in sold)

    sale_lines = [r for o in orders if o.purpose == Purpose.SALE for r in results[o.pk]]
    free = [o for o in orders if o.purpose != Purpose.SALE and o.fulfilment in SOLD]

    series = {start + timedelta(days=i): [0, 0, 0] for i in range(span)}
    for o in sold:
        point = series[placed[o.pk]]
        point[1 if o.is_cod else 0] += o.total
        point[2] += 1

    products: dict[str, dict] = defaultdict(lambda: {"units": 0, "value": 0, "profit": 0})
    for o in sold:
        for line, r in zip(o.lines.all(), results[o.pk], strict=True):
            row = products[str(line.product)]
            row["units"] += line.quantity
            row["value"] += line.amount
            row["profit"] += r.profit

    sent = [o for o in orders if o.fulfilment in DISPATCHED and getattr(o, "shipment", None)]
    delivered = [o for o in sent if o.fulfilment == St.DELIVERED]
    rto = [o for o in sent if o.fulfilment == St.RTO]
    finished = [o for o in sold if o.fulfilment == St.DELIVERED]
    returned = [o for o in finished if getattr(o, "case", None) and o.case.kind == "Return"]
    counts = Counter(outcome(o) for o in orders)
    supply = batches()
    ever = spending(date.min, date.max)
    stock = StockItem.objects.aggregate(
        units=Sum("available"), value=Sum(F("available") * F("unit_cost")),
        missing=Count("id", filter=Q(unit_cost=None, available__gt=0)),
    )  # fmt: skip
    return {
        "money": balance(),
        "payable": sum(b["due"] for b in supply), "advance": sum(b["advance"] for b in supply),
        "sales": sum(r.sales for r in sale_lines),
        "sales_profit": sum(r.profit for r in sale_lines),
        "pnl": reports.profit_and_loss(start, end),
        "value": value, "count": len(sold), "average": value // len(sold) if sold else 0,
        "units": sum(x.quantity for o in sold for x in o.lines.all()),
        "change": ratio(value - before, before),
        "free": {"count": len(free),
                 "cost": sum(r.goods + r.fees for o in free for r in results[o.pk])},
        "outcomes": [{"name": k, "count": counts[k]} for k in OUTCOMES],
        "closed": sum(o.fulfilment in {St.CANCELLED, St.EXPIRED} for o in orders),
        "pipeline": pipeline(orders),
        "spending": spending(start, end),
        # The largest categories of all time, so a new period does not change their colours.
        "categories": [r["name"] for r in ever[:5]],
        "stock_flow": stock_flow(), "batches": supply[-8:],
        **cash_flow(sales_by_day),
        "series": [{"day": d, "prepaid": p, "cod": c, "count": n}
                   for d, (p, c, n) in series.items()],
        "products": sorted(({"name": k, **v} for k, v in products.items()),
                           key=lambda r: -r["value"])[:8],
        "cod": sum(o.total for o in sold if o.is_cod),
        "prepaid": sum(o.total for o in sold if not o.is_cod),
        "dispatched": len(sent), "success_rate": ratio(len(delivered), len(delivered) + len(rto)),
        "ndr_rate": ratio(sum(bool(o.attempts.all()) for o in sent), len(sent)),
        "rto_rate": ratio(len(rto), len(sent)),
        "return_rate": ratio(len(returned), len(finished)),
        "stock_units": stock["units"] or 0, "stock_value": stock["value"] or 0,
        "stock_missing": stock["missing"], "low": reports.low_stock(),
    }  # fmt: skip
