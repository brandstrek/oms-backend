"""Navigation, page access and page data."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from django.core.paginator import Paginator
from django.db.models import Count, F, Prefetch, Q
from django.utils import timezone

from apps.accounts.models import SavedView
from apps.analytics import dashboard
from apps.analytics import services as reports
from apps.audit.models import Activity
from apps.brands.models import Membership
from apps.catalog.models import Coupon, Product, Review
from apps.customers.models import CheckoutDraft, Customer
from apps.customers.services import IDLE
from apps.finance import services as finance
from apps.finance.models import Capital, DailyReport, Expense
from apps.integrations.couriers import COURIERS, courier_provider
from apps.integrations.payments import payment_gateway
from apps.integrations.sms import sms_gateway
from apps.inventory.models import Location, Movement, StockItem
from apps.inventory.services import balances
from apps.notifications.alerts import alerts
from apps.notifications.models import Message
from apps.orders import invitations
from apps.orders.models import Invitation, Order, OrderLine
from apps.payments import services as payments_service
from apps.payments.models import PaymentEntry
from apps.purchasing.models import PurchaseOrder, Supplier
from apps.settlements.models import Remittance
from apps.settlements.services import missing
from apps.shipments import services as shipments
from core.tenancy import require_brand

from .actions import ANYONE, DISPATCH, OWNER, RETURNS, SELLERS
from .exports import REPORTS, customer_summary, tax_orders

F_ = Order.Fulfilment
STAFF = {"Operations", "Fulfilment", "Returns"}


def order_query():
    lines = Prefetch("lines", OrderLine.objects.select_related("product"))
    return Order.objects.select_related("customer", "shipment", "case").prefetch_related(
        lines, "attempts"
    )


def paginate(request, rows, size=25):
    return Paginator(rows, size).get_page(request.GET.get("page"))


def parse_day(value: str | None, default: date) -> date:
    try:
        return date.fromisoformat(value or "")
    except ValueError:
        return default


def period(request, days=30, all_time: date | None = None) -> dict:
    """Read ?from= and ?to=. The maximum span is two years.

    With `all_time`, the default is everything since that day.
    """
    today = timezone.localdate()
    end = min(parse_day(request.GET.get("to"), today), today)
    default = all_time or end - timedelta(days=days - 1)
    start = parse_day(request.GET.get("from"), default)
    start = max(min(start, end), end - timedelta(days=730))
    presets = [(n, today - timedelta(days=n - 1), today) for n in (7, 30, 90)]
    if all_time:
        since = min(today, max(all_time, today - timedelta(days=730)))
        presets.append((0, since, today))
    return {"start": start, "end": end, "presets": presets, "today": today}


def find_orders(request, rows):
    g = request.GET
    q = g.get("q", "").strip()[:100]
    if q:
        code = q.removeprefix("GG").removeprefix("gg")
        rows = rows.filter(
            Q(id__iendswith=code) | Q(customer__name__icontains=q)
            | Q(customer__email__icontains=q) | Q(customer__phone__icontains=q)
            | Q(shipment__awb__iexact=q) | Q(lines__title__icontains=q)
            | Q(lines__product__slug__iexact=q)
        ).distinct()  # fmt: skip
    if g.get("status") in F_.values:
        rows = rows.filter(fulfilment=g["status"])
    if g.get("payment") == "cod":
        rows = rows.filter(total__gt=F("due"))
    elif g.get("payment") == "prepaid":
        rows = rows.filter(total=F("due"))
    if g.get("purpose") in Order.Purpose.values:
        rows = rows.filter(purpose=g["purpose"])
    if g.get("courier") in COURIERS:
        rows = rows.filter(shipment__courier=g["courier"])
    if g.get("from"):
        rows = rows.filter(created_at__date__gte=parse_day(g["from"], date(2000, 1, 1)))
    if g.get("to"):
        rows = rows.filter(created_at__date__lte=parse_day(g["to"], date(2999, 1, 1)))
    return rows


NEXT = {
    F_.VERIFY: "Move to shipping", F_.PACKING: "Pack and book", F_.BOOKED: "Hand to courier",
    F_.SHIPPED: "Track delivery", F_.OUT: "Confirm delivery", F_.UNPAID: "Awaiting payment",
}  # fmt: skip


def next_step(o: Order) -> str:
    if any(not a.resolution for a in o.attempts.all()):
        return "Resolve failed delivery"
    if o.returns == "inbound":
        return "Receive return"
    if o.returns == "refund_due":
        return "Refund customer"
    if o.settlement in {"pending", "mismatch"}:
        return "Settle COD"
    return NEXT.get(F_(o.fulfilment), "Completed" if o.completed else "Closed")


def order_table(request, rows) -> dict:
    page = paginate(request, rows)
    for o in page:
        o.next_step = next_step(o)
    return {
        "page": page, "statuses": F_.choices, "couriers": COURIERS,
        "purposes": Order.Purpose.choices, "revision": shipments.policy().revision,
        "connected": courier_provider() is not None,
    }  # fmt: skip


def queues(actor) -> list[tuple[str, int, str, str]]:
    n = dict(Order.objects.order_by().values_list("fulfilment").annotate(Count("id")))
    rows = []
    if actor.dispatch:
        issues = Order.objects.filter(attempts__resolution="").distinct().count()
        rows = [
            ("New orders", n.get("verify", 0), "/orders/?status=verify", "orders"),
            ("Packing queue", n.get("packing", 0), "/packing/", "packing"),
            ("Ready to ship", n.get("booked", 0), "/shipping/?status=booked", "shipping"),
            ("In transit", n.get("shipped", 0) + n.get("out", 0), "/shipping/", "shipping"),
            ("Failed deliveries", issues, "/ndr/", "ndr"),
        ]
    if actor.returns:
        inbound = Order.objects.filter(returns="inbound").count()
        rows.append(("Returns to receive", inbound, "/returns/?view=inbound", "returns"))
    return rows


def pack_progress(rows) -> list[Order]:
    found = list(rows)
    for o in found:
        pack = getattr(o, "pack", None)
        o.done = bool(pack and pack.done_at)
        o.units = [
            (x, pack.counts.get(x.product.slug, 0) if pack else 0) for x in o.lines.all()
        ]  # fmt: skip
    return found


def overview(request) -> dict:
    p = period(request, all_time=dashboard.first_day())
    return {
        **p, "data": dashboard.overview(p["start"], p["end"]), "queues": queues(request.actor),
        "alerts": alerts(request.actor)[:5],
        "recent": order_table(request, order_query()[:6])["page"],
    }  # fmt: skip


def work(request) -> dict:
    today = timezone.localdate()
    mine = reports.staff_performance(today, today, request.actor.id)
    rows = order_query()
    if request.actor.dispatch:
        rows = rows.filter(fulfilment__in=[F_.VERIFY, F_.PACKING, F_.BOOKED])
    else:
        rows = rows.filter(returns="inbound")
    return {"queues": queues(request.actor), "mine": mine[0] if mine else None,
            **order_table(request, rows.order_by("created_at"))}  # fmt: skip


def orders(request) -> dict:
    """Orders with a payment. Unpaid website orders have their own tab, but a search finds all."""
    g, rows = request.GET, find_orders(request, order_query())
    waiting = Q(payment__in=[Order.Payment.PENDING, Order.Payment.FAILED])
    view = "unpaid" if g.get("view") == "unpaid" else ""
    q = g.get("q", "").strip()[:100]
    status = g.get("status")
    if view:
        rows = rows.filter(waiting)
    elif not q and status not in F_.values:
        rows = rows.exclude(waiting)
    views = SavedView.objects.filter(user=request.user, brand=require_brand())
    return {"views": views, "saved": g.urlencode(), "view": view,
            "unpaid": Order.objects.filter(fulfilment=F_.UNPAID).count(),
            **order_table(request, rows)}  # fmt: skip


def private_orders(request) -> dict:
    page = paginate(request, Invitation.objects.select_related("product", "order"))
    now, rows = timezone.now(), []
    for i in page:
        state = (
            "Ordered" if i.order else "Withdrawn" if i.revoked_at
            else "Expired" if i.expires_at <= now else "Open"
        )  # fmt: skip
        rows.append({
            "id": i.pk, "product": str(i.product), "price": i.price, "phone": i.phone,
            "state": state, "created_at": i.created_at, "expires_at": i.expires_at,
            "link": invitations.link(i) if state == "Open" else "",
            "order": {"id": i.order.id, "reference": i.order.reference} if i.order else None,
        })  # fmt: skip
    page.object_list = rows
    return {"page": page}


def shipping(request) -> dict:
    rows = order_query().filter(fulfilment__in=[F_.PACKING, F_.BOOKED, F_.SHIPPED, F_.OUT])
    return order_table(request, find_orders(request, rows))


def packing(request) -> dict:
    rows = order_query().filter(fulfilment=F_.PACKING).select_related("pack")
    page = paginate(request, find_orders(request, rows).order_by("created_at"), 10)
    pack_progress(page)
    return {"page": page, "policy": shipments.policy()}


def ndr(request) -> dict:
    view = request.GET.get("view", "open")
    base = order_query().distinct()
    groups = {
        "open": base.filter(attempts__resolution=""),
        "transit": base.filter(fulfilment__in=[F_.SHIPPED, F_.OUT]).exclude(
            attempts__resolution=""),
        "rto": base.filter(fulfilment=F_.RTO),
        "recovered": base.filter(fulfilment=F_.DELIVERED, attempts__isnull=False),
    }  # fmt: skip
    names = {"open": "Needs action", "transit": "In transit", "rto": "Return to origin",
             "recovered": "Recovered"}  # fmt: skip
    view = view if view in groups else "open"
    reasons = (
        Order.objects.filter(fulfilment=F_.RTO).values_list("case__reason")
        .annotate(n=Count("id")).order_by("-n")
    )  # fmt: skip
    return {
        "tabs": [(k, names[k], q.count()) for k, q in groups.items()], "view": view,
        "page": paginate(request, groups[view]), "couriers": reports.couriers(),
        "reasons": reasons,
    }  # fmt: skip


def returns(request) -> dict:
    view = request.GET.get("view", "all")
    base = order_query().select_related("replacement")
    rows = base.exclude(returns="none").exclude(case=None)
    if view == "eligible":
        rows = base.filter(fulfilment=F_.DELIVERED, returns="none")
    elif view in Order.Returns.values:
        rows = rows.filter(returns=view)
    tabs = [("all", "All"), ("eligible", "Eligible"), *Order.Returns.choices[1:]]
    return {"tabs": tabs, "view": view, "page": paginate(request, find_orders(request, rows))}


def risk(request) -> dict:
    high = finance.policy().high_cod
    page = paginate(request, order_query().filter(fulfilment=F_.VERIFY), 50)
    for o in page:
        o.flags = reports.risk(o, high)
    return {"page": page, "high": high}


def couriers(request) -> dict:
    p = shipments.policy()
    provider = courier_provider()
    keys = ("revision", "cod", "prepaid", "enabled", "override")
    initial = {k: getattr(p, k) for k in keys} | {"fee_limit": p.fee_limit // 100}
    return {"initial": initial, "policy": p, "couriers": reports.couriers(),
            "connected": provider is not None,
            "live": bool(provider and provider.live)}  # fmt: skip


def customers(request) -> dict:
    q = request.GET.get("q", "").strip()[:100]
    rows = Customer.objects.order_by("name").prefetch_related(
        "orders__lines__product", "orders__case", "orders__shipment"
    )
    if q:
        rows = rows.filter(Q(name__icontains=q) | Q(email__icontains=q) | Q(phone__icontains=q))
    if request.GET.get("tag") in Customer.Tag.values:
        rows = rows.filter(tag=request.GET["tag"])
    page = paginate(request, rows)
    for c in page:
        found = customer_summary(c)
        c.summary = {**found, "orders": found["orders"][:10], "total": len(found["orders"])}
        c.initial = {"tag": c.tag, "notes": c.notes}
    return {"page": page, "tags": Customer.Tag.values}


def messages(request) -> dict:
    return {"page": paginate(request, Message.objects.all(), 50),
            "connected": sms_gateway() is not None}  # fmt: skip


def recovery(request) -> dict:
    rows = CheckoutDraft.objects.select_related("order")
    return {"page": paginate(request, rows), "idle_before": timezone.now() - IDLE,
            "connected": sms_gateway() is not None}  # fmt: skip


def products(request) -> dict:
    g = request.GET
    if g.get("new") or g.get("edit"):
        p = Product.objects.select_related("stock").filter(slug=g.get("edit", "")).first()
        initial: dict = {"revision": 0, "previous_stock": 0, "stock": 0}
        if p:
            keys = ("slug", "name", "color", "family", "description", "features")
            initial = {k: getattr(p, k) for k in keys} | {
                "price": p.price // 100, "original_price": p.original_price // 100,
                "images": "\n".join(p.images), "stock": p.stock.available,
            }  # fmt: skip
        return {"editing": True, "product": p, "initial": initial}
    rows = Product.objects.select_related("stock").filter(archived=g.get("view") == "archived")
    if g.get("view") == "low":
        rows = reports.low_stock()
    q = g.get("q", "").strip()[:100]
    if q:
        rows = rows.filter(Q(slug__icontains=q) | Q(name__icontains=q) | Q(color__icontains=q))
    return {"page": paginate(request, rows), "view": g.get("view", "")}


def warehouse(request) -> dict:
    page = paginate(request, StockItem.objects.select_related("product")
                    .prefetch_related("bins__location").order_by("product_id"))  # fmt: skip
    for s in page:
        s.places = [(k, n) for k, n in balances(s).items() if n]
    return {"page": page, "locations": Location.objects.order_by("name")}


def movements(request) -> dict:
    q = request.GET.get("q", "").strip()[:100]
    rows = Movement.objects.select_related("product")
    if q:
        rows = rows.filter(Q(product__slug__icontains=q) | Q(product__name__icontains=q)
                           | Q(product__color__icontains=q) | Q(reason__icontains=q)
                           | Q(reference__icontains=q))  # fmt: skip
    return {"page": paginate(request, rows, 50),
            "products": Product.objects.select_related("stock"),
            "selected": StockItem.objects.select_related("product")
            .filter(product__slug=request.GET.get("sku", "")).first()}  # fmt: skip


def forecast(request) -> dict:
    p = finance.policy()
    initial = {"days": p.forecast_days, "lead": p.lead_days, "buffer": p.buffer_days,
               "high": p.high_cod // 100}  # fmt: skip
    return {"rows": reports.forecast(), "initial": initial}


def suppliers(request) -> dict:
    rows = list(Supplier.objects.prefetch_related("purchases__lines", "purchases__payments"))
    s: Any
    for s in rows:
        s.owed = sum(p.balance for p in s.purchases.all())
        s.initial = {k: getattr(s, k) for k in ("name", "contact", "phone", "email", "notes")}
    return {"rows": rows}


def purchases(request) -> dict:
    rows = PurchaseOrder.objects.select_related("supplier").prefetch_related(
        "lines__product", "payments"
    )
    return {"page": paginate(request, rows, 15), "suppliers": Supplier.objects.filter(active=True),
            "products": Product.objects.filter(archived=False),
            "today": timezone.localdate()}  # fmt: skip


def payments(request) -> dict:
    q = request.GET.get("q", "").strip()[:100]
    rows = PaymentEntry.objects.select_related("order")
    if q:
        code = q.removeprefix("GG")
        rows = rows.filter(Q(order_id__iendswith=code) | Q(reference__icontains=q))
    if request.GET.get("kind") in PaymentEntry.Kind.values:
        rows = rows.filter(kind=request.GET["kind"])
    gateway = payment_gateway()
    return {"page": paginate(request, rows, 50), "kinds": PaymentEntry.Kind.choices,
            "cash": reports.cash(), "mode": gateway.mode if gateway else "off"}  # fmt: skip


def finance_page(request) -> dict:
    rows = order_query().filter(fulfilment__in=[F_.DELIVERED, F_.RTO])
    if request.GET.get("view") == "pending":
        rows = rows.filter(settlement__in=["pending", "mismatch"])
    return {"cash": reports.cash(), "page": paginate(request, rows),
            "transfers": Remittance.objects.all()[:50], "missing": missing().count(),
            "exceptions": Order.objects.filter(settlement="mismatch").count()}  # fmt: skip


def expenses(request) -> dict:
    p = period(request)
    rows = Expense.objects.filter(spent__range=(p["start"], p["end"]))
    total = sum(e.amount for e in rows if not e.voided)
    return {**p, "page": paginate(request, rows, 50), "total": total,
            "initial": {"spent": p["today"]}}  # fmt: skip


def capital(request) -> dict:
    return {"page": paginate(request, Capital.objects.all(), 50), "money": dashboard.balance(),
            "initial": {"day": timezone.localdate()}}  # fmt: skip


def profit(request) -> dict:
    p = period(request)
    return {**p, "p": reports.profit_and_loss(p["start"], p["end"])}


def gst(request) -> dict:
    p, rule = period(request), finance.policy()
    initial = {"rate": rule.tax_rate, "state": rule.tax_state, "hsn": rule.tax_hsn,
               "registration": rule.tax_registration, "legal_name": rule.legal_name,
               "address": rule.address}  # fmt: skip
    return {**p, "rows": list(tax_orders(p["start"], p["end"]))[:500], "initial": initial,
            "registered": bool(rule.tax_registration)}  # fmt: skip


def performance(request) -> dict:
    p = period(request)
    return {**p, "people": reports.staff_performance(p["start"], p["end"])}


def daily(request) -> dict:
    today = timezone.localdate()
    return {"today": today, "live": reports.daily(today), "rows": DailyReport.objects.all()[:90]}


def team(request) -> dict:
    rows = Membership.objects.filter(brand_id=require_brand()).select_related("user")
    return {"rows": rows.order_by("-active", "role"), "roles": sorted(STAFF)}  # fmt: skip


@dataclass(frozen=True)
class Page:
    title: str
    group: str
    icon: str
    roles: set[str]
    data: Callable


def nothing(request) -> dict:
    return {}


def new_order(request) -> dict:
    products = Product.objects.filter(archived=False).select_related("stock")
    return {"products": products, "today": timezone.localdate(),
            "methods": payments_service.METHODS, "purposes": Order.Purpose.choices}  # fmt: skip


PAGES: dict[str, Page] = {
    "overview": Page("Overview", "Workspace", icon="layout-dashboard", roles=OWNER, data=overview),
    "work": Page("My work", "Workspace", icon="clipboard-list", roles=STAFF, data=work),
    "alerts": Page("Notifications", "Workspace", icon="bell", roles=ANYONE,
                   data=lambda r: {"rows": alerts(r.actor)}),
    # What shoppers see and do on the website.
    "products": Page("Products", "Website", icon="package", roles=OWNER, data=products),
    "coupons": Page("Coupons", "Website", icon="ticket", roles=OWNER,
                    data=lambda r: {"rows": Coupon.objects.all()}),
    "reviews": Page("Reviews", "Website", icon="star", roles=OWNER, data=lambda r: {
        "page": paginate(r, Review.objects.select_related("product").order_by("approved", "-id"))
    }),
    "recovery": Page("Abandoned carts", "Website", icon="history", roles=OWNER, data=recovery),
    "private-orders": Page("Private orders", "Website", icon="link", roles=OWNER,
                           data=private_orders),
    # Every order arrives here, then goes on to Shipping.
    "orders": Page("Orders", "Orders", icon="shopping-bag", roles=DISPATCH, data=orders),
    "new-order": Page("New order", "Orders", icon="shopping-cart", roles=SELLERS,
                      data=new_order),
    "risk": Page("COD review", "Orders", icon="shield-alert", roles=DISPATCH, data=risk),
    "packing": Page("Packing station", "Shipping", icon="scan-barcode", roles=DISPATCH,
                    data=packing),
    "shipping": Page("Shipping", "Shipping", icon="truck", roles=DISPATCH, data=shipping),
    "ndr": Page("Delivery issues", "Shipping", icon="triangle-alert", roles=DISPATCH, data=ndr),
    "returns": Page("Returns", "Shipping", icon="undo-2", roles=RETURNS, data=returns),
    "couriers": Page("Couriers", "Shipping", icon="route", roles=OWNER, data=couriers),
    "warehouse": Page("Warehouse", "Warehouse", icon="warehouse", roles=OWNER, data=warehouse),
    "movements": Page("Stock history", "Warehouse", icon="arrow-left-right", roles=OWNER,
                      data=movements),
    "forecast": Page("Stock forecast", "Warehouse", icon="chart-line", roles=OWNER,
                     data=forecast),
    "purchases": Page("Purchase orders", "Warehouse", icon="clipboard-check", roles=OWNER,
                      data=purchases),
    "suppliers": Page("Suppliers", "Warehouse", icon="building-2", roles=OWNER, data=suppliers),
    "customers": Page("Customers", "Customers", icon="contact", roles=OWNER, data=customers),
    "messages": Page("Messages", "Customers", icon="message-circle", roles=OWNER,
                     data=messages),
    "payments": Page("Payments", "Finance", icon="credit-card", roles=OWNER, data=payments),
    "finance": Page("COD settlements", "Finance", icon="wallet", roles=OWNER, data=finance_page),
    "costs": Page("Product margins", "Finance", icon="calculator", roles=OWNER,
                  data=lambda r: {"rows": reports.margins()}),
    "expenses": Page("Expenses", "Finance", icon="receipt", roles=OWNER, data=expenses),
    "capital": Page("Owner money", "Finance", icon="landmark", roles=OWNER, data=capital),
    "profit": Page("Profit and loss", "Finance", icon="chart-pie", roles=OWNER, data=profit),
    "gst": Page("GST report", "Finance", icon="file-spreadsheet", roles=OWNER, data=gst),
    "daily": Page("Daily reports", "Reports", icon="calendar-days", roles=OWNER, data=daily),
    "performance": Page("Staff performance", "Reports", icon="timer", roles=OWNER,
                        data=performance),
    "exports": Page("Exports", "Reports", icon="download", roles=OWNER,
                    data=lambda r: {**period(r), "reports": list(REPORTS)}),
    "team": Page("Staff access", "Settings", icon="users", roles=OWNER, data=team),
    "activity": Page("Activity", "Settings", icon="list", roles=OWNER,
                     data=lambda r: {"page": paginate(r, Activity.objects.all(), 50)}),
    "security": Page("Security", "Settings", icon="shield-check", roles=ANYONE, data=nothing),
    "mobile": Page("Mobile app", "Settings", icon="smartphone", roles=ANYONE, data=nothing),
}  # fmt: skip


def navigation(actor) -> list[tuple[str, list[tuple[str, Page]]]]:
    groups: dict[str, list] = {}
    for key, page in PAGES.items():
        if actor.role in page.roles:
            groups.setdefault(page.group, []).append((key, page))
    return list(groups.items())
