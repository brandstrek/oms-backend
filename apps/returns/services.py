from django.utils import timezone

from apps.audit.services import work
from apps.inventory.services import lock_stock
from apps.notifications.services import message_for
from apps.orders import services as orders
from apps.orders import workflow
from apps.orders.models import Order
from core.actors import Actor
from core.errors import check
from core.tenancy import brand_atomic

from .models import ReturnCase

K, R = ReturnCase.Kind, Order.Returns


def open_case(actor: Actor, *, order_id: str, kind: str, reason: str) -> str:
    check(actor.returns, "Owner or appropriate staff access required.")
    if kind == K.FAILED:
        from apps.shipments.services import start_rto

        return start_rto(actor, order_id=order_id, reason=reason)
    check(kind in {K.RETURN, K.EXCHANGE}, "Choose a return type.")
    with brand_atomic():
        order = workflow.lock(order_id)
        check(
            order.fulfilment == Order.Fulfilment.DELIVERED and order.returns == R.NONE,
            "Check order status or existing case.",
        )
        amount = order.total if kind == K.RETURN else 0
        ReturnCase.objects.create(order=order, kind=kind, reason=reason, amount=amount)
        workflow.move(order, "returns", R.INBOUND, actor, f"{kind}: {reason}")
    return f"{kind} opened · {order.reference}"


def receive(actor: Actor, *, order_id: str, restock: bool, inspection: str = "") -> str:
    """Record receipt and quality inspection. Then refund, replace or close."""
    check(actor.returns, "Owner or appropriate staff access required.")
    with brand_atomic():
        order = workflow.lock(order_id)
        check(order.returns == R.INBOUND, "Return already processed or missing.")
        case = order.case
        case.restocked, case.inspection, case.received_at = restock, inspection, timezone.now()
        case.save()
        if case.kind == K.EXCHANGE:
            replacement = orders.replacement(actor, order)
            workflow.move(order, "returns", R.REPLACED, actor, replacement.reference)
        else:
            workflow.move(order, "returns", R.REFUND_DUE if case.amount else R.CLOSED, actor)
        if restock:
            orders.restock(order, f"Restocked · {case.kind}", actor)
        else:
            lines = list(order.lines.all())
            stock = lock_stock(x.product_id for x in lines)
            for x in lines:
                stock[x.product_id].damaged += x.quantity
                stock[x.product_id].save(update_fields=["damaged"])
        work(actor, "Return received", order.reference)
        message_for(order, "Return received")
    return f"Received {order.reference} · {'restocked' if restock else 'damaged'}"
