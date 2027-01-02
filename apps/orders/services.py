from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.audit.services import work
from apps.catalog.models import Coupon, Product
from apps.customers.models import Customer
from apps.finance.services import next_invoice, policy, tax_snapshot
from apps.integrations.couriers import refuse_if_booked
from apps.inventory import services as stock_service
from apps.inventory.models import StockItem
from apps.notifications.services import message_for
from apps.payments import services as payments
from core.actors import SYSTEM, Actor
from core.errors import OmsError, check
from core.ids import order_token
from core.money import rupees
from core.tenancy import brand_atomic, brand_db

from . import workflow
from .models import Order, OrderLine

F, R = Order.Fulfilment, Order.Returns
ADVANCE = rupees(100)


@dataclass(frozen=True)
class QuotedLine:
    product: Product
    quantity: int
    price: int
    title: str


@dataclass(frozen=True)
class Quote:
    lines: list[QuotedLine]
    coupon: str
    discount: int
    total: int
    due: int


def quote(items: list[dict], coupon: str, partial: bool) -> Quote:
    slugs = [i["slug"] for i in items]
    check(len(set(slugs)) == len(slugs), "Duplicate bag line.")
    products = {
        p.slug: p
        for p in Product.objects.filter(slug__in=slugs, archived=False).select_related("stock")
    }
    lines = []
    for i in items:
        p = products.get(i["slug"])
        if p is None:
            raise OmsError("Unknown product.")
        check(
            i["quantity"] <= p.stock.available,
            f"{p} — {p.stock.available} available. Update your quantity.",
        )
        lines.append(QuotedLine(p, i["quantity"], p.price, str(p)))
    subtotal = sum(x.quantity * x.price for x in lines)
    discount = 0
    if coupon:
        c = Coupon.objects.filter(code=coupon, percent__gt=0).first()
        if c is None:
            raise OmsError("Invalid or inactive coupon.")
        check(subtotal >= c.minimum, f"Minimum spend is ₹{c.minimum // 100}")
        # The legacy checkout rounds discounts down to a whole rupee.
        discount = rupees(subtotal * c.percent // 10_000)
    total = subtotal - discount
    check(not partial or total > ADVANCE, "Select full payment for totals up to ₹100.")
    return Quote(lines, coupon, discount, total, ADVANCE if partial else total)


def _replay(order: Order, items, coupon, partial, expected, address) -> Order:
    """Return the first order for a repeated request. Reject a request that differs."""
    same = (
        order.total == expected
        and order.coupon == coupon
        and partial == order.is_cod
        and [(x.product.slug, x.quantity) for x in order.lines.select_related("product")]
        == [(i["slug"], i["quantity"]) for i in items]
    )
    check(same, "Start a new checkout.")
    check(
        order.fulfilment in {F.UNPAID, F.VERIFY, F.PACKING, F.BOOKED, F.SHIPPED, F.OUT, F.DELIVERED}
        and order.address == address,
        "This checkout has already started. Check your private order link.",
    )
    return order


def reserve(
    actor: Actor, *, request: str, items: list[dict], coupon: str, partial: bool,
    expected: int, address: dict,
) -> Order:  # fmt: skip
    """Price a website order and hold its stock until the payment is confirmed."""
    args = (items, coupon, partial, expected, address)
    try:
        with brand_atomic():
            existing = Order.objects.filter(request=request).first()
            if existing:
                return _replay(existing, *args)
            ids = Product.objects.filter(slug__in=[i["slug"] for i in items]).values_list("id")
            stock = stock_service.lock_stock(i for (i,) in ids)
            # A twin request may have finished while this one waited for the lock.
            existing = Order.objects.filter(request=request).first()
            if existing:
                return _replay(existing, *args)
            q = quote(items, coupon, partial)
            check(q.total == expected, "Your total changed. Reapply the coupon.")
            return _create(actor, q, address, stock, request=request)
    except IntegrityError:
        existing = Order.objects.filter(request=request).first()
        if existing is None:
            raise
        return _replay(existing, *args)


def _customer(address: dict) -> Customer:
    """Find the customer by email, or by phone when the order has no email."""
    email, phone = address["email"].lower(), address["phone"]
    values = {k: address[k] for k in ("name", "phone", "city")}
    found = Customer.objects.filter(email=email).first() if email else None
    if found is None:
        same_phone = Customer.objects.filter(phone=phone).order_by("id")
        found = (same_phone.filter(email=None) if email else same_phone).first()
    if found is None:
        try:
            with brand_atomic():
                return Customer.objects.create(email=email or None, **values)
        except IntegrityError:  # Another order created this customer a moment ago.
            found = Customer.objects.get(email=email)
    for k, v in values.items():
        setattr(found, k, v or getattr(found, k))
    found.email = found.email or email or None
    found.save()
    return found


def _create(
    actor: Actor, q: Quote, address: dict, stock: dict[int, StockItem], *,
    request: str | None = None, purpose: str = Order.Purpose.SALE,
    placed: datetime | None = None, replacement_for: Order | None = None,
) -> Order:  # fmt: skip
    order = Order.objects.create(
        id=order_token(), request=request, purpose=purpose, customer=_customer(address),
        address=address, coupon=q.coupon, discount=q.discount, total=q.total, due=q.due,
        fulfilment=F.UNPAID, payment=Order.Payment.PENDING,
        tax=tax_snapshot() if q.total else None,
        replacement_for=replacement_for, created_at=placed or timezone.now(),
    )  # fmt: skip
    reason = "Replacement" if replacement_for else Order.Purpose(purpose).label
    ref = (replacement_for or order).reference
    for line in q.lines:
        item = stock[line.product.pk]
        stock_service.move(item, -line.quantity, "Order" if reason == "Sale" else reason, ref,
                           actor)  # fmt: skip
        OrderLine.objects.create(
            order=order, product=line.product, title=line.title, quantity=line.quantity,
            price=line.price, unit_cost=item.unit_cost,
        )  # fmt: skip
    workflow.created(order, actor)
    return order


def _release(order: Order, payment: str, actor: Actor) -> None:
    """Hand an order that needs no payment now to the team."""
    if order.total:
        order.invoice_number = next_invoice()
    workflow.move(order, "payment", payment, actor)
    workflow.move(order, "fulfilment", F.VERIFY, actor)


def create(
    actor: Actor, *, purpose: str, items: list[dict], discount: int, paid: int, method: str,
    reference: str, handover: bool, day: date, address: dict,
) -> str:  # fmt: skip
    """Enter an order that arrived by phone, chat or in person. Amounts are in paise.

    Promotion and shooting orders are free. Their goods still count as a cost.
    """
    check(actor.owner or actor.role == "Operations", "Owner or Operations access required.")
    check(day <= timezone.localdate(), "Use today or an earlier date.")
    sale = purpose == Order.Purpose.SALE
    if not handover:
        check(all(address[k] for k in ("street", "city", "state", "pin")),
              "Enter the full delivery address.")  # fmt: skip
    address["state"] = address["state"] or policy().tax_state
    with brand_atomic():
        ids = Product.objects.filter(slug__in=[i["slug"] for i in items]).values_list("id")
        stock = stock_service.lock_stock(i for (i,) in ids)
        q = quote(items, "", False)
        if sale:
            check(discount < q.total, "The discount must be less than the total.")
            total = q.total - discount
            check(paid <= total, "The payment exceeds the total.")
            check(paid == total or not handover, "Record the full payment before you hand over.")
            q = Quote(q.lines, "", discount, total, paid)
        else:
            check(not paid and not discount, "This order is free. Remove the amounts.")
            q = Quote([QuotedLine(x.product, x.quantity, 0, x.title) for x in q.lines], "", 0, 0, 0)
        placed = None
        if day != timezone.localdate():
            placed = timezone.make_aware(datetime.combine(day, time(12)))
        order = _create(actor, q, address, stock, purpose=purpose, placed=placed)
        if paid:
            check(reference or method == "Cash", "Enter the payment reference.")
            payments.capture(order, actor, method, f"{method}:{reference or order.reference}")
        else:
            _release(order, Order.Payment.COD if sale else Order.Payment.FREE, actor)
        if handover:
            hand_over(actor, order_id=order.id)
    return f"{order.reference} {'handed over' if handover else 'added to Orders'}"


def hand_over(actor: Actor, *, order_id: str) -> str:
    """Give the goods to the customer in person, without a courier."""
    check(actor.dispatch, "Owner or appropriate staff access required.")
    with brand_atomic():
        order = workflow.lock(order_id)
        check(order.fulfilment in {F.VERIFY, F.PACKING}, "This order already left.")
        check(not order.is_cod, "A balance is open. Send this order with a courier.")
        if order.fulfilment == F.PACKING:
            refuse_if_booked(order.reference)
        now = timezone.now()
        order.verified_at, order.delivered_at = order.verified_at or now, now
        workflow.move(order, "fulfilment", F.DELIVERED, actor, "Handed over in person")
        work(actor, "Handed over", order.reference)
    return f"Handed over {order.reference}"


def replacement(actor: Actor, order: Order) -> Order:
    """Reserve the same items again, free of charge."""
    lines = list(order.lines.select_related("product"))
    stock = stock_service.lock_stock(x.product_id for x in lines)
    q = Quote([QuotedLine(x.product, x.quantity, 0, x.title) for x in lines], "", 0, 0, 0)
    new = _create(actor, q, order.address, stock, request="replacement-" + order.id,
                  purpose=order.purpose, replacement_for=order)  # fmt: skip
    _release(new, Order.Payment.FREE, actor)
    return new


def restock(order: Order, reason: str, actor: Actor) -> None:
    lines = list(order.lines.all())
    stock = stock_service.lock_stock(x.product_id for x in lines)
    for x in lines:
        stock_service.move(stock[x.product_id], x.quantity, reason, order.reference, actor)


def verify(actor: Actor, *, order_id: str) -> str:
    check(actor.dispatch, "Owner or appropriate staff access required.")
    with brand_atomic():
        order = workflow.lock(order_id)
        check(order.fulfilment == F.VERIFY, "This order is already in Shipping, or it is not paid.")
        order.verified_at = timezone.now()
        workflow.move(order, "fulfilment", F.PACKING, actor)
        work(actor, "Confirmed", order.reference)
        message_for(order, "Confirmed")
    return f"Moved to shipping · {order.reference}"


def cancel(actor: Actor, *, order_id: str, reason: str = "Cancelled before pickup") -> str:
    from apps.returns.models import ReturnCase

    check(actor.dispatch, "Owner or appropriate staff access required.")
    with brand_atomic():
        order = workflow.lock(order_id)
        check(
            order.fulfilment in {F.UNPAID, F.VERIFY, F.PACKING},
            "Booking already started. This order cannot be cancelled.",
        )
        if order.fulfilment == F.PACKING:
            refuse_if_booked(order.reference)
        paid = payments.captured(order)
        restock(order, "Cancelled", actor)
        workflow.move(order, "fulfilment", F.CANCELLED, actor, reason)
        ReturnCase.objects.create(
            order=order, kind=ReturnCase.Kind.CANCELLATION, reason=reason, amount=paid
        )
        workflow.move(order, "returns", R.REFUND_DUE if paid else R.CLOSED, actor)
        work(actor, "Cancelled", order.reference)
        message_for(order, "Cancelled")
    return f"Cancelled {order.reference}"


def expire_reservations(actor: Actor = SYSTEM) -> int:
    """Release stock held by unpaid orders."""
    cutoff = timezone.now() - timedelta(minutes=settings.RESERVATION_MINUTES)
    stale = Order.objects.filter(fulfilment=F.UNPAID, created_at__lt=cutoff)
    count = 0
    for pk in list(stale.values_list("pk", flat=True)):
        with brand_atomic():
            order = workflow.lock(pk)
            if order.fulfilment != F.UNPAID:
                continue
            restock(order, "Expired reservation", actor)
            workflow.move(order, "fulfilment", F.EXPIRED, actor)
            count += 1
    return count


def review_risk(actor: Actor, *, order_id: str, note: str) -> str:
    check(actor.owner, "Owner access required.")
    with brand_atomic():
        order = workflow.lock(order_id)
        check(order.fulfilment == F.VERIFY, "Order already processed.")
        order.risk_note = note
        order.save(update_fields=["risk_note"])
    return f"Reviewed {order.reference}"


def on_commit(fn) -> None:
    transaction.on_commit(fn, using=brand_db())
