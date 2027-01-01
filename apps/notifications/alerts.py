"""Open tasks for the signed-in role. Reading an alert does not resolve its task."""

import hashlib

from django.db.models import F
from django.utils import timezone

from apps.analytics.services import low_stock
from apps.orders.models import Order
from apps.purchasing.models import PurchaseOrder
from apps.shipments.models import DeliveryAttempt
from apps.shipments.services import problems
from core.actors import Actor
from core.money import display

from .models import NoticeRead

LIMIT = 200


def alerts(actor: Actor) -> list[dict]:
    found: list[dict] = []

    def add(title: str, detail: str, page: str, version: object = "") -> None:
        key = hashlib.sha256(f"{title}:{detail}:{version}".encode()).hexdigest()
        found.append({"id": key, "title": title, "detail": detail, "url": page})

    if actor.dispatch:
        for e in problems()[:LIMIT]:
            order = e.shipment.order
            detail = f"{order.reference} · {e.shipment.courier} {e.shipment.awb}"
            add(e.status, detail, f"/orders/?order={order.id}", e.pk)
        for a in DeliveryAttempt.objects.filter(resolution="").select_related("order")[:LIMIT]:
            add("Failed delivery", f"{a.order.reference} · {a.reason}", "/ndr/", a.pk)
    if actor.returns:
        for o in Order.objects.filter(returns="inbound")[:LIMIT]:
            add("Return expected", o.reference, "/returns/?view=inbound")
    if actor.owner:
        for p in low_stock()[:LIMIT]:
            title = "Low stock" if p.stock.available else "Sold out"
            add(title, f"{p} · {p.stock.available} left", "/products/?view=low")
        open_pos = PurchaseOrder.objects.exclude(phase="Cancelled").prefetch_related("lines")
        for po in open_pos[:LIMIT]:
            if po.phase != "Received" and po.due <= timezone.localdate():
                add("Receipt due", f"{po.id} · {po.due}", "/purchases/")
            if po.balance > 0:
                add("Supplier balance", f"{po.id} · {display(po.balance)}", "/purchases/")
        for o in Order.objects.filter(returns="refund_due").select_related("case")[:LIMIT]:
            detail = f"{o.reference} · {display(o.case.amount)}"
            add("Refund due", detail, "/returns/?view=refund_due")
        cod = Order.objects.filter(settlement__in=["pending", "mismatch"], total__gt=F("due"))
        for o in cod[:LIMIT]:
            add("COD outstanding", f"{o.reference} · {display(o.balance)}", "/finance/")
        for o in Order.objects.filter(payment="review")[:LIMIT]:
            add("Payment needs review", o.reference, f"/payments/?q={o.reference}")
    read = set(NoticeRead.objects.filter(person=actor.id).values_list("notice", flat=True))
    for n in found:
        n["read"] = n["id"] in read
    return sorted(found, key=lambda n: n["read"])


def mark_read(actor: Actor) -> str:
    NoticeRead.objects.bulk_create(
        [NoticeRead(person=actor.id, notice=n["id"]) for n in alerts(actor) if not n["read"]],
        ignore_conflicts=True,
    )
    return "All notifications read"
