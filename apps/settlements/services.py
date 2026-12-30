import csv
import io
import re
from datetime import timedelta

from django.utils import timezone

from apps.orders import workflow
from apps.orders.models import Order
from apps.payments.models import PaymentEntry
from apps.payments.services import entry
from core.actors import Actor
from core.errors import OmsError, check
from core.money import rupees
from core.tenancy import brand_atomic

from .models import Remittance

S = Order.Settlement
RESERVED = ("AUTO-", "MANUAL-")  # AUTO- marks transfers of the earlier system.


def _open_orders():
    return Order.objects.filter(
        fulfilment=Order.Fulfilment.DELIVERED, settlement__in=[S.PENDING, S.MISMATCH]
    )


def _apply(actor: Actor, payments: list[tuple[str, str, int]]) -> str:
    """Match (transfer ID, AWB, paise) rows. A repeated transfer ID is counted once."""
    matched = total = review = duplicate = 0
    with brand_atomic():
        for ref, awb, amount in sorted(payments, key=lambda p: p[1]):
            order = Order.objects.select_for_update().filter(shipment__awb=awb).first()
            old = Remittance.objects.filter(pk=ref).first()
            if old:
                check(
                    old.awb == awb and old.amount == amount,
                    f"Conflicting reference {ref}. Use a unique transfer ID.",
                )
                duplicate += 1
                continue
            if order is None:
                outcome = "Unknown or ambiguous AWB"
            elif order.settlement == S.SETTLED:
                outcome = "Already settled"
            elif order.settlement == S.NONE:
                outcome = "No COD due"
            elif order.balance != amount:
                outcome = "Amount mismatch"
                if order.settlement == S.PENDING:
                    workflow.move(order, "settlement", S.MISMATCH, actor, ref)
            else:
                outcome = "Matched"
                order.settled_at = timezone.now()
                workflow.move(order, "settlement", S.SETTLED, actor, ref)
                entry(order, PaymentEntry.Kind.COD, amount, "courier", "cod_" + ref, awb)
                matched += 1
                total += amount
            review += outcome != "Matched"
            Remittance.objects.create(
                ref=ref, awb=awb, amount=amount, outcome=outcome, created_at=timezone.now()
            )
    return (
        f"{matched} matched · ₹{total // 100} · {review} to review · "
        f"{duplicate} duplicates skipped."
    )


def settle_one(actor: Actor, *, order_id: str) -> str:
    """Record that the courier paid the full COD amount of one order."""
    check(actor.owner, "Owner access required.")
    order = _open_orders().filter(pk=order_id).select_related("shipment").first()
    if order is None:
        raise OmsError("No COD settlement pending.")
    return _apply(actor, [("MANUAL-" + order.reference, order.shipment.awb, order.balance)])


def import_statement(actor: Actor, *, text: str) -> str:
    """Import CSV rows: transfer_id,awb,amount. Amounts are whole rupees."""
    check(actor.owner, "Owner access required.")
    rows = [[c.strip() for c in r] for r in csv.reader(io.StringIO(text)) if any(r)]
    if rows and rows[0][0].lower() == "transfer_id":
        rows = rows[1:]
    check(1 <= len(rows) <= 100, "Enter 1 to 100 rows.")
    payments = []
    for n, r in enumerate(rows, 1):
        valid = (
            len(r) == 3
            and re.fullmatch(r"[A-Z0-9_-]{1,64}", r[0].upper())
            and re.fullmatch(r"[A-Z0-9-]{5,50}", r[1].upper())
            and re.fullmatch(r"[1-9][0-9]{0,8}", r[2])
        )
        check(valid, f"Row {n}: use transfer_id,awb,amount with whole rupees.")
        ref = r[0].upper()
        check(not ref.startswith(RESERVED), f"Row {n}: this transfer ID is reserved.")
        payments.append((ref, r[1].upper(), rupees(int(r[2]))))
    return _apply(actor, payments)


def missing(days: int = 7):
    """Delivered COD orders with no transfer after the expected period."""
    return _open_orders().filter(delivered_at__lt=timezone.now() - timedelta(days=days))
