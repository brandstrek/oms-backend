import logging
import uuid
from datetime import timedelta

from django.db import IntegrityError
from django.db.models import Sum
from django.utils import timezone

from apps.integrations.couriers import refuse_if_booked
from apps.integrations.payments import payment_gateway
from apps.orders import workflow
from apps.orders.models import Order
from core.actors import Actor
from core.errors import OmsError, check
from core.tenancy import brand_atomic

from .models import PaymentEntry, WebhookEvent

log = logging.getLogger(__name__)
K, P = PaymentEntry.Kind, Order.Payment
CLOSED = "Online payment is not open yet. Please contact us to order."
METHODS = ["UPI", "Bank transfer", "Cash", "Card", "Razorpay"]


def entry(
    order: Order, kind: str, amount: int, provider: str, reference: str, note: str = ""
) -> PaymentEntry:
    check(
        not PaymentEntry.objects.filter(reference=reference).exists(),
        "This payment reference is already recorded.",
    )
    return PaymentEntry.objects.create(
        order=order, kind=kind, amount=amount, reference=reference, note=note,
        provider=provider, created_at=timezone.now(),
    )  # fmt: skip


def captured(order: Order) -> int:
    """Online money held for an order after refunds and reversals."""
    kinds = [K.CAPTURE, K.REFUND, K.REVERSAL]
    return order.payments.filter(kind__in=kinds).aggregate(n=Sum("amount"))["n"] or 0


def capture(order: Order, actor: Actor, provider: str, reference: str) -> None:
    """Record the money for a locked, unpaid order and release it to the team."""
    from apps.finance.services import next_invoice

    entry(order, K.CAPTURE, order.due, provider, reference)
    order.invoice_number = next_invoice()
    workflow.move(order, "payment", P.ADVANCE if order.is_cod else P.PAID, actor)
    workflow.move(order, "fulfilment", Order.Fulfilment.VERIFY, actor, "Payment verified")


def start(order: Order) -> dict:
    """Open the payment window for a website order. A retry gets the same payment."""
    gateway = payment_gateway()
    if gateway is None:
        raise OmsError(CLOSED)
    F = Order.Fulfilment
    if order.fulfilment in {F.EXPIRED, F.CANCELLED} and not captured(order):
        return {"id": order.id, "expired": True}
    if order.fulfilment != F.UNPAID:
        return {"id": order.id, "paid": True}
    if not order.gateway_order:
        opened = gateway.start(order.id, order.due)
        # When two requests arrive together, both must use the payment that was saved first.
        Order.objects.filter(pk=order.pk, gateway_order="").update(gateway_order=opened)
        order.refresh_from_db(fields=["gateway_order"])
    return {"id": order.id, "provider": order.gateway_order, "key": gateway.key,
            "amount": order.due}  # fmt: skip


def confirm(actor: Actor, *, order_id: str, payload: dict) -> None:
    """Accept a signed payment answer. Repeating it changes nothing."""
    gateway = payment_gateway()
    if gateway is None:
        raise OmsError(CLOSED)
    provider_order = (
        Order.objects.filter(pk=order_id).values_list("gateway_order", flat=True).first()
    )
    if not provider_order:
        raise OmsError("Unknown payment.")
    # Ask the gateway before locking the order. It may answer slowly.
    _received(order_id, actor, gateway.name, gateway.confirm(provider_order, payload))


def webhook(actor: Actor, *, body: bytes, signature: str) -> None:
    """Record a payment that the gateway reports, also when the shopper closed the page."""
    gateway = payment_gateway()
    if gateway is None:
        raise OmsError(CLOSED)
    found = gateway.event(body, signature)
    if found is None:
        return
    provider_order, reference = found
    order_id = (
        Order.objects.filter(gateway_order=provider_order).values_list("pk", flat=True).first()
    )
    if order_id is None:  # Another application may use the same Razorpay account.
        log.warning("Payment %s belongs to no order", reference)
        return
    _received(order_id, actor, gateway.name, reference)


def _waiting():
    """Website orders that opened a payment but hold no money yet."""
    F = Order.Fulfilment
    return Order.objects.filter(
        fulfilment__in=[F.UNPAID, F.EXPIRED, F.CANCELLED], payments__isnull=True
    ).exclude(gateway_order="")


def check_payment(actor: Actor, *, order_id: str) -> str:
    """Ask the gateway about one order, when its confirmation did not arrive."""
    check(actor.dispatch, "Owner or appropriate staff access required.")
    gateway = payment_gateway()
    if gateway is None:
        raise OmsError("Razorpay is not connected.")
    order = _waiting().filter(pk=order_id).first()
    if order is None:
        raise OmsError("This order has no open online payment.")
    reference = gateway.paid(order.gateway_order)
    if reference is None:
        raise OmsError("Razorpay has received no money for this order.")
    _received(order.pk, actor, gateway.name, reference)
    order.refresh_from_db()
    if order.fulfilment == Order.Fulfilment.VERIFY:
        return f"Payment found · {order.reference}"
    return f"Payment found after the order closed. Refund it · {order.reference}"


def find_payments(actor: Actor) -> int:
    """Ask the gateway about recent unpaid orders. A lost confirmation then loses no order."""
    gateway = payment_gateway()
    if gateway is None:
        return 0
    recent = _waiting().filter(created_at__gt=timezone.now() - timedelta(hours=2))
    count = 0
    for order_id, opened in list(recent.values_list("pk", "gateway_order")[:25]):
        try:
            reference = gateway.paid(opened)
        except OmsError:
            break  # The next run asks again.
        if reference is None:
            continue
        try:
            _received(order_id, actor, gateway.name, reference)
            count += 1
        except OmsError as e:
            log.warning("Payment %s was not applied: %s", reference, e)
    return count


def _received(order_id: str, actor: Actor, provider: str, reference: str) -> None:
    with brand_atomic():
        order = workflow.lock(order_id)
        if order.payments.filter(reference=reference).exists():
            return
        state = Order.Fulfilment(order.fulfilment)
        if state == Order.Fulfilment.UNPAID:
            capture(order, actor, provider, reference)
        else:
            closed = {Order.Fulfilment.EXPIRED, Order.Fulfilment.CANCELLED}
            check(state in closed, "This order is already paid. Contact us about this payment.")
            _late(order, actor, provider, reference)


def _late(order: Order, actor: Actor, provider: str, reference: str) -> None:
    """Money arrived after the order closed and its stock was released. The owner refunds it."""
    from apps.returns.models import ReturnCase

    entry(order, K.CAPTURE, order.due, provider, reference, "Arrived after the order closed")
    if order.payment in {P.PENDING, P.FAILED}:
        workflow.move(order, "payment", P.REVIEW, actor, "Late payment")
    ReturnCase.objects.update_or_create(
        order=order,
        defaults={"kind": ReturnCase.Kind.CANCELLATION, "reason": "Payment after the order closed",
                  "amount": captured(order)},
    )  # fmt: skip
    if order.returns != Order.Returns.REFUND_DUE:
        workflow.move(order, "returns", Order.Returns.REFUND_DUE, actor)


def refund(actor: Actor, *, order_id: str, method: str, reference: str = "") -> str:
    """Record a refund that the owner has sent."""
    check(actor.owner, "Owner access required.")
    with brand_atomic():
        order = workflow.lock(order_id)
        check(order.returns == Order.Returns.REFUND_DUE, "No refund pending.")
        amount = order.case.amount
        check(reference or method == "Cash", "Enter the reference of the refund.")
        entry(order, K.REFUND, -amount, method, f"{method}:{reference or order.reference}-refund")
        workflow.move(order, "returns", Order.Returns.REFUNDED, actor)
    return f"Refund of ₹{amount // 100} recorded for {order.reference}"


def reverse(actor: Actor, *, order_id: str, reason: str) -> str:
    """Record a bank reversal. Unshipped orders are cancelled and stock is released."""
    from apps.orders.services import restock

    F = Order.Fulfilment
    check(actor.owner, "Owner access required.")
    with brand_atomic():
        order = workflow.lock(order_id)
        amount = captured(order)
        check(
            amount > 0 and order.fulfilment in {F.VERIFY, F.PACKING}
            and order.returns == Order.Returns.NONE,
            "Only a paid, unbooked order can be reversed.",
        )  # fmt: skip
        if order.fulfilment == F.PACKING:
            refuse_if_booked(order.reference)
        entry(order, K.REVERSAL, -amount, "reversal", f"rev_{uuid.uuid4().hex}", reason)
        workflow.move(order, "payment", P.REVERSED, actor, reason)
        restock(order, "Payment reversed", actor)
        workflow.move(order, "fulfilment", F.CANCELLED, actor, "Payment reversed")
    return f"Payment reversed for {order.reference}"


def once(provider: str, event_id: str, kind: str) -> bool:
    """Return True only for the first delivery of a webhook event."""
    try:
        with brand_atomic():
            WebhookEvent.objects.create(provider=provider, event_id=event_id, kind=kind)
        return True
    except IntegrityError:
        return False
