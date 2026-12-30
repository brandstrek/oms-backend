import uuid
from datetime import date, datetime, time

from django.utils import timezone

from apps.catalog.models import Product
from apps.inventory import services as stock_service
from core.actors import Actor
from core.errors import OmsError, check
from core.ids import document_id
from core.money import rupees
from core.tenancy import brand_atomic

from .models import PurchaseLine, PurchaseOrder, Supplier, SupplierPayment

Phase = PurchaseOrder.Phase


def save_supplier(actor: Actor, *, supplier_id: str = "", **fields) -> str:
    if supplier_id:
        check(Supplier.objects.filter(pk=supplier_id).update(**fields), "Missing supplier.")
    else:
        Supplier.objects.create(id=document_id("SUP"), created_at=timezone.now(), **fields)
    return f"Supplier saved · {fields['name']}"


def set_supplier_active(actor: Actor, *, supplier_id: str, active: bool) -> str:
    check(Supplier.objects.filter(pk=supplier_id).update(active=active), "Unknown supplier.")
    return f"{'Restored' if active else 'Archived'} {supplier_id}"


def create(actor: Actor, *, supplier_id: str, due: date, lines: list[dict]) -> str:
    """Create an internal purchase order. Costs are in paise."""
    check(
        Supplier.objects.filter(pk=supplier_id, active=True).exists(), "Choose an active supplier."
    )
    slugs = [x["slug"] for x in lines]
    check(0 < len(lines) <= 30, "Add 1 to 30 products.")
    check(len(set(slugs)) == len(slugs), "Combine duplicate products.")
    check(
        sum(x["quantity"] * x["cost"] for x in lines) <= rupees(99_999_999),
        "The order total is too large.",
    )
    products = {p.slug: p for p in Product.objects.filter(slug__in=slugs, archived=False)}
    check(len(products) == len(slugs), "Unknown or archived product.")
    with brand_atomic():
        po = PurchaseOrder.objects.create(
            id=document_id("PO"), supplier_id=supplier_id, due=due, created_at=timezone.now()
        )
        PurchaseLine.objects.bulk_create(
            PurchaseLine(purchase=po, product=products[x["slug"]], quantity=x["quantity"],
                         unit_cost=x["cost"])
            for x in lines
        )  # fmt: skip
    return f"Created {po.id}"


def _locked(purchase_id: str, version: int) -> PurchaseOrder:
    po = PurchaseOrder.objects.select_for_update().filter(pk=purchase_id).first()
    if po is None or po.phase == Phase.CANCELLED or po.version != version:
        raise OmsError("Purchase changed. Reload and review it.")
    po.version += 1
    return po


def receive(actor: Actor, *, purchase_id: str, version: int, slug: str, count: int) -> str:
    with brand_atomic():
        po = _locked(purchase_id, version)
        line = po.lines.select_related("product").filter(product__slug=slug).first()
        if line is None or not 0 < count <= line.remaining:
            raise OmsError("Check remaining units.")
        stock_service.adjust(line.product_id, count, "Purchase receipt", po.id, actor)
        stock_service.set_cost(line.product, line.unit_cost, po.id)
        line.received += count
        line.save(update_fields=["received"])
        complete = all(not x.remaining for x in po.lines.all())
        po.phase = Phase.RECEIVED if complete else Phase.PARTIAL
        po.save()
    return f"Received {count} × {slug} · {po.id}"


def pay(actor: Actor, *, purchase_id: str, version: int, amount: int, memo: str, day: date) -> str:
    check(day <= timezone.localdate(), "Use today or an earlier date.")
    paid_at = timezone.now()
    if day != timezone.localdate():
        paid_at = timezone.make_aware(datetime.combine(day, time(12)))
    with brand_atomic():
        po = _locked(purchase_id, version)
        check(0 < amount <= po.balance, "Payment exceeds the remaining balance.")
        SupplierPayment.objects.create(
            purchase=po, amount=amount, memo=memo, created_at=paid_at,
            legacy_id=str(uuid.uuid4()),
        )  # fmt: skip
        po.save()
    return f"Recorded ₹{amount // 100} · {po.id}"


def reverse_payment(actor: Actor, *, payment_id: int, memo: str) -> str:
    """Correct a payment with an opposite entry. The original stays in the ledger."""
    with brand_atomic():
        paid = SupplierPayment.objects.select_for_update().filter(pk=payment_id).first()
        if paid is None or paid.amount <= 0 or hasattr(paid, "supplierpayment"):
            raise OmsError("This payment is already reversed.")
        SupplierPayment.objects.create(
            purchase_id=paid.purchase_id, amount=-paid.amount, memo=memo, reverses=paid,
            created_at=timezone.now(), legacy_id=str(uuid.uuid4()),
        )  # fmt: skip
    return f"Reversed ₹{paid.amount // 100} · {paid.purchase_id}"


def cancel(actor: Actor, *, purchase_id: str, version: int) -> str:
    with brand_atomic():
        po = _locked(purchase_id, version)
        check(
            po.phase == Phase.ORDERED and not po.paid,
            "Only unpaid, unreceived orders can be cancelled.",
        )
        po.phase = Phase.CANCELLED
        po.save()
    return f"Cancelled {po.id}"
