import threading
import uuid
from datetime import date, timedelta

import pytest
from django.db import connections
from django.utils import timezone

from apps.analytics import dashboard
from apps.analytics import services as reports
from apps.catalog.models import Coupon
from apps.finance import services as finance
from apps.inventory import services as inventory
from apps.inventory.models import BinBalance, Movement, StockItem
from apps.notifications.models import Message
from apps.orders import services as orders
from apps.orders.models import Order, OrderEvent
from apps.payments import services as payments
from apps.payments.models import PaymentEntry
from apps.purchasing import services as purchasing
from apps.purchasing.models import PurchaseOrder, Supplier, SupplierPayment
from apps.returns import services as returns
from apps.settlements import services as settlements
from apps.settlements.models import Remittance
from apps.shipments import services as shipments
from apps.shipments.models import CourierPolicy
from core.errors import OmsError
from core.money import allocate, display, rupees
from core.tenancy import use_brand

from .conftest import OWNER, STAFF, fresh, place, product, reserve, stock

pytestmark = pytest.mark.django_db(databases="__all__")


def book_manual(order, actor=OWNER, **entry):
    values = {"courier": "DTDC", "awb": "AW" + order.id[-10:], "fee": rupees(74), "days": 3,
              "grams": 500, "length": 30, "width": 25, "height": 5}  # fmt: skip
    return shipments.book_manual(actor, order_id=order.id, **{**values, **entry})


def to_booked(order):
    orders.verify(OWNER, order_id=order.id)
    book_manual(order)


def to_shipped(order):
    to_booked(order)
    shipments.dispatch(OWNER, order_id=order.id)


def to_delivered(order):
    to_shipped(order)
    shipments.deliver(OWNER, order_id=order.id)
    return fresh(order)


def test_cod_advance_and_full_payment(gogully):
    o = place()
    assert (o.total, o.due, o.balance) == (99000, 10000, 89000)
    assert (o.payment, o.fulfilment) == ("advance", "verify")
    o = place(partial=False)
    assert (o.due, o.balance, o.payment) == (99000, 0, "paid")
    assert payments.captured(o) == 99000


def test_total_up_to_100_needs_full_payment(gogully):
    product("pin", price=100)
    with pytest.raises(OmsError, match="full payment"):
        place("pin")
    assert place("pin", partial=False).due == 10000


def test_coupon_rounds_down_to_a_rupee(gogully):
    Coupon.objects.create(code="SAVE7", percent=7, minimum=rupees(990))
    q = orders.quote([{"slug": "bag", "quantity": 1}], "SAVE7", True)
    assert (q.discount, q.total) == (6900, 92100)  # 69.3 -> 69
    Coupon.objects.filter(code="SAVE7").update(minimum=rupees(991))
    with pytest.raises(OmsError, match="Minimum spend is ₹991"):
        orders.quote([{"slug": "bag", "quantity": 1}], "SAVE7", True)
    with pytest.raises(OmsError, match="Invalid"):
        orders.quote([{"slug": "bag", "quantity": 1}], "NOPE", True)


def test_replay_returns_one_order_and_rejects_changes(gogully):
    key = str(uuid.uuid4())
    a, b = place(request=key), place(request=key)
    assert a.pk == b.pk and stock() == 4
    with pytest.raises(OmsError, match="new checkout"):
        place(request=key, qty=2)


def test_changed_price_is_rejected_without_side_effects(gogully):
    with pytest.raises(OmsError, match="total changed"):
        place(expected=100)
    assert stock() == 5 and not Order.objects.exists()


def test_skipping_states_is_rejected(gogully):
    o = place()
    for step in (shipments.dispatch, shipments.deliver, shipments.out_for_delivery):
        with pytest.raises(OmsError):
            step(OWNER, order_id=o.id)
    assert fresh(o).fulfilment == "verify"


def test_full_lifecycle_history_and_messages(gogully):
    o = place()
    orders.verify(STAFF["Operations"], order_id=o.id)
    with pytest.raises(OmsError, match="already in Shipping"):
        orders.verify(OWNER, order_id=o.id)
    book_manual(o)
    raise_pickup = date.today() + timedelta(days=1)
    shipments.schedule_pickup(OWNER, order_id=o.id, day=raise_pickup)
    shipments.dispatch(OWNER, order_id=o.id)
    shipments.out_for_delivery(OWNER, order_id=o.id)
    shipments.deliver(OWNER, order_id=o.id)
    assert not fresh(o).completed
    settlements.settle_one(OWNER, order_id=o.id)
    assert fresh(o).completed
    steps = OrderEvent.objects.filter(order=o, axis="fulfilment").values_list("after", flat=True)
    assert list(steps) == ["unpaid", "verify", "packing", "booked", "shipped", "out", "delivered"]
    assert OrderEvent.objects.get(order=o, after="packing").actor_name == "Operations"
    assert Message.objects.count() == 4


@pytest.mark.parametrize(
    ("role", "call"),
    [
        ("Returns", lambda a, o: orders.verify(a, order_id=o.id)),
        ("Returns", lambda a, o: orders.cancel(a, order_id=o.id)),
        ("Fulfilment", lambda a, o: returns.open_case(a, order_id=o.id, kind="Return", reason="x")),
        ("Operations", lambda a, o: payments.refund(a, order_id=o.id, method="UPI")),
        ("Operations", lambda a, o: settlements.settle_one(a, order_id=o.id)),
    ],
)
def test_services_enforce_roles(gogully, role, call):
    with pytest.raises(OmsError, match="access required"):
        call(STAFF[role], place())


def test_cancel_releases_stock_and_refunds_the_advance(gogully):
    o = place(qty=2)
    orders.cancel(OWNER, order_id=o.id)
    o = fresh(o)
    assert stock() == 5
    assert (o.fulfilment, o.returns, o.case.amount) == ("cancelled", "refund_due", 10000)
    payments.refund(OWNER, order_id=o.id, method="UPI", reference="R1")
    assert payments.captured(o) == 0
    with pytest.raises(OmsError, match="No refund"):
        payments.refund(OWNER, order_id=o.id, method="UPI", reference="R1")


def test_payment_reversal(gogully):
    o = place()
    payments.reverse(OWNER, order_id=o.id, reason="Bank dispute")
    assert (fresh(o).payment, fresh(o).fulfilment, stock()) == ("reversed", "cancelled", 5)
    assert payments.captured(o) == 0


def test_ndr_blocks_delivery_then_rto_restocks(gogully):
    o = place()
    to_shipped(o)
    shipments.report_ndr(OWNER, order_id=o.id, reason="Customer unavailable")
    with pytest.raises(OmsError, match="open delivery issue"):
        shipments.deliver(OWNER, order_id=o.id)
    with pytest.raises(OmsError, match="already open"):
        shipments.report_ndr(OWNER, order_id=o.id, reason="Again")
    shipments.retry(OWNER, order_id=o.id, note="Call first")
    shipments.report_ndr(OWNER, order_id=o.id, reason="Customer refused")
    shipments.start_rto(OWNER, order_id=o.id)
    o = fresh(o)
    assert (o.fulfilment, o.returns, o.case.amount) == ("rto", "inbound", 10000)
    returns.receive(STAFF["Returns"], order_id=o.id, restock=True)
    assert stock() == 5 and fresh(o).returns == "refund_due"
    today = timezone.localdate()
    pnl = reports.profit_and_loss(today, today)
    assert (pnl["sales"], pnl["goods"]) == (0, 0) and pnl["fees"] == fresh(o).shipment.fee


def test_damaged_return_keeps_cost_and_uses_damaged_stock(gogully):
    o = to_delivered(place())
    returns.open_case(OWNER, order_id=o.id, kind="Return", reason="Torn")
    returns.receive(OWNER, order_id=o.id, restock=False, inspection="Torn strap")
    item = StockItem.objects.get()
    assert (item.available, item.damaged) == (4, 1)
    line = reports.order_results(fresh(o))[0]
    assert (line.sales, line.goods) == (0, 40000)
    payments.refund(OWNER, order_id=o.id, method="UPI", reference="R1")
    assert payments.captured(o) == 10000 - 99000


def test_exchange_creates_a_free_replacement(gogully):
    o = to_delivered(place())
    returns.open_case(OWNER, order_id=o.id, kind="Exchange", reason="Size")
    returns.receive(OWNER, order_id=o.id, restock=True)
    new = fresh(o).replacement
    assert (new.total, new.payment, new.fulfilment) == (0, "free", "verify")
    assert stock() == 4
    assert to_delivered(new).settlement == "none"


def test_scan_rules(gogully):
    o = place(qty=2)
    orders.verify(OWNER, order_id=o.id)
    assert shipments.scan(OWNER, order_id=o.id, code="wrong").startswith("Rejected")
    assert shipments.scan(OWNER, order_id=o.id, code=" BAG ").startswith("Scanned")
    with pytest.raises(OmsError, match="Scan all units"):
        book_manual(o)
    assert shipments.scan(OWNER, order_id=o.id, code="bag").startswith("Pack complete")
    assert shipments.scan(OWNER, order_id=o.id, code="bag").startswith("Rejected")
    book_manual(o)
    shipments.set_scan_policy(OWNER, required=True)
    p = place()
    orders.verify(OWNER, order_id=p.id)
    with pytest.raises(OmsError, match="Scan all units"):
        book_manual(p)


def test_bulk_failure_rolls_back_everything(gogully):
    a, b = place(), place()
    orders.verify(OWNER, order_id=b.id)
    with pytest.raises(OmsError):
        shipments.bulk(OWNER, ids=[a.id, b.id], operation="verify")
    assert fresh(a).fulfilment == "verify"


def book(o, courier, revision=0, **size):
    box = {"grams": 500, "length": 10, "width": 10, "height": 10, **size}
    return shipments.book(OWNER, order_id=o.id, courier=courier, revision=revision, **box)


def test_courier_rules_and_override(gogully, courier):
    P = shipments.Parcel
    names = ["Delhivery", "Xpressbees", "Blue Dart", "DTDC"]

    def best(rule, parcel=None, pin="673001", cod=True, **kw):
        p = CourierPolicy(cod=rule, prepaid=rule, enabled=kw.pop("enabled", names), **kw)
        c = shipments.compare(p, parcel or P(500, 10, 10, 10), pin, cod).choices
        return (c[0].name, c[0].fee // 100, c[0].days) if c else None

    assert best("Cheapest") == ("Xpressbees", 58, 4)
    assert best("Fastest") == ("Blue Dart", 95, 2)
    assert best("Balanced") == ("Delhivery", 65, 3)
    assert best("DTDC") == ("DTDC", 74, 3)
    assert best("Cheapest", pin="110001", cod=False) == ("Xpressbees", 65, 6)
    assert best("Cheapest", P(100, 30, 25, 5)) == ("Xpressbees", 78, 4)  # 750 g volumetric
    assert best("Cheapest", P(20000, 10, 10, 10))[0] == "DTDC"
    assert best("Fastest", fee_limit=rupees(60)) == ("Xpressbees", 58, 4)
    o = place()
    orders.verify(OWNER, order_id=o.id)
    with pytest.raises(OmsError, match="preferences changed"):
        book(o, "DTDC", revision=9)
    shipments.save_policy(
        OWNER,
        revision=0,
        cod="Cheapest",
        prepaid="Cheapest",
        enabled=names,
        override=False,
        fee_limit=0,
    )
    with pytest.raises(OmsError, match="Preferences changed"):
        shipments.save_policy(
            OWNER,
            revision=0,
            cod="Fastest",
            prepaid="Fastest",
            enabled=names,
            override=True,
            fee_limit=0,
        )
    with pytest.raises(OmsError, match="requires the recommended"):
        book(o, "DTDC", revision=1)
    book(o, "Xpressbees", revision=1)


def test_history_based_courier_rules(gogully, courier):
    good, bad = place(), place()
    for o, name in ((good, "DTDC"), (bad, "Delhivery")):
        orders.verify(OWNER, order_id=o.id)
        book(o, name)
        shipments.dispatch(OWNER, order_id=o.id)
    shipments.deliver(OWNER, order_id=good.id)
    shipments.start_rto(OWNER, order_id=bad.id, reason="Refused")
    for rule in ("Delivery success", "Lowest RTO"):
        p = CourierPolicy(cod=rule, prepaid=rule, enabled=["Delhivery", "DTDC", "Xpressbees"])
        c = shipments.compare(p, shipments.Parcel(500, 10, 10, 10), "673001", True)
        assert c.choices[0].name == "DTDC"


def test_reconciliation(gogully):
    o, p = to_delivered(place()), to_delivered(place())
    awb = o.shipment.awb
    settlements.import_statement(
        OWNER, text=f"transfer_id,awb,amount\nT1,{awb},800\nT2,X-UNKNOWN,5"
    )
    assert fresh(o).settlement == "mismatch"
    settlements.settle_one(OWNER, order_id=p.id)
    assert (fresh(o).settlement, fresh(p).settlement) == ("mismatch", "settled")
    settlements.import_statement(OWNER, text=f"T3,{awb},890")
    assert "1 duplicates" in settlements.import_statement(OWNER, text=f"T3,{awb},890")
    with pytest.raises(OmsError, match="Conflicting"):
        settlements.import_statement(OWNER, text=f"T3,{awb},891")
    settlements.import_statement(OWNER, text=f"T4,{awb},890")
    assert Remittance.objects.get(pk="T4").outcome == "Already settled"
    assert PaymentEntry.objects.filter(kind="cod").count() == 2
    for bad in ("", "AUTO-1,AWB12345,5", "T9,AWB12345,1.5", "T9,AWB12345"):
        with pytest.raises(OmsError):
            settlements.import_statement(OWNER, text=bad)


def test_profit_and_cash_are_separate(gogully):
    o = to_delivered(place())
    finance.set_order_cost(OWNER, order_id=o.id, amount=rupees(20))
    today = timezone.localdate()
    finance.add_expense(OWNER, spent=today, category="Rent", memo="Shop", amount=rupees(100))
    p = reports.profit_and_loss(today, today)
    fee = o.shipment.fee
    assert p["net"] == 99000 - 40000 - fee - 2000 - 10000
    cash = reports.cash()
    assert (cash["collected"], cash["cod_pending"]) == (10000, 89000)
    settlements.settle_one(OWNER, order_id=o.id)
    assert reports.cash()["collected"] == 99000
    assert reports.profit_and_loss(today, today)["net"] == p["net"]
    data = dashboard.overview(today, today)
    assert data["value"] == 99000 and data["success_rate"] == 100.0


def test_allocation_is_exact():
    assert allocate(100, [1, 1, 1]) == [33, 34, 33]
    assert sum(allocate(99999, [7, 13, 29])) == 99999
    assert allocate(-100, [1, 1]) == [-50, -50]
    assert display(12345678900) == "₹12,34,56,789" and display(-150) == "-₹1.50"


def test_tax_split(gogully):
    entry = {"rate": "18", "state": "Kerala", "hsn": "4202", "legal_name": "GoGully", "address": ""}
    assert reports.tax_split(place())["tax"] == 0  # Without a GSTIN there is no GST.
    finance.save_tax(OWNER, **entry, registration="32abcde1234f1z5")
    t = reports.tax_split(place())
    assert t["registration"] == "32ABCDE1234F1Z5"
    assert t["tax"] == 15102 and t["base"] == 83898 and t["cgst"] + t["sgst"] == 15102
    finance.save_tax(OWNER, **{**entry, "state": "Goa"}, registration="32ABCDE1234F1Z5")
    assert reports.tax_split(place())["igst"] == 15102


def test_bins_ledger_and_corrections(gogully):
    inventory.add_location(OWNER, zone="a", rack="1", bin="1")
    move = {"slug": "bag", "source": "Receiving", "target": "A / 1 / 1"}
    inventory.transfer(OWNER, count=4, **move)
    with pytest.raises(OmsError, match="Insufficient"):
        inventory.transfer(OWNER, count=2, **move)
    place(qty=3)  # one from Receiving, two from the bin
    assert BinBalance.objects.get().quantity == 2
    with pytest.raises(OmsError):
        inventory.correct(OWNER, slug="bag", delta=-3, previous=2, memo="Count")
    with pytest.raises(OmsError, match="Stock changed"):
        inventory.correct(OWNER, slug="bag", delta=1, previous=9, memo="Count")
    inventory.write_off(OWNER, slug="bag", count=1, memo="Wet")
    assert stock() == 1 and Movement.objects.values_list("balance", flat=True)[0] == 1


def test_purchase_receipts_payments_and_reversal(gogully):
    purchasing.save_supplier(OWNER, name="Mill", contact="", email="", phone="900000", notes="")
    purchasing.create(
        OWNER,
        supplier_id=Supplier.objects.get().pk,
        due=date.today(),
        lines=[{"slug": "bag", "quantity": 10, "cost": rupees(300)}],
    )
    po, today = PurchaseOrder.objects.get(), timezone.localdate()
    purchasing.receive(OWNER, purchase_id=po.id, version=1, slug="bag", count=4)
    with pytest.raises(OmsError, match="Reload"):
        purchasing.receive(OWNER, purchase_id=po.id, version=1, slug="bag", count=4)
    with pytest.raises(OmsError, match="remaining"):
        purchasing.receive(OWNER, purchase_id=po.id, version=2, slug="bag", count=7)
    assert stock() == 9 and StockItem.objects.get().unit_cost == 30000
    with pytest.raises(OmsError, match="exceeds"):
        purchasing.pay(
            OWNER, purchase_id=po.id, version=2, amount=rupees(3001), memo="Bank", day=today
        )
    purchasing.pay(OWNER, purchase_id=po.id, version=2, amount=rupees(1000), memo="Bank", day=today)
    paid = SupplierPayment.objects.get()
    purchasing.reverse_payment(OWNER, payment_id=paid.pk, memo="Typo")
    with pytest.raises(OmsError, match="already reversed"):
        purchasing.reverse_payment(OWNER, payment_id=paid.pk, memo="Typo")
    assert PurchaseOrder.objects.get().paid == 0
    with pytest.raises(OmsError):
        purchasing.cancel(OWNER, purchase_id=po.id, version=3)


def test_forecast_and_risk(gogully):
    for _ in range(3):
        o = place()
    assert reports.risk(o, rupees(500)) == [
        "Duplicate basket within 24h",
        "Three or more orders in one hour",
        "High COD balance",
    ]
    finance.save_rules(OWNER, days=30, lead=30, buffer=30, high=rupees(500))
    row = reports.forecast()[0]
    assert (row["sold"], row["need"], row["cover"]) == (3, 4, 20)


def test_expired_reservation_returns_stock_once(gogully):
    o = reserve()
    assert (o.fulfilment, stock()) == ("unpaid", 4)
    Order.objects.update(created_at=timezone.now() - timedelta(minutes=31))
    assert orders.expire_reservations() == 1 and orders.expire_reservations() == 0
    assert stock() == 5 and fresh(o).fulfilment == "expired"


def race(n, work):
    gate, results = threading.Barrier(n), []

    def run(i):
        try:
            with use_brand("gogully"):
                gate.wait()
                results.append(work(i))
        except OmsError as e:
            results.append(e)
        finally:
            connections.close_all()

    threads = [threading.Thread(target=run, args=(i,)) for i in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    assert len(results) == n
    return results


@pytest.mark.django_db(transaction=True, databases="__all__")
class TestConcurrency:
    def test_no_overselling(self):
        with use_brand("gogully"):
            product("bag", stock=3)
        got = race(8, lambda i: reserve(expected=99000))
        with use_brand("gogully"):
            assert sum(isinstance(r, Order) for r in got) == 3
            assert stock() == 0 and Order.objects.count() == 3

    def test_same_checkout_creates_one_order(self):
        with use_brand("gogully"):
            product("bag", stock=5)
        key = str(uuid.uuid4())
        got = race(6, lambda i: reserve(request=key, expected=99000).pk)
        with use_brand("gogully"):
            assert len(set(got)) == 1 and stock() == 4

    def test_reversed_baskets_do_not_deadlock(self):
        with use_brand("gogully"):
            product("bag", stock=20)
            product("cap", stock=20)
        items = [{"slug": s, "quantity": 1} for s in ("bag", "cap")]
        got = race(8, lambda i: reserve(items=items[:: 1 if i % 2 else -1], expected=198000))
        assert all(isinstance(r, Order) for r in got)
