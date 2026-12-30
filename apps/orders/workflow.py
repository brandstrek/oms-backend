"""The only code that may change an order state."""

from core.actors import Actor
from core.errors import OmsError, check

from .models import Order, OrderEvent

F, P, R, S = Order.Fulfilment, Order.Payment, Order.Returns, Order.Settlement

TRANSITIONS: dict[str, dict[str, set[str]]] = {
    "fulfilment": {
        F.UNPAID: {F.VERIFY, F.CANCELLED, F.EXPIRED},
        F.VERIFY: {F.PACKING, F.DELIVERED, F.CANCELLED},
        F.PACKING: {F.BOOKED, F.DELIVERED, F.CANCELLED},
        F.BOOKED: {F.SHIPPED, F.PACKING},
        F.SHIPPED: {F.OUT, F.DELIVERED, F.RTO},
        F.OUT: {F.SHIPPED, F.DELIVERED, F.RTO},
    },
    "payment": {
        P.PENDING: {P.COD, P.FREE, P.ADVANCE, P.PAID, P.FAILED, P.REVIEW},
        P.FAILED: {P.ADVANCE, P.PAID, P.REVIEW},
        P.ADVANCE: {P.PAID, P.REVERSED},
        P.PAID: {P.REVERSED},
        P.REVIEW: {P.REVERSED},
    },
    "returns": {
        R.NONE: {R.INBOUND, R.REFUND_DUE, R.CLOSED},
        R.INBOUND: {R.REFUND_DUE, R.REPLACED, R.CLOSED},
        R.REFUND_DUE: {R.REFUNDED},
        R.CLOSED: {R.REFUND_DUE},  # A payment arrived after the order was closed.
    },
    "settlement": {
        S.NONE: {S.PENDING},
        S.PENDING: {S.SETTLED, S.MISMATCH},
        S.MISMATCH: {S.SETTLED},
    },
}


def lock(order_id: str) -> Order:
    order = Order.objects.select_for_update().filter(pk=order_id).first()
    if order is None:
        raise OmsError("Unknown order.")
    return order


def move(order: Order, axis: str, target: str, actor: Actor, note: str = "") -> None:
    """Change one state of a locked order and write its history."""
    before = getattr(order, axis)
    check(
        target in TRANSITIONS[axis].get(before, set()),
        f"Order cannot move from {before} to {target}. Refresh before continuing.",
    )
    setattr(order, axis, target)
    order.save()
    OrderEvent.objects.create(
        order=order, axis=axis, before=before, after=target, note=note[:300],
        actor_id=actor.id, actor_name=actor.name,
    )  # fmt: skip


def created(order: Order, actor: Actor, note: str = "") -> None:
    OrderEvent.objects.create(
        order=order, axis="fulfilment", after=order.fulfilment, note=note,
        actor_id=actor.id, actor_name=actor.name,
    )  # fmt: skip
