"""The overview must agree with the records behind it."""

from datetime import date, timedelta

import pytest
from django.utils import timezone

from apps.analytics import dashboard
from apps.finance import services as finance
from apps.finance.models import Capital
from apps.inventory import services as inventory
from apps.inventory.models import StockItem
from apps.orders import services as orders
from apps.orders.models import Order
from apps.payments import services as payments
from apps.purchasing import services as purchasing
from apps.purchasing.models import PurchaseOrder, Supplier
from apps.returns import services as returns
from core.errors import OmsError
from core.money import rupees
from core.tenancy import use_brand

from .conftest import ADDRESS, OWNER, product, stock
from .test_orders import to_delivered, to_shipped

pytestmark = pytest.mark.django_db(databases="__all__")
TODAY = timezone.localdate


def enter(purpose="sale", slug="bag", qty=1, paid=0, discount=0, handover=False, **extra):
    values = {"method": "UPI", "reference": f"U{Order.objects.count()}", "day": TODAY(),
              "address": dict(ADDRESS), **extra}  # fmt: skip
    return orders.create(OWNER, purpose=purpose, items=[{"slug": slug, "quantity": qty}],
                         paid=rupees(paid), discount=rupees(discount), handover=handover,
                         **values)  # fmt: skip


def latest():
    return Order.objects.order_by("-created_at").first()


@pytest.fixture
def business(db):
    """A small month: capital, a batch, one hand sale, one courier sale, a shoot and a gift."""
    with use_brand("gogully"):
        p = product("bag", stock=0, cost=None)
        finance.add_capital(OWNER, day=TODAY(), direction="in", amount=rupees(50000), memo="Start")
        purchasing.save_supplier(OWNER, name="Mill", contact="", email="", phone="9", notes="")
        purchasing.create(OWNER, supplier_id=Supplier.objects.get().pk, due=TODAY(),
                          lines=[{"slug": "bag", "quantity": 10, "cost": rupees(400)}])  # fmt: skip
        po = PurchaseOrder.objects.get()
        purchasing.receive(OWNER, purchase_id=po.id, version=1, slug="bag", count=10)
        purchasing.pay(OWNER, purchase_id=po.id, version=2, amount=rupees(1500), memo="Bank",
                       day=TODAY())  # fmt: skip
        finance.add_expense(OWNER, spent=TODAY(), category="Rent", memo="Room", amount=rupees(1000))
        finance.add_expense(OWNER, spent=TODAY(), category="Deposits", memo="Room",
                            amount=rupees(2000))  # fmt: skip
        enter(paid=940, discount=50, handover=True)
        enter(paid=100)
        to_delivered(latest())
        enter("shoot", handover=True)
        enter("promotion")
        yield p


def test_big_numbers(business):
    d = dashboard.overview(TODAY(), TODAY())
    assert d["money"]["closing"] == rupees(50000 + 940 + 100 - 3000 - 1500)
    assert d["payable"] == rupees(4000 - 1500)
    assert d["sales"] == rupees(940 + 990)
    assert d["sales_profit"] == rupees(940 + 990 - 800 - 74)
    # A deposit is money out, but not a cost. Free goods are a cost once they are handed over.
    assert d["pnl"]["net"] == d["sales_profit"] - rupees(400) - rupees(1000)
    assert d["money"]["cod_pending"] == rupees(890)
    assert (d["count"], d["units"], d["average"]) == (2, 2, rupees(965))
    assert d["free"] == {"count": 2, "cost": rupees(400)}


def test_charts(business):
    d = dashboard.overview(TODAY(), TODAY())
    assert d["stock_flow"] == [{"name": "Black Messenger", "in": 10, "out": 4, "left": 6}]
    assert {o["name"]: o["count"] for o in d["outcomes"] if o["count"]} == {
        "Sale · Delivered": 2, "Shooting": 1, "Promotion · In progress": 1
    }  # fmt: skip
    b = d["batches"][0]
    assert (b["received"], b["paid"], b["due"]) == tuple(map(rupees, (4000, 1500, 2500)))
    assert d["spending"] == [
        {"name": "Deposits", "amount": rupees(2000)},
        {"name": dashboard.STOCK_PAYMENTS, "amount": rupees(1500)},
        {"name": "Rent", "amount": rupees(1000)},
    ]
    assert d["categories"] == ["Deposits", dashboard.STOCK_PAYMENTS, "Rent"]
    assert {s["name"]: s["count"] for s in d["pipeline"] if s["count"]} == {
        "To verify": 1, "Delivered": 3
    }  # fmt: skip
    assert d["months"] == [{"month": TODAY().replace(day=1), "spent": rupees(4500),
                            "sales": rupees(1930)}]  # fmt: skip
    assert d["years"][0]["year"] == str(TODAY().year)
    assert sum(p["prepaid"] + p["cod"] for p in d["series"]) == d["value"]


def test_returns_cancellations_and_corrections_change_the_figures(business):
    enter(paid=100)
    to_delivered(latest())
    o = latest()
    returns.open_case(OWNER, order_id=o.id, kind="Return", reason="Torn")
    returns.receive(OWNER, order_id=o.id, restock=True)
    enter(paid=100)
    orders.cancel(OWNER, order_id=latest().id)
    inventory.correct(OWNER, slug="bag", delta=2, previous=stock(), memo="Count")
    d = dashboard.overview(TODAY(), TODAY())
    assert {x["name"]: x["count"] for x in d["outcomes"]}["Returned"] == 1 and d["closed"] == 1
    assert d["sales"] == rupees(1930)
    row = d["stock_flow"][0]
    assert row["in"] - row["out"] == row["left"] == StockItem.objects.get().available
    assert row["in"] == 12


def test_empty_business_has_an_overview(sign_in):
    d = sign_in("Owner").get("/api/dashboard/pages/overview").json()["data"]
    assert d["money"]["closing"] == 0 and d["count"] == 0 and len(d["months"]) == 1


def test_all_time_starts_at_the_first_record(sign_in, business):
    first = TODAY() - timedelta(days=100)
    finance.add_expense(OWNER, spent=first, category="Rent", memo="Old", amount=rupees(1))
    c = sign_in("Owner")
    page = c.get("/api/dashboard/pages/overview").json()
    assert page["start"] == str(first) and len(page["data"]["months"]) >= 4
    page = c.get(f"/api/dashboard/pages/overview?from={TODAY()}&to={TODAY()}").json()
    assert page["start"] == str(TODAY())


def test_capital_can_be_voided(business):
    finance.add_capital(OWNER, day=TODAY(), direction="out", amount=rupees(500), memo="Home")
    entry = Capital.objects.get(amount__lt=0)
    before = dashboard.balance()["closing"]
    finance.void_capital(OWNER, capital_id=entry.pk)
    assert dashboard.balance()["closing"] == before + rupees(500)
    with pytest.raises(OmsError, match="Already voided"):
        finance.void_capital(OWNER, capital_id=entry.pk)


def test_hand_over_rules(business):
    enter(paid=990)
    o = latest()
    orders.hand_over(OWNER, order_id=o.id)
    assert latest().fulfilment == "delivered" and latest().settlement == "none"
    enter(paid=100)
    with pytest.raises(OmsError, match="balance is open"):
        orders.hand_over(OWNER, order_id=latest().id)


def test_order_with_nothing_paid(business):
    """Pay on delivery without an advance. The parcel comes back; there is nothing to refund."""
    enter()
    o = latest()
    assert (o.payment, o.due, o.balance, payments.captured(o)) == ("cod", 0, rupees(990), 0)
    from apps.shipments import services as shipments

    to_shipped(o)
    shipments.start_rto(OWNER, order_id=o.id, reason="Refused")
    returns.receive(OWNER, order_id=o.id, restock=True)
    assert latest().returns == "closed"


def test_invoice_numbers_run_without_gaps(business):
    numbers = list(Order.objects.exclude(invoice_number="").order_by("invoice_number")
                   .values_list("invoice_number", flat=True))  # fmt: skip
    year = date.today().year - (date.today().month < 4)
    start = f"INV-{year % 100:02d}{(year + 1) % 100:02d}-"
    assert numbers == [f"{start}00001", f"{start}00002"]
    assert Order.objects.filter(invoice_number="").count() == 2  # The free orders.
