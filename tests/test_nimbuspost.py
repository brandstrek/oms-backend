"""The NimbusPost connection, with a stand-in for its servers."""

import io
import json
from datetime import timedelta
from urllib.error import HTTPError, URLError

import pytest
from django.core.cache import cache
from django.utils import timezone

from apps.integrations import nimbuspost
from apps.integrations.couriers import Scan, courier_provider, partner
from apps.notifications.alerts import alerts
from apps.notifications.models import Message
from apps.orders import services as orders
from apps.shipments import services as shipments
from apps.shipments.models import TrackingEvent
from apps.shipments.services import problems
from core.errors import OmsError
from core.tasks import JOBS
from core.tenancy import use_brand

from .conftest import OWNER, ROOT, STAFF, act, fresh, place, stock

pytestmark = pytest.mark.django_db(databases="__all__")
KEYS = {"key": "npk_1", "secret": "s3cret", "warehouse": "", "live": True}
BOX = {"grams": 750, "length": 30, "width": 25, "height": 5}


class Server:
    """What NimbusPost would answer. The shapes follow its API reference."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict | None]] = []
        self.orders: list[dict] = []
        self.fail: dict[str, Exception] = {}
        self.lose = False

    def paths(self) -> list[str]:
        return [p.split("?")[0] for p, _ in self.calls]

    def __call__(self, request, timeout):
        path = request.full_url.removeprefix(nimbuspost.API)
        body = json.loads(request.data) if request.data else None
        self.calls.append((path, body))
        assert request.headers["X-api-key"] == "npk_1"
        if error := self.fail.get(path.split("?")[0]):
            raise error
        data = self.answer(path.split("?")[0], body or {})
        return io.BytesIO(json.dumps({"success": True, "data": data, "meta": {}}).encode())

    def answer(self, path, body):
        if path == "warehouses":
            return [{"warehouse_id": "WH-1", "status": "active", "address": {"pincode": 673001}}]
        if path == "couriers":
            return [{}, {}]
        if path == "serviceability":
            return {"available": [
                {"courierId": "c1", "courierName": "Delhivery Surface", "tatDays": 4,
                 "result": {"totalPaise": 7000}},
                {"courierId": "c2", "courierName": "Xpressbees Air",
                 "result": {"totalPaise": 9000}},
            ], "excluded": []}  # fmt: skip
        if path == "orders" and body:
            self.orders = [{"order_id": "ORD-1", "order_status": "created", "shipment": {}}]
            return self.orders[0]
        if path == "orders":
            return self.orders
        if path == "shipments/book":
            self.orders[0] |= {"order_status": "booked", "shipment": {
                "awb": "AWB1", "courier_name": "Delhivery Surface", "amount": 82.6}}  # fmt: skip
            if self.lose:
                raise URLError("timed out")
            return {"awb": "AWB1", "price": {"total": 82.6}, "pickup_date": "2027-01-02",
                    "tracking_url": "https://nmbus.co/x"}  # fmt: skip
        if path == "shipments/cancel":
            self.orders[0]["order_status"] = "cancelled"
            return {}
        if path == "shipments/labels":
            return {"url": "https://files.nimbuspost.com/a.pdf"}
        raise AssertionError(path)


@pytest.fixture
def server(monkeypatch, settings):
    settings.NIMBUS = {**settings.NIMBUS, "gogully": KEYS}
    cache.clear()
    found = Server()
    monkeypatch.setattr(nimbuspost, "urlopen", found)
    return found


def packed(**kwargs):
    o = place(**kwargs)
    orders.verify(OWNER, order_id=o.id)
    return fresh(o)


def book(o, courier="Delhivery Surface"):
    return shipments.book(OWNER, order_id=o.id, courier=courier, revision=0, **BOX)


def test_booking_sends_the_right_units(gogully, server):
    o = packed()
    book(o)
    sent = dict(server.calls)
    quote = sent["serviceability"]
    assert quote["packages"][0]["weight"] == 750 and quote["orderValuePaise"] == 99000
    assert (quote["pickupPincode"], quote["paymentMode"]) == ("673001", "cod")
    order = next(b for p, b in server.calls if p == "orders" and b)
    assert order["package"]["weight"] == 0.75 and order["order_number"] == o.reference
    assert (order["order_amount"], order["order_collectable_amount"]) == (990, 890)
    assert order["shipping_address"]["pincode"] == 682001 and order["warehouse_id"] == "WH-1"
    assert sent["shipments/book"] == {"order_id": "ORD-1", "courier_id": "c1"}
    s = fresh(o).shipment
    assert (s.provider, s.provider_order, s.awb, s.fee) == ("nimbuspost", "ORD-1", "AWB1", 8260)
    assert str(s.pickup_at) == "2027-01-02" and s.days == 4


def test_prepaid_order_collects_nothing(gogully, server):
    book(packed(partial=False))
    order = next(b for p, b in server.calls if p == "orders" and b)
    assert order["payment_mode"] == "prepaid" and "order_collectable_amount" not in order


def test_lost_reply_never_books_twice(gogully, server):
    o = packed()
    server.lose = True
    with pytest.raises(OmsError, match="did not answer"):
        book(o)
    assert fresh(o).fulfilment == "packing"
    for other in (
        lambda: orders.cancel(OWNER, order_id=o.id),
        lambda: shipments.book_manual(OWNER, order_id=o.id, courier="DTDC", awb="X12345", fee=1,
                                      days=1, **BOX),
    ):  # fmt: skip
        with pytest.raises(OmsError, match="already booked"):
            other()
    book(o, "Xpressbees Air")
    assert server.paths().count("shipments/book") == 1
    assert (fresh(o).shipment.awb, fresh(o).shipment.courier) == ("AWB1", "Delhivery Surface")


def test_real_bookings_need_permission(gogully, server, settings):
    settings.NIMBUS = {**settings.NIMBUS, "gogully": KEYS | {"live": False}}
    o = packed()
    with pytest.raises(OmsError, match="switched off"):
        book(o)
    with pytest.raises(OmsError, match="switched off"):
        shipments.bulk(OWNER, ids=[o.id], operation="book", revision=0)
    assert server.calls == []
    assert "Real bookings are off" in shipments.check_connection(OWNER)
    assert server.paths() == ["couriers", "warehouses"]


def test_cancelled_booking_can_be_booked_again(gogully, server):
    o = packed()
    book(o)
    shipments.cancel_booking(OWNER, order_id=o.id)
    assert fresh(o).fulfilment == "packing" and "shipments/cancel" in server.paths()
    book(o)
    assert fresh(o).fulfilment == "booked"


@pytest.mark.parametrize(
    ("status", "text"), [(401, "refused the key"), (403, "admin role"), (429, "Wait"),
                         (422, "Bad pincode"), (503, "problem now")]
)  # fmt: skip
def test_refusals_are_explained(gogully, server, status, text):
    o = packed()
    detail = io.BytesIO(b'{"error": {"code": "X", "detail": "Bad pincode"}}')
    server.fail["serviceability"] = HTTPError("", status, "", None, detail)  # type: ignore[arg-type]
    with pytest.raises(OmsError, match=text) as e:
        book(o)
    assert "s3cret" not in str(e.value) and fresh(o).fulfilment == "packing"


def test_order_stays_readable_when_nimbuspost_is_down(sign_in, shop, server):
    c, o = sign_in("Fulfilment"), shop[1]
    with use_brand("gogully"):
        orders.verify(OWNER, order_id=o.id)
    server.fail["serviceability"] = URLError("down")
    r = c.get(f"{ROOT}orders/{o.id}").json()
    assert r["connected"] and r["live"] and "did not answer" in r["rates"]["reason"]


def test_label_comes_from_nimbuspost(sign_in, shop, server):
    c, o = sign_in("Fulfilment"), shop[1]
    with use_brand("gogully"):
        orders.verify(OWNER, order_id=o.id)
        book(o)
    r = c.get(f"/document/labels/{o.id}/")
    assert r.status_code == 302 and r["Location"] == "https://files.nimbuspost.com/a.pdf"
    assert not act(c, "nimbus_check").json().get("ok")  # Only the owner may check the keys.


def test_keys_of_one_brand_stay_with_it(server):
    with use_brand("second"):
        assert courier_provider() is None
    with use_brand("gogully"):
        assert courier_provider() is not None


def test_tracking_moves_orders(gogully, courier):
    o = packed()
    book(o, "Delhivery")
    awb = fresh(o).shipment.awb

    def scan(status, **more):
        courier.scans = [Scan(awb, status, **more), Scan("UNKNOWN", "delivered")]
        JOBS["sync_tracking"]()
        return fresh(o)

    assert scan("pickup_scheduled").fulfilment == "booked"
    assert scan("in_transit").fulfilment == "shipped"
    assert scan("out_for_delivery").fulfilment == "out"
    failed = timezone.now()
    for _ in range(2):
        assert scan("ndr", reason="Door locked", failed_at=failed).attempts.count() == 1
    shipments.retry(OWNER, order_id=o.id, note="Call first")
    assert courier.told == [("reattempt", awb, "Call first")]
    assert scan("ndr", reason="Door locked", failed_at=failed).attempts.count() == 1
    later = timezone.now() + timedelta(hours=1)
    assert scan("ndr", reason="Refused", failed_at=later).attempts.count() == 2
    done = scan("delivered")
    assert (done.fulfilment, done.settlement) == ("delivered", "pending")
    assert not done.attempts.filter(resolution="").exists()


def test_tracking_starts_a_return_and_reports_a_loss(gogully, courier):
    a, b = packed(), packed()
    book(a, "Delhivery")
    book(b, "Delhivery")
    courier.scans = [Scan(fresh(a).shipment.awb, "rto_in_transit"),
                     Scan(fresh(b).shipment.awb, "lost")]  # fmt: skip
    for _ in range(2):
        JOBS["sync_tracking"]()
    assert (fresh(a).fulfilment, fresh(a).returns) == ("rto", "inbound")
    assert courier.told == []  # The courier started this return itself.
    assert TrackingEvent.objects.filter(status="Lost by the courier").count() == 1


def test_bulk_keeps_paid_bookings(gogully, courier, monkeypatch):
    found = sorted((packed(), packed()), key=lambda o: o.id)
    real, count = courier.book, []

    def second_fails(c, rate):
        count.append(1)
        if len(count) == 2:
            raise OmsError("The wallet is empty.")
        return real(c, rate)

    monkeypatch.setattr(courier, "book", second_fails)
    ids = [o.id for o in found]
    answer = shipments.bulk(OWNER, ids=ids, operation="book", revision=0)
    assert answer == "Booked 1 of 2 orders, then stopped. The wallet is empty."
    assert [fresh(o).fulfilment for o in found] == ["booked", "packing"]


def test_service_names_belong_to_a_company():
    assert partner("Blue Dart Air 1KG") == partner("BlueDart Surface") == "Blue Dart"
    assert partner("Unknown Express") == "Other"


def test_lost_parcel_raises_an_alert_until_it_is_closed(gogully, courier):
    o = packed()
    book(o, "Delhivery")
    awb = fresh(o).shipment.awb
    before = stock()
    courier.scans = [Scan(awb, "lost")]
    JOBS["sync_tracking"]()
    for actor in (OWNER, STAFF["Fulfilment"]):
        found = [n for n in alerts(actor) if n["title"] == "Lost by the courier"]
        assert len(found) == 1 and o.reference in found[0]["detail"]
    assert not [n for n in alerts(STAFF["Returns"]) if "courier" in n["title"]]
    messages = Message.objects.count()
    with pytest.raises(OmsError, match="Operations access"):
        shipments.close_lost(STAFF["Fulfilment"], order_id=o.id, note="Claim 1")
    shipments.close_lost(OWNER, order_id=o.id, note="Claim 1")
    done = fresh(o)
    assert (done.fulfilment, done.returns, done.case.amount) == ("rto", "refund_due", 10000)
    assert not done.case.restocked and stock() == before
    assert Message.objects.count() == messages  # Nobody tells the customer that it is coming.
    assert not [n for n in alerts(OWNER) if n["title"] == "Lost by the courier"]


def test_parcel_lost_on_the_way_back(gogully, courier):
    o = packed()
    book(o, "Delhivery")
    awb = fresh(o).shipment.awb
    for status in ("in_transit", "rto_in_transit", "rto_lost"):
        courier.scans = [Scan(awb, status)]
        JOBS["sync_tracking"]()
    assert [n for n in alerts(OWNER) if n["title"] == "Lost by the courier"]
    shipments.close_lost(OWNER, order_id=o.id, note="Claim 2")
    assert fresh(o).returns == "refund_due" and not problems().exists()
    with pytest.raises(OmsError, match="did not report"):
        shipments.close_lost(OWNER, order_id=o.id, note="Again")


def rates_on_page(client, o):
    answer = client.get(f"{ROOT}orders/{o.id}")
    assert answer.status_code == 200
    return answer.json()["rates"]


def test_order_opens_when_the_cache_is_down(gogully, server, monkeypatch, sign_in):
    class Down:
        def get(self, *args):
            raise ConnectionError("Redis is down")

        set = get

    monkeypatch.setattr(nimbuspost, "cache", Down())
    found = rates_on_page(sign_in("Owner"), packed())
    assert [r["fee"] for r in found["choices"]] == [7000, 9000]


@pytest.mark.parametrize(
    ("path", "data"),
    [("warehouses", {"rows": []}), ("warehouses", [{"warehouse_id": "WH-1", "address": None}]),
     ("serviceability", []), ("serviceability", {"available": [{"result": {"totalPaise": 1}}]})],
)  # fmt: skip
def test_order_opens_after_an_unknown_answer(gogully, server, monkeypatch, sign_in, path, data):
    usual = server.answer
    monkeypatch.setattr(server, "answer", lambda p, b: data if p == path else usual(p, b))
    found = rates_on_page(sign_in("Owner"), packed())
    assert found["choices"] == [] and "unknown answer" in found["reason"]


def test_courier_without_a_price_is_left_out(gogully, server, monkeypatch, sign_in):
    usual = server.answer
    rows = [
        {"courierId": "c0", "courierName": "DTDC"},
        {"courierId": "c3", "courierName": "DTDC Air", "result": {"totalPaise": None}},
    ]

    def answer(path, body):
        data = usual(path, body)
        return {"available": rows + data["available"]} if path == "serviceability" else data

    monkeypatch.setattr(server, "answer", answer)
    found = rates_on_page(sign_in("Owner"), packed())
    assert [r["fee"] for r in found["choices"]] == [7000, 9000]
