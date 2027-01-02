import logging
from collections import Counter
from dataclasses import dataclass
from datetime import date

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.audit.services import work
from apps.integrations.couriers import (
    SERVICE_NAMES,
    Consignment,
    CourierProvider,
    Parcel,
    Rate,
    Scan,
    courier_provider,
    partner,
    refuse_if_booked,
)
from apps.notifications.services import message_for
from apps.orders import services as orders
from apps.orders import workflow
from apps.orders.models import Order
from apps.returns.models import ReturnCase
from core.actors import SYSTEM, Actor
from core.errors import OmsError, check
from core.money import display
from core.tenancy import brand_atomic, brand_db, require_brand

from .models import CourierPolicy, DeliveryAttempt, PackSession, Shipment, TrackingEvent

F, R, S = Order.Fulfilment, Order.Returns, Order.Settlement
STAFF = "Owner or appropriate staff access required."
BATCH = 10  # Bookings in one request. NimbusPost allows 60 calls a minute.
log = logging.getLogger(__name__)


def policy() -> CourierPolicy:
    return CourierPolicy.objects.filter(pk=1).first() or CourierPolicy(enabled=SERVICE_NAMES)


def save_policy(
    actor: Actor, *, revision: int, cod: str, prepaid: str, enabled: list[str],
    override: bool, fee_limit: int,
) -> str:  # fmt: skip
    check(actor.owner, "Owner access required.")
    with brand_atomic():
        CourierPolicy.objects.get_or_create(pk=1, defaults={"enabled": SERVICE_NAMES})
        p = CourierPolicy.objects.select_for_update().get(pk=1)
        check(p.revision == revision, "Preferences changed. Reload before saving.")
        p.revision += 1
        p.cod, p.prepaid, p.enabled = cod, prepaid, enabled
        p.override, p.fee_limit = override, fee_limit
        p.save()
    return "Courier preferences saved."


def set_scan_policy(actor: Actor, *, required: bool) -> str:
    check(actor.owner, "Owner access required.")
    CourierPolicy.objects.update_or_create(
        pk=1,
        defaults={"require_scan": required},
        create_defaults={"require_scan": required, "enabled": SERVICE_NAMES},
    )
    return "Scan policy saved"


@dataclass(frozen=True)
class Comparison:
    choices: list[Rate]
    rule: str
    reason: str


def courier_rates() -> dict[str, tuple[float, float]]:
    """Delivery success and RTO share for each courier company in this brand."""
    done = Shipment.objects.filter(order__fulfilment__in=[F.DELIVERED, F.RTO])
    sent: Counter[str] = Counter()
    back: Counter[str] = Counter()
    for courier, state in done.values_list("courier", "order__fulfilment"):
        sent[partner(courier)] += 1
        back[partner(courier)] += state == F.RTO
    return {p: (1 - back[p] / n, back[p] / n) for p, n in sent.items()}


def compare(
    p: CourierPolicy, parcel: Parcel, pin: str, cod: bool, value: int = 100_000
) -> Comparison:
    provider = courier_provider()
    if provider is None:
        return Comparison([], "", "NimbusPost is not connected")
    choices = [
        r
        for r in provider.rates(parcel, pin, cod, value)
        if partner(r.name) in p.enabled and (not p.fee_limit or r.fee <= p.fee_limit)
    ]
    rule = p.cod if cod else p.prepaid
    preferred = any(partner(r.name) == rule for r in choices)
    history = courier_rates() if rule in {"Delivery success", "Lowest RTO"} else {}

    def days(r: Rate) -> int:
        return 30 if r.days is None else r.days  # An unknown time never wins.

    def score(r: Rate) -> float:
        if rule == "Fastest":
            return days(r)
        if rule == "Cheapest":
            return r.fee
        if rule == "Delivery success":
            return -history.get(partner(r.name), (0.0, 0.0))[0]
        if rule == "Lowest RTO":
            return history.get(partner(r.name), (0.0, 1.0))[1]
        if preferred:
            return int(partner(r.name) != rule)
        return r.fee + 1200 * days(r)

    choices.sort(key=lambda r: (score(r), r.fee, days(r)))
    reason = {
        "Cheapest": "Lowest eligible price",
        "Fastest": "Earliest delivery",
        "Balanced": "Best balance of price and speed",
        "Delivery success": "Best delivery record. Price decides ties",
        "Lowest RTO": "Lowest return-to-origin rate. Price decides ties",
    }.get(rule, "Preferred partner" if preferred else f"{rule} unavailable · balanced fallback")
    return Comparison(choices, rule, reason)


def default_parcel(order: Order) -> Parcel:
    units = sum(x.quantity for x in order.lines.all())
    return Parcel(500 * units, 30, 25, 5 * units)


def scan(actor: Actor, *, order_id: str, code: str) -> str:
    check(actor.dispatch, "Packing permission required.")
    with brand_atomic():
        order = workflow.lock(order_id)
        check(order.fulfilment == F.PACKING, "Choose an order awaiting packing.")
        session, _ = PackSession.objects.get_or_create(
            order=order, defaults={"started_at": timezone.now()}
        )
        slug = code.strip().lower()
        wanted = {x.product.slug: x.quantity for x in order.lines.select_related("product")}
        if session.counts.get(slug, 0) >= wanted.get(slug, 0):
            work(actor, "Mismatch", order.reference)
            return f"Rejected · {order.reference} · Wrong product or excess quantity"
        session.counts[slug] = session.counts.get(slug, 0) + 1
        if session.counts == wanted:
            session.done_at = timezone.now()
            seconds = round((session.done_at - session.started_at).total_seconds())
            work(actor, "Packed", order.reference, seconds if sum(wanted.values()) > 1 else None)
        session.save()
    state = "Pack complete" if session.done_at else "Scanned"
    return f"{state} · {order.reference} · {slug}"


def _ready_to_book(order_id: str) -> tuple[Order, CourierPolicy]:
    order = workflow.lock(order_id)
    check(
        order.fulfilment == F.PACKING,
        "Move the order to shipping first, or check the existing booking.",
    )
    p = policy()
    session = PackSession.objects.filter(order=order).first()
    scanned = bool(session and session.done_at)
    check(
        scanned or (session is None and not p.require_scan),
        "Scan all units in Packing station before booking.",
    )
    return order, p


def _booked(actor: Actor, order: Order, parcel: Parcel, **values) -> str:
    shipment = Shipment.objects.create(
        order=order, grams=parcel.grams, length=parcel.length, width=parcel.width,
        height=parcel.height, chargeable=parcel.chargeable, booked_at=timezone.now(), **values,
    )  # fmt: skip
    TrackingEvent.objects.create(shipment=shipment, status="Booked")
    note = f"{shipment.courier} · {shipment.awb}"
    workflow.move(order, "fulfilment", F.BOOKED, actor, note)
    work(actor, "Booked", order.reference)
    message_for(order, "Booked")
    return f"Booked {shipment.courier} · {display(shipment.fee or 0)} · {order.reference}"


def _provider_of(order: Order) -> CourierProvider | None:
    """The service that carries this parcel. None means that staff booked it by hand."""
    if order.shipment.provider == "manual":
        return None
    provider = courier_provider()
    if provider is None:
        raise OmsError("NimbusPost is not connected. Add its keys first.")
    return provider


def _connected() -> CourierProvider:
    provider = courier_provider()
    if provider is None:
        raise OmsError("NimbusPost is not connected. Enter the booking by hand.")
    check(provider.live, "Real bookings are switched off. Set NIMBUS_LIVE=yes to allow them.")
    return provider


def _consignment(order: Order, parcel: Parcel) -> Consignment:
    a = order.address
    ready = all(a.get(k) for k in ("name", "phone", "street", "city", "state", "pin"))
    check(ready, f"{order.reference} needs a full delivery address.")
    items = [(x.title, x.product.slug, x.quantity, x.price)
             for x in order.lines.select_related("product")]  # fmt: skip
    return Consignment(order.reference, a, items, order.total, order.balance, parcel)


def _book(actor: Actor, order_id: str, courier: str, revision: int, parcel: Parcel | None) -> str:
    """Book one order. Without a courier name, the recommended one is booked."""
    provider = _connected()
    with brand_atomic():
        order, p = _ready_to_book(order_id)
        parcel = parcel or default_parcel(order)
        if known := provider.find(order.reference):  # An earlier reply was lost.
            return _booked(actor, order, parcel, provider=provider.name, awb=known.awb,
                           courier=known.courier, fee=known.fee, link=known.link,
                           provider_order=known.order, policy_revision=p.revision)  # fmt: skip
        check(
            revision == p.revision,
            "Courier preferences changed. Refresh and review the new quote.",
        )
        goods = _consignment(order, parcel)
        result = compare(p, parcel, order.address["pin"], order.is_cod, order.total)
        check(result.choices, f"No courier accepts {order.reference}. Check the parcel.")
        recommended = result.choices[0].name
        rate = next((r for r in result.choices if r.name == (courier or recommended)), None)
        if rate is None:
            raise OmsError("Courier is unavailable for this parcel.")
        check(p.override or recommended == rate.name, "The owner requires the recommended courier.")
        done = provider.book(goods, rate)
        return _booked(
            actor, order, parcel, provider=provider.name, provider_order=done.order,
            awb=done.awb, courier=done.courier, fee=done.fee, link=done.link,
            pickup_at=done.pickup, days=rate.days, rule=result.rule, recommended=recommended,
            manual=rate.name != recommended, policy_revision=revision,
        )  # fmt: skip


def book(
    actor: Actor, *, order_id: str, courier: str, revision: int,
    grams: int, length: int, width: int, height: int,
) -> str:  # fmt: skip
    """Book with the connected courier service. This spends money."""
    check(actor.dispatch, STAFF)
    return _book(actor, order_id, courier, revision, Parcel(grams, length, width, height))


def _book_many(actor: Actor, ids: list[str], revision: int) -> str:
    """Keep every paid booking, and stop at the first problem."""
    _connected()
    check(len(ids) <= BATCH, f"Book at most {BATCH} orders at once.")
    for n, order_id in enumerate(ids):
        try:
            _book(actor, order_id, "", revision, None)
        except OmsError as e:
            if n == 0:
                raise
            return f"Booked {n} of {len(ids)} orders, then stopped. {e}"
    return f"Booked · {len(ids)} orders."


def cancel_booking(actor: Actor, *, order_id: str) -> str:
    """Cancel before pickup. The order returns to packing and can be booked again."""
    check(actor.dispatch, STAFF)
    with brand_atomic():
        order = workflow.lock(order_id)
        check(order.fulfilment == F.BOOKED, "Only a booking before pickup can be cancelled.")
        shipment = order.shipment
        provider = _provider_of(order)
        if provider and provider.find(order.reference):
            provider.cancel(shipment.awb)
        note = f"Booking cancelled · {shipment.courier} · {shipment.awb}"
        shipment.delete()
        order = workflow.lock(order_id)
        workflow.move(order, "fulfilment", F.PACKING, actor, note)
        work(actor, "Booking cancelled", order.reference)
    return f"Booking cancelled · {order.reference}"


def provider_labels(orders: list[Order]) -> str | None:
    """The courier's own labels. None means that the OMS prints them."""
    booked = [o for o in orders if o.shipment.provider != "manual"]
    if not booked:
        return None
    check(len(booked) == len(orders), "Print NimbusPost labels and other labels separately.")
    provider = _provider_of(booked[0])
    return provider.labels([o.shipment.provider_order for o in booked]) if provider else None


def check_connection(actor: Actor) -> str:
    check(actor.owner, "Owner access required.")
    provider = courier_provider()
    if provider is None:
        raise OmsError("NimbusPost has no keys yet.")
    mode = "Real bookings are on." if provider.live else "Real bookings are off."
    return f"NimbusPost works · {provider.describe()} {mode}"


def book_manual(
    actor: Actor, *, order_id: str, courier: str, awb: str, fee: int, days: int,
    grams: int, length: int, width: int, height: int,
) -> str:  # fmt: skip
    """Record a booking that staff made on the courier's own site. The fee is in paise."""
    check(actor.dispatch, STAFF)
    awb = awb.strip().upper()
    refuse_if_booked(Order(pk=order_id).reference)
    check(not Shipment.objects.filter(awb=awb).exists(), "This AWB belongs to another order.")
    with brand_atomic():
        order, _ = _ready_to_book(order_id)
        return _booked(actor, order, Parcel(grams, length, width, height), awb=awb,
                       courier=courier, fee=fee, days=days, manual=True)  # fmt: skip


def schedule_pickup(actor: Actor, *, order_id: str, day: date) -> str:
    check(actor.dispatch, STAFF)
    check(day >= timezone.localdate(), "Choose today or a later date.")
    with brand_atomic():
        order = workflow.lock(order_id)
        check(order.fulfilment == F.BOOKED, "Book this shipment first.")
        if provider := _provider_of(order):
            provider.pickup(order.shipment.provider_order, day)
        Shipment.objects.filter(order=order).update(pickup_at=day)
        TrackingEvent.objects.create(shipment=order.shipment, status="Pickup scheduled",
                                     note=day.isoformat())  # fmt: skip
    return f"Pickup date saved · {order.reference}"


def dispatch(actor: Actor, *, order_id: str) -> str:
    check(actor.dispatch, STAFF)
    with brand_atomic():
        order = workflow.lock(order_id)
        check(order.fulfilment == F.BOOKED, "Book this shipment first.")
        shipment = order.shipment
        shipment.dispatched_at = timezone.now()
        shipment.save(update_fields=["dispatched_at"])
        TrackingEvent.objects.create(shipment=shipment, status="In transit")
        workflow.move(order, "fulfilment", F.SHIPPED, actor)
        work(actor, "Dispatched", order.reference)
        message_for(order, "Dispatched")
    return f"Handed over {order.reference}"


def _no_open_issue(order: Order) -> None:
    check(
        not order.attempts.filter(resolution="").exists(),
        "Resolve the open delivery issue first.",
    )


def out_for_delivery(actor: Actor, *, order_id: str) -> str:
    check(actor.dispatch, STAFF)
    with brand_atomic():
        order = workflow.lock(order_id)
        _no_open_issue(order)
        workflow.move(order, "fulfilment", F.OUT, actor)
        TrackingEvent.objects.create(shipment=order.shipment, status="Out for delivery")
    return f"Out for delivery · {order.reference}"


def deliver(actor: Actor, *, order_id: str) -> str:
    check(actor.dispatch, STAFF)
    with brand_atomic():
        order = workflow.lock(order_id)
        check(order.fulfilment in {F.SHIPPED, F.OUT}, "Order cannot advance.")
        _no_open_issue(order)
        order.delivered_at = timezone.now()
        workflow.move(order, "fulfilment", F.DELIVERED, actor)
        if order.is_cod:
            workflow.move(order, "settlement", S.PENDING, actor)
        TrackingEvent.objects.create(shipment=order.shipment, status="Delivered")
        work(actor, "Delivered", order.reference)
        message_for(order, "Delivered")
    return f"Delivered {order.reference}"


def report_ndr(actor: Actor, *, order_id: str, reason: str, note: str = "") -> str:
    check(actor.dispatch, STAFF)
    with brand_atomic():
        order = workflow.lock(order_id)
        check(order.fulfilment in {F.SHIPPED, F.OUT}, "Select an in-transit shipment.")
        check(
            not order.attempts.filter(resolution="").exists(), "A delivery issue is already open."
        )
        DeliveryAttempt.objects.create(
            order=order, reason=reason, note=note, created_at=timezone.now()
        )
        TrackingEvent.objects.create(shipment=order.shipment, status="Failed delivery", note=reason)
        work(actor, "Failed delivery", order.reference)
        message_for(order, "Failed delivery")
    return f"Failed delivery recorded · {order.reference}"


def retry(actor: Actor, *, order_id: str, note: str) -> str:
    check(actor.dispatch, STAFF)
    check(len(note.strip()) >= 2, "Add delivery instructions for the courier.")
    with brand_atomic():
        order = workflow.lock(order_id)
        done = order.attempts.filter(resolution="").update(resolution="Retry", instruction=note)
        check(done, "No open delivery issue.")
        if order.fulfilment == F.OUT:
            workflow.move(order, "fulfilment", F.SHIPPED, actor, "Reattempt requested")
        TrackingEvent.objects.create(shipment=order.shipment, status="Reattempt requested")
        if provider := _provider_of(order):
            provider.after_failure(order.shipment.awb, "reattempt", note)
        work(actor, "Retry", order.reference)
        message_for(order, "Retry")
    return f"Reattempt requested · {order.reference}"


def start_rto(actor: Actor, *, order_id: str, reason: str = "") -> str:
    """Send the parcel back. Only the online payment is refundable."""
    check(actor.dispatch or actor.returns, STAFF)
    with brand_atomic():
        order = workflow.lock(order_id)
        check(order.fulfilment in {F.SHIPPED, F.OUT}, "Select an in-transit shipment.")
        attempt = order.attempts.filter(resolution="").first()
        check(attempt or reason, "No open delivery issue.")
        if attempt:
            attempt.resolution = "RTO"
            attempt.save(update_fields=["resolution"])
        ReturnCase.objects.create(
            order=order, kind=ReturnCase.Kind.FAILED, amount=order.due,
            reason=reason or (attempt.reason if attempt else ""),
        )  # fmt: skip
        workflow.move(order, "fulfilment", F.RTO, actor)
        workflow.move(order, "returns", R.INBOUND, actor)
        TrackingEvent.objects.create(shipment=order.shipment, status="RTO initiated")
        work(actor, "RTO", order.reference)
        message_for(order, "RTO")
        if actor != SYSTEM and (provider := _provider_of(order)):
            provider.after_failure(order.shipment.awb, "rto", reason)
    return f"Return to origin started · {order.reference}"


def bulk(actor: Actor, *, ids: list[str], operation: str, revision: int = -1) -> str:
    """Process up to 25 orders. One failure rolls back the batch, except for paid bookings."""
    check(actor.dispatch, STAFF)
    check(0 < len(ids) <= 25 and len(set(ids)) == len(ids), "Select 1 to 25 different orders.")
    if operation == "book":
        return _book_many(actor, sorted(ids), revision)
    with brand_atomic():
        # Lock in ID order, so two batches cannot deadlock.
        for order_id in sorted(ids):
            if operation == "verify":
                orders.verify(actor, order_id=order_id)
            elif operation == "dispatch":
                dispatch(actor, order_id=order_id)
            else:
                raise OmsError("Unknown operation.")
    label = {"verify": "Verified", "dispatch": "Handed over"}[operation]
    return f"{label} · {len(ids)} orders."


# Tracking ---------------------------------------------------------------------------------

LEFT = {
    "pickup_completed", "in_transit", "reached_at_destination", "out_for_delivery", "ndr",
    "exception", "delivered",
}  # fmt: skip
STOPPED = {
    "cancelled": "Cancelled at NimbusPost", "lost": "Lost by the courier",
    "damaged": "Damaged by the courier", "rto_lost": "Lost by the courier",
    "rto_damaged": "Damaged by the courier",
}  # fmt: skip


UNDERWAY = Q(order__fulfilment__in=[F.BOOKED, F.SHIPPED, F.OUT]) | Q(
    order__fulfilment=F.RTO, order__returns=R.INBOUND
)


def _announce(notice: str) -> None:
    from core.tasks import announce

    brand = require_brand()
    transaction.on_commit(lambda: announce(brand, notice), using=brand_db())


def problems():
    """Parcels that the courier lost, damaged or cancelled, and that still need a decision."""
    waiting = Q(shipment__in=Shipment.objects.filter(UNDERWAY))
    return TrackingEvent.objects.filter(waiting, status__in=set(STOPPED.values())).select_related(
        "shipment__order"
    )


def close_lost(actor: Actor, *, order_id: str, note: str) -> str:
    """Close an order whose goods will not come back. Only the online payment is refundable."""
    check(actor.dispatch and actor.returns, "Owner or Operations access required.")
    with brand_atomic():
        order = workflow.lock(order_id)
        lost = {STOPPED["lost"], STOPPED["damaged"]}
        check(
            problems().filter(shipment__order=order, status__in=lost).exists(),
            "The courier did not report this parcel as lost or damaged.",
        )
        if order.fulfilment == F.BOOKED:
            Shipment.objects.filter(order=order).update(dispatched_at=timezone.now())
            workflow.move(order, "fulfilment", F.SHIPPED, actor, "Collected by the courier")
        if order.fulfilment != F.RTO:
            order.attempts.filter(resolution="").update(resolution="RTO")
            ReturnCase.objects.create(
                order=order, kind=ReturnCase.Kind.FAILED, amount=order.due, reason="Lost parcel"
            )
            workflow.move(order, "fulfilment", F.RTO, actor, "Lost parcel")
            workflow.move(order, "returns", R.INBOUND, actor)
        ReturnCase.objects.filter(order=order).update(
            restocked=False, inspection=note, received_at=timezone.now()
        )
        amount = ReturnCase.objects.get(order=order).amount
        workflow.move(order, "returns", R.REFUND_DUE if amount else R.CLOSED, actor, note)
        work(actor, "Lost parcel", order.reference)
    return f"Closed as lost · {order.reference}"


def _follow(order: Order, scan: Scan) -> None:
    """Bring one order to the state that the courier reports."""
    status, returning = scan.status, scan.status.startswith("rto_")
    if status in STOPPED:
        _, new = TrackingEvent.objects.get_or_create(
            shipment=order.shipment, status=STOPPED[status]
        )
        if new:
            _announce("problem")
        return
    if order.fulfilment == F.RTO or (status not in LEFT and not returning):
        return  # The returns team records what comes back.
    if order.fulfilment == F.BOOKED:
        dispatch(SYSTEM, order_id=order.id)
    last = order.attempts.last()
    if returning:
        reason = scan.reason[:80] or "Returned by the courier"
        start_rto(SYSTEM, order_id=order.id, reason=reason)
        return
    if status == "ndr":
        if last and (scan.failed_at is None or scan.failed_at <= last.created_at):
            return  # Already recorded.
    elif status not in {"out_for_delivery", "delivered"}:
        return
    order.attempts.filter(resolution="").update(
        resolution="Retry", instruction="The courier tried again"
    )
    if status == "ndr":
        report_ndr(SYSTEM, order_id=order.id, reason=scan.reason[:80] or "Delivery failed")
    elif status == "delivered":
        deliver(SYSTEM, order_id=order.id)
    elif workflow.lock(order.id).fulfilment == F.SHIPPED:
        out_for_delivery(SYSTEM, order_id=order.id)


def sync_tracking(actor: Actor) -> str:
    """Read the courier's status of every parcel on its way."""
    check(actor.dispatch, STAFF)
    provider = courier_provider()
    if provider is None:
        return "NimbusPost is not connected."
    open_ = Shipment.objects.filter(UNDERWAY, provider=provider.name)
    parcels = dict(open_.values_list("awb", "order_id"))
    if not parcels:
        return "No NimbusPost parcels are on their way."
    for scan in provider.track(list(parcels)):
        if scan.awb not in parcels:
            continue
        try:
            with brand_atomic():
                _follow(workflow.lock(parcels[scan.awb]), scan)
        except OmsError as e:
            log.warning("Tracking was not applied: %s", e)
    return f"Tracking updated · {len(parcels)} parcels."
