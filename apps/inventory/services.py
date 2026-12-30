from django.utils import timezone

from apps.catalog.models import Product
from core.actors import Actor
from core.errors import check
from core.tenancy import brand_atomic

from .models import BinBalance, CostHistory, Location, Movement, StockItem

DOCK = "Receiving"
MAX_STOCK = 99_999


def lock_stock(product_ids) -> dict[int, StockItem]:
    """Lock rows in one fixed order, so concurrent orders cannot deadlock."""
    rows = StockItem.objects.select_for_update().filter(product_id__in=set(product_ids))
    return {s.product_id: s for s in rows.order_by("product_id")}


def move(stock: StockItem, delta: int, reason: str, reference: str, actor: Actor) -> None:
    """Apply one change to a locked row and write the ledger entry."""
    check(0 <= stock.available + delta <= MAX_STOCK, "Stock changed. Check available inventory.")
    stock.available += delta
    stock.save(update_fields=["available"])
    if delta < 0:
        _reduce_bins(stock)
    Movement.objects.create(
        product_id=stock.product_id,
        delta=delta,
        balance=stock.available,
        reason=reason,
        reference=reference[:300],
        actor=actor.name,
        created_at=timezone.now(),
    )


def adjust(product_id: int, delta: int, reason: str, reference: str, actor: Actor) -> StockItem:
    with brand_atomic():
        stock = lock_stock([product_id]).get(product_id)
        check(stock, "Unknown product.")
        assert stock
        move(stock, delta, reason, reference, actor)
        return stock


def _reduce_bins(stock: StockItem) -> None:
    """Receiving is used first, then named bins in alphabetical order."""
    bins = list(stock.bins.select_related("location").order_by("location__name"))
    need = sum(b.quantity for b in bins) - stock.available
    for b in bins:
        if need <= 0:
            return
        used = min(need, b.quantity)
        b.quantity -= used
        b.save(update_fields=["quantity"])
        need -= used


def balances(stock: StockItem) -> dict[str, int]:
    named = {b.location.name: b.quantity for b in stock.bins.all()}
    return {DOCK: stock.available - sum(named.values()), **named}


def correct(actor: Actor, *, slug: str, delta: int, previous: int, memo: str) -> str:
    with brand_atomic():
        stock = StockItem.objects.select_for_update().filter(product__slug=slug).first()
        check(
            stock and delta and stock.available == previous,
            "Stock changed or invalid adjustment.",
        )
        assert stock
        move(stock, delta, "Correction", memo, actor)
    return f"{slug} adjusted by {delta}"


def write_off(actor: Actor, *, slug: str, count: int, memo: str) -> str:
    """Move sellable units to damaged stock."""
    with brand_atomic():
        stock = StockItem.objects.select_for_update().filter(product__slug=slug).first()
        check(stock and 0 < count <= stock.available, "Check available units.")
        assert stock
        stock.damaged += count
        stock.save(update_fields=["damaged"])
        move(stock, -count, "Damaged", memo, actor)
    return f"{count} × {slug} moved to damaged stock"


def add_location(actor: Actor, *, zone: str, rack: str, bin: str) -> str:
    name = " / ".join([zone, rack, bin]).upper()
    check(name != DOCK.upper(), "Location already exists.")
    _, created = Location.objects.get_or_create(name=name)
    check(created, "Location already exists.")
    return f"Created {name}"


def transfer(actor: Actor, *, slug: str, source: str, target: str, count: int) -> str:
    check(source != target and count > 0, "Choose two different locations.")
    with brand_atomic():
        stock = StockItem.objects.select_for_update().filter(product__slug=slug).first()
        check(stock, "Unknown product.")
        assert stock
        places = {loc.name: loc for loc in Location.objects.filter(name__in=[source, target])}
        check(all(n == DOCK or n in places for n in (source, target)), "Unknown location.")
        check(balances(stock).get(source, 0) >= count, "Insufficient stock in this bin.")
        for name, change in ((source, -count), (target, count)):
            if name == DOCK:
                continue
            row, _ = BinBalance.objects.get_or_create(
                stock=stock, location=places[name], defaults={"quantity": 0}
            )
            row.quantity += change
            row.save(update_fields=["quantity"])
        note = f"{count} × {slug} · {source} → {target}"
        Movement.objects.create(
            product_id=stock.product_id, delta=0, balance=stock.available, reason="Transfer",
            reference=note, actor=actor.name, created_at=timezone.now(),
        )  # fmt: skip
    return note


def set_cost(product: Product, amount: int, source: str) -> None:
    StockItem.objects.filter(product=product).update(unit_cost=amount)
    CostHistory.objects.create(product=product, amount=amount, source=source)


def save_unit_cost(actor: Actor, *, slug: str, amount: int, backfill: bool) -> str:
    from apps.orders.models import OrderLine

    with brand_atomic():
        product = Product.objects.filter(slug=slug).first()
        check(product, "Unknown product.")
        assert product
        set_cost(product, amount, "Manual")
        count = 0
        if backfill:
            count = OrderLine.objects.filter(product=product, unit_cost=None).update(
                unit_cost=amount
            )
    return f"Unit cost saved. {count} previous order lines updated."
