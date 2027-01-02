"""The Razorpay connection, with a stand-in for its servers."""

import hashlib
import hmac
import io
import json
import os
import subprocess
import sys
from datetime import timedelta
from urllib.error import HTTPError, URLError

import pytest
from django.conf import settings
from django.utils import timezone

from apps.integrations import razorpay
from apps.integrations.payments import payment_gateway
from apps.orders import services as orders
from apps.orders.models import Order
from apps.payments import services as payments
from core.actors import STOREFRONT
from core.errors import OmsError
from core.tasks import JOBS
from core.tenancy import use_brand

from .conftest import OWNER, STAFF, fresh, product, reserve, stock

pytestmark = pytest.mark.django_db(databases="__all__")
KEYS = {"key": "rzp_test_1", "secret": "s3cret", "webhook_secret": "hook"}
ADDRESS = "/api/webhooks/razorpay/gogully"


def sign(secret: str, text: str) -> str:
    return hmac.new(secret.encode(), text.encode(), hashlib.sha256).hexdigest()


class Server:
    """What Razorpay would answer."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict | None]] = []
        self.payment = {"id": "pay_1", "order_id": "order_1", "status": "captured",
                        "amount": 10000, "currency": "INR"}  # fmt: skip
        self.refuse_capture = False
        self.down = False

    def __call__(self, request, timeout):
        path = request.full_url.removeprefix(razorpay.API)
        body = json.loads(request.data) if request.data else None
        self.calls.append((path, body))
        assert request.headers["Authorization"].startswith("Basic ")
        if self.down:
            raise URLError("down")
        if path == "orders":
            return io.BytesIO(b'{"id": "order_1"}')
        if path.endswith("/payments"):
            failed = {**self.payment, "id": "pay_0", "status": "failed"}
            return io.BytesIO(json.dumps({"items": [failed, self.payment]}).encode())
        if path.endswith("/capture"):
            self.payment["status"] = "captured"
            if self.refuse_capture:
                raise HTTPError(request.full_url, 400, "", None, None)  # type: ignore[arg-type]
        return io.BytesIO(json.dumps(self.payment).encode())


@pytest.fixture
def server(monkeypatch, settings):
    settings.RAZORPAY = {**settings.RAZORPAY, "gogully": KEYS}
    found = Server()
    monkeypatch.setattr(razorpay, "urlopen", found)
    return found


def answer(payment="pay_1", order="order_1", secret="s3cret"):
    return {
        "razorpay_payment_id": payment,
        "razorpay_signature": sign(secret, f"{order}|{payment}"),
    }


def paying():
    o = reserve()
    payments.start(o)
    return fresh(o)


def report(client, body: dict, secret="hook", address=ADDRESS):
    text = json.dumps(body)
    return client.post(address, text, content_type="application/json",
                       headers={"X-Razorpay-Signature": sign(secret, text)})  # fmt: skip


def captured_event(order="order_1", payment="pay_1"):
    return {"event": "payment.captured",
            "payload": {"payment": {"entity": {"id": payment, "order_id": order}}}}  # fmt: skip


def test_gateway_needs_the_keys_of_its_brand(server, db):
    with use_brand("gogully"):
        gateway = payment_gateway()
        assert gateway and (gateway.mode, gateway.key) == ("test", "rzp_test_1")
    with use_brand("second"):
        assert payment_gateway() is None


def test_one_payment_for_one_order(server, gogully):
    o = reserve()
    first = payments.start(o)
    assert first == {"id": o.id, "provider": "order_1", "key": "rzp_test_1", "amount": 10000}
    assert payments.start(fresh(o)) == first == payments.start(o)
    ((path, body),) = server.calls[:1]
    assert path == "orders" and body and (body["amount"], body["currency"]) == (10000, "INR")
    assert body["receipt"] == o.id[:40] and body["payment"]["capture"] == "automatic"
    assert [p for p, _ in server.calls] == ["orders"] * len(server.calls)


@pytest.mark.parametrize("refused", [False, True])
def test_authorized_money_is_captured(server, gogully, refused):
    o = paying()
    server.payment["status"], server.refuse_capture = "authorized", refused
    payments.confirm(STOREFRONT, order_id=o.id, payload=answer())
    assert ("payments/pay_1/capture", {"amount": 10000, "currency": "INR"}) in server.calls
    assert fresh(o).fulfilment == "verify" and payments.captured(o) == 10000


@pytest.mark.parametrize("payload", [
    answer(secret="wrong"), answer(order="order_2"), {}, answer(payment="pay_1/../x"),
])  # fmt: skip
def test_wrong_signatures_are_refused(server, gogully, payload):
    o = paying()
    calls = len(server.calls)
    with pytest.raises(OmsError, match="could not be verified"):
        payments.confirm(STOREFRONT, order_id=o.id, payload=payload)
    assert fresh(o).fulfilment == "unpaid" and len(server.calls) == calls


def test_payment_of_another_order_or_without_money_is_refused(server, gogully):
    o = paying()
    for change, text in (({"status": "failed"}, "not complete"), ({"order_id": "x"}, "verified")):
        server.payment = {**server.payment, **change}
        with pytest.raises(OmsError, match=text):
            payments.confirm(STOREFRONT, order_id=o.id, payload=answer())
    server.down = True
    with pytest.raises(OmsError, match="did not answer"):
        payments.confirm(STOREFRONT, order_id=o.id, payload=answer())
    assert fresh(o).fulfilment == "unpaid"


def test_expired_order_is_not_called_paid(server, gogully):
    o = paying()
    Order.objects.filter(pk=o.pk).update(created_at=timezone.now() - timedelta(hours=1))
    orders.expire_reservations(OWNER)
    assert payments.start(fresh(o)) == {"id": o.id, "expired": True}


def test_webhook_completes_an_order_once(server, client, db):
    with use_brand("gogully"):
        product("bag")
        o = paying()
    assert report(client, captured_event(), secret="wrong").status_code == 400
    with use_brand("gogully"):
        assert fresh(o).fulfilment == "unpaid"
    for _ in range(2):
        assert report(client, captured_event()).status_code == 200
    with use_brand("gogully"):
        payments.confirm(STOREFRONT, order_id=o.id, payload=answer())
        assert fresh(o).fulfilment == "verify" and o.payments.count() == 1 and stock() == 4


@pytest.mark.parametrize("status", ["captured", "authorized"])
def test_lost_confirmation_is_found_by_asking(server, gogully, status):
    o = paying()
    server.payment["status"] = "failed"
    with pytest.raises(OmsError, match="received no money"):
        payments.check_payment(OWNER, order_id=o.id)
    assert fresh(o).fulfilment == "unpaid"
    server.payment["status"] = status
    assert "Payment found" in payments.check_payment(OWNER, order_id=o.id)
    assert fresh(o).fulfilment == "verify" and payments.captured(o) == 10000
    with pytest.raises(OmsError, match="no open online payment"):
        payments.check_payment(OWNER, order_id=o.id)
    with pytest.raises(OmsError, match="access required"):
        payments.check_payment(STAFF["Returns"], order_id=o.id)


def test_job_finds_the_payment_before_the_order_expires(server, gogully):
    o = paying()
    Order.objects.filter(pk=o.pk).update(created_at=timezone.now() - timedelta(minutes=40))
    left = stock()
    server.down = True
    assert payments.find_payments(OWNER) == 0
    server.down = False
    JOBS["expire_reservations"]()
    assert fresh(o).fulfilment == "verify" and stock() == left
    assert payments.find_payments(OWNER) == 0 and o.payments.count() == 1


def test_money_found_after_expiry_becomes_a_refund(server, gogully):
    o = paying()
    Order.objects.filter(pk=o.pk).update(created_at=timezone.now() - timedelta(hours=1))
    orders.expire_reservations(OWNER)
    assert "Refund it" in payments.check_payment(OWNER, order_id=o.id)
    assert (fresh(o).fulfilment, fresh(o).returns) == ("expired", "refund_due")


def test_webhook_ignores_other_events(server, client, db):
    assert report(client, captured_event(order="order_of_another_app")).status_code == 200
    assert report(client, {"event": "payment.failed", "payload": {}}).status_code == 200
    assert report(client, {}, address=ADDRESS + "x").status_code == 404
    assert report(client, {}, address="/api/webhooks/razorpay/second").status_code == 400
    assert client.get(ADDRESS).status_code == 405


@pytest.mark.parametrize("key, live, works", [
    ("rzp_test_a", "no", True), ("rzp_live_a", "no", False), ("rzp_live_a", "yes", True),
    ("secret", "yes", False),
])  # fmt: skip
def test_live_keys_need_permission(key, live, works):
    env = {**os.environ, "RAZORPAY_KEY_ID": key, "RAZORPAY_LIVE": live,
           "DJANGO_SETTINGS_MODULE": "config.settings.development"}  # fmt: skip
    code = "from django.conf import settings; settings.RAZORPAY"
    run = subprocess.run([sys.executable, "-c", code], env=env, cwd=settings.BASE_DIR,
                         capture_output=True, check=False)  # fmt: skip
    assert (run.returncode == 0) is works
