import json
import uuid

import pytest
from PIL import Image

from apps.catalog import services as catalog
from apps.catalog.models import Coupon, Product, Review
from apps.customers.models import CheckoutDraft
from apps.orders.models import Order
from apps.shipments import services as shipments
from core.tenancy import use_brand

from .conftest import OWNER, product, stock
from .test_orders import to_delivered, to_shipped

pytestmark = pytest.mark.django_db(databases="__all__")
KEY = {"HTTP_AUTHORIZATION": "Bearer " + "g" * 40}
CART = {"items": [{"slug": "bag", "quantity": 1}], "coupon": "", "partial": True}
SHOPPER = {"name": "Real Person", "email": "real@example.org", "phone": "9876543210",
           "street": "12 Main Road", "city": "Kochi", "state": "Kerala", "pin": "682001",
           "notes": ""}  # fmt: skip


def post(client, body, **headers):
    return client.post("/api/store", json.dumps(body), "application/json", **(headers or KEY))


def purchase(**extra):
    return {"action": "purchase", **CART, "request": str(uuid.uuid4()), "expected": 990,
            "address": SHOPPER, **extra}  # fmt: skip


@pytest.fixture
def shop(db, gateway):
    with use_brand("gogully"):
        product("bag")


def pay(client, opened):
    """Answer as the payment window does."""
    signed = {"razorpay_payment_id": "pay_" + opened["id"][:10],
              "razorpay_signature": "good" + opened["provider"]}  # fmt: skip
    return post(client, {"action": "verify", "id": opened["id"], **signed})


def buy(client, **extra) -> str:
    opened = post(client, purchase(**extra)).json()
    assert pay(client, opened).json() == {"id": opened["id"]}
    return opened["id"]


def test_keys(client, shop):
    assert client.get("/api/channel?op=catalogue").status_code == 403
    assert client.get("/api/channel", HTTP_AUTHORIZATION="Bearer ").status_code == 403
    assert client.get("/api/v1/products").status_code == 401
    r = post(client, {"action": "quote", **CART}, HTTP_AUTHORIZATION="Bearer nope")
    assert (r.status_code, r.json()) == (400, {"error": "Invalid origin."})
    # A valid key for another brand sees only that brand.
    r = client.get("/api/channel?op=catalogue", HTTP_AUTHORIZATION="Bearer " + "f" * 40)
    assert r.json() == []


def test_purchase_replay_receipt_and_invoice(client, shop):
    body = purchase()
    one, two = post(client, body).json(), post(client, body).json()
    assert one == two and one["amount"] == 10000 and one["key"] == "rzp_test_key"
    url = f"/api/channel?op=order&id={one['id']}"
    r = client.get(url, **KEY).json()
    assert r["status"] == "pending" and r["invoice"] is False
    assert client.get(f"/api/channel?op=invoice&id={one['id']}", **KEY).status_code == 404
    bad = {"action": "verify", "id": one["id"], "razorpay_signature": "x"}
    assert post(client, bad).status_code == 400
    assert pay(client, one).status_code == pay(client, one).status_code == 200
    assert post(client, body).json() == {"id": one["id"], "paid": True}
    r = client.get(url, **KEY).json()
    assert r == {
        "id": one["id"], "status": "confirmed", "invoice": True, "awb": None, "discount": 0,
        "items": [{"slug": "bag", "quantity": 1, "price": 990, "title": "Black Messenger"}],
        "total": 990, "due": 100, "email": "real@example.org",
    }  # fmt: skip
    pdf = client.get(f"/api/channel?op=invoice&id={one['id']}", **KEY)
    assert pdf["Content-Type"] == "application/pdf" and pdf.content.startswith(b"%PDF")
    assert client.get("/api/channel?op=invoice&id=" + "0" * 48, **KEY).status_code == 404


def test_no_order_and_no_stock_are_taken_without_a_gateway(client, db):
    with use_brand("gogully"):
        product("bag")
    assert client.get("/api/channel?op=status", **KEY).json() == {"payments": "off"}
    r = post(client, purchase())
    assert r.status_code == 400 and "not open yet" in r.json()["error"]
    with use_brand("gogully"):
        assert not Order.objects.exists() and stock() == 5


def test_status_names_the_gateway_mode(client, shop):
    assert client.get("/api/channel?op=status", **KEY).json() == {"payments": "test"}


@pytest.mark.parametrize(
    "change",
    [
        {"partial": "yes"}, {"items": []}, {"items": [{"slug": "bag", "quantity": 0}]},
        {"items": [{"slug": "bag", "quantity": "1"}]},
        {"items": [{"slug": "bag", "quantity": True}]},
        {"request": "x"}, {"expected": 9.5}, {"address": {**SHOPPER, "pin": "012345"}},
        {"address": {**SHOPPER, "phone": "1234567890"}}, {"address": None}, {"coupon": None},
    ],
)  # fmt: skip
def test_bad_entries(client, shop, change):
    r = post(client, purchase(**change))
    assert (r.status_code, r.json()) == (400, {"error": "Please check your entries."})


def test_store_rejections(client, shop):
    def error(body, **h):
        r = post(client, body, **{**KEY, **h})
        assert r.status_code == 400
        return r.json()["error"]

    assert error({"action": "admin", "key": "x"}) == "Channel action denied."
    assert error(purchase(), HTTP_X_OMS_BRAND="second").startswith("Business changed")
    assert error({"action": "quote", "x": "y" * 18000}) == "Request too large."
    r = client.post("/api/store", "{", "application/json", **KEY)
    assert r.json()["error"].startswith("Unable to complete")
    r = client.post("/api/store", "a=1", "text/plain", **KEY)
    assert r.json()["error"] == "Expected JSON."


def test_draft_is_converted(client, shop):
    key = str(uuid.uuid4())
    assert (
        post(
            client, {"action": "draft", **CART, "id": key, "consent": True, "phone": "9876543210"}
        ).json()
        == {}
    )
    order = buy(client, draft=key)
    with use_brand("gogully"):
        assert CheckoutDraft.objects.get().order_id == order


def test_reviews_need_a_delivered_order_and_moderation(client, shop):
    order = buy(client)
    body = {"action": "review", "email": "Real@example.org", "slug": "bag", "id": order,
            "name": "Asha", "stars": "5", "body": "Strong bag"}  # fmt: skip
    assert post(client, body).status_code == 400
    with use_brand("gogully"):
        to_delivered(Order.objects.get())
    assert post(client, body).json() == {"message": "Review submitted for moderation."}
    url = "/api/channel?op=reviews&id=bag"
    assert client.get(url, **KEY).json() == []
    with use_brand("gogully"):
        catalog.moderate(OWNER, review_id=Review.objects.get().pk, approve=True)
    assert client.get(url, **KEY).json() == [{"name": "Asha", "body": "Strong bag", "stars": 5}]


def test_media_upload_and_access(client, shop, media, tmp_path):
    path = tmp_path / "x.png"
    Image.new("RGB", (2000, 1000), "red").save(path)
    with use_brand("gogully"):
        url = catalog.upload_image(path.read_bytes())
        with pytest.raises(catalog.OmsError):
            catalog.upload_image(b"<svg onload=alert(1)>")
    key = url.removeprefix("/media/")
    r = client.get(f"/api/channel?op=media&id={key}", **KEY)
    assert r["Content-Type"] == "image/webp" and r["X-Content-Type-Options"] == "nosniff"
    other = {"HTTP_AUTHORIZATION": "Bearer " + "f" * 40}
    assert client.get(f"/api/channel?op=media&id={key}", **other).status_code == 404


def test_v1(client, shop):
    r = client.post("/api/v1/quotes", json.dumps(CART), "application/json", **KEY)
    assert r.json()["due"] == 100
    body = purchase()
    r = client.post("/api/v1/orders", json.dumps(body), "application/json", **KEY)
    assert r.status_code == 201
    assert client.get("/api/v1/orders/" + r.json()["id"], **KEY).json()["total"] == 990
    r = client.post(
        "/api/v1/orders", json.dumps({**body, "expected": 1}), "application/json", **KEY
    )
    assert r.status_code == 409
    r = client.post("/api/v1/quotes", json.dumps({}), "application/json", **KEY)
    assert r.status_code == 400
    assert client.get("/api/v1/orders/" + "0" * 48, **KEY).status_code == 404


def test_receipt_shows_ndr(client, shop):
    key = buy(client)
    with use_brand("gogully"):
        to_shipped(Order.objects.get())
        shipments.report_ndr(OWNER, order_id=key, reason="Refused")
        Coupon.objects.create(code="X10", percent=10)
        Product.objects.update(archived=True)
    r = client.get(f"/api/channel?op=order&id={key}", **KEY).json()
    assert r["attempts"] == [{}] and r["fulfilment"] == {
        "courier": "DTDC", "days": 3, "provider": "manual"
    }  # fmt: skip
    assert client.get("/api/channel?op=catalogue", **KEY).json() == []


def test_private_orders_are_refused_with_a_message(client, shop):
    """They need NimbusPost, which is not connected."""
    for op in ("view", "place"):
        r = post(client, {"action": "pilotShop", "op": op, "invite": "a" * 48, "confirm": True})
        assert r.status_code == 400 and "not open yet" in r.json()["error"]
    with use_brand("gogully"):
        assert not Order.objects.exists()
