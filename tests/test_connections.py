"""What happens before and after Razorpay, NimbusPost and the SMS service are connected."""

import json
import sqlite3
import time

import pytest
from django.core.management import CommandError, call_command

from apps.catalog.models import Product
from apps.inventory.models import StockItem
from apps.notifications import services as notifications
from apps.notifications.models import Message
from apps.orders import services as orders
from apps.orders.models import Order
from apps.payments import services as payments
from apps.returns.models import ReturnCase
from apps.shipments import services as shipments
from core.actors import STOREFRONT
from core.errors import OmsError
from core.tenancy import use_brand

from .conftest import OWNER, fresh, place, reserve, stock

pytestmark = pytest.mark.django_db(databases="__all__")


def answer(order, payment="pay_1", signature=None):
    signature = signature or "good" + order.gateway_order
    return {"razorpay_payment_id": payment, "razorpay_signature": signature}


def opened(**kwargs):
    order = reserve(**kwargs)
    payments.start(order)
    return fresh(order)


def test_payment_is_confirmed_once(gogully, gateway):
    o = opened()
    with pytest.raises(OmsError, match="could not be verified"):
        payments.confirm(STOREFRONT, order_id=o.id, payload=answer(o, signature="bad"))
    assert fresh(o).fulfilment == "unpaid" and not fresh(o).invoice_number
    for _ in range(2):
        payments.confirm(STOREFRONT, order_id=o.id, payload=answer(o))
    assert (fresh(o).fulfilment, payments.captured(o)) == ("verify", 10000)
    assert payments.start(fresh(o)) == {"id": o.id, "paid": True}
    with pytest.raises(OmsError, match="already paid"):
        payments.confirm(STOREFRONT, order_id=o.id, payload=answer(o, "pay_2"))


def test_late_payment_waits_for_a_refund(gogully, gateway):
    o = opened()
    orders.cancel(OWNER, order_id=o.id)
    payments.confirm(STOREFRONT, order_id=o.id, payload=answer(o))
    o = fresh(o)
    assert (o.fulfilment, o.returns, stock()) == ("cancelled", "refund_due", 5)
    assert ReturnCase.objects.get().amount == payments.captured(o) == 10000
    payments.refund(OWNER, order_id=o.id, method="UPI", reference="R")
    assert payments.captured(o) == 0


def test_booking_needs_a_connection_or_a_manual_entry(gogully):
    o = place()
    orders.verify(OWNER, order_id=o.id)
    with pytest.raises(OmsError, match="not connected"):
        shipments.bulk(OWNER, ids=[o.id], operation="book", revision=0)
    with pytest.raises(OmsError, match="not connected"):
        shipments.book(OWNER, order_id=o.id, courier="DTDC", revision=0, grams=1, length=1,
                       width=1, height=1)  # fmt: skip


def test_connected_courier_books_in_bulk(gogully, courier):
    o = place()
    orders.verify(OWNER, order_id=o.id)
    shipments.bulk(OWNER, ids=[o.id], operation="book", revision=0)
    assert fresh(o).shipment.provider == "nimbuspost" and fresh(o).shipment.awb.startswith("NP")


def test_messages_wait_until_sms_is_connected(gogully):
    orders.verify(OWNER, order_id=place().id)
    m = Message.objects.get()
    assert m.status == "unsent" and "is confirmed. Paid ₹100. Balance on delivery ₹890." in m.text
    notifications.deliver(m.pk)
    assert Message.objects.get().status == "unsent"


@pytest.mark.django_db(databases="__all__", transaction=True)
def test_sms_is_sent_once(sms):
    from .conftest import product

    with use_brand("gogully"):
        product("bag")
        a, b = place(), place()
        orders.verify(OWNER, order_id=a.id)
        assert [phone for phone, _ in sms.sent] == ["9876543210"]
        notifications.deliver(Message.objects.get().pk)
        assert len(sms.sent) == 1 and Message.objects.get().status == "sent"
        sms.broken = True
        orders.verify(OWNER, order_id=b.id)
        assert Message.objects.filter(status="failed").count() == 1


def test_catalogue_starts_without_stock(db):
    call_command("load_catalogue", verbosity=0)
    with use_brand("gogully"):
        assert Product.objects.count() == 8 and not StockItem.objects.exclude(available=0).exists()
        call_command("load_catalogue", verbosity=0)
        assert Product.objects.count() == 8 and not Order.objects.exists()


TABLES = {
    "catalogue": "slug, content, archived, revision", "stock": "slug, qty",
    "media": "id, image, created", "coupons": "code, percent, minimum",
    "orders": "id, request, status, mode, provider, payment, awb, details, created",
    "reviews": "slug, email, name, stars, body, approved",
    "employees": "id, name, permission, credential, active",
    "activity": "id, actor, operation, target, created", "courier_settings": "revision, content",
    "purchase_costs": "slug, amount", "remittances": "ref, awb, amount, outcome, created",
    "suppliers": "id, name, contact, email, phone, notes, active, created",
    "purchases": "id, supplier, due, phase, version, lines, created",
    "vendor_payments": "id, purchase, amount, memo, created",
    "movements": "id, slug, delta, balance, reason, ref, created",
    "expenses": "id, spent, category, memo, amount, voided, created",
    "contacts": "email, tag, notes", "console_data": "bucket, token, payload, created",
    "factors": "id", "snapshots": "id", "push_devices": "id",
}  # fmt: skip


@pytest.fixture
def earlier_oms(tmp_path):
    """A small database in the format of the Next.js OMS."""
    path = tmp_path / "old.sqlite"
    now = int(time.time() * 1000)
    db = sqlite3.connect(path)
    for name, columns in TABLES.items():
        db.execute(f"CREATE TABLE {name} ({columns})")
    item = {"name": "Messenger", "color": "Black", "price": 990, "originalPrice": 1500,
            "description": "d", "images": []}  # fmt: skip
    details = {
        "address": {"name": "Asha", "email": "Asha@example.com", "phone": "9876543210",
                    "street": "12 Main Road", "city": "Kochi", "state": "Kerala", "pin": "682001",
                    "notes": ""},
        "items": [{"slug": "bag", "title": "Black Messenger", "quantity": 1, "price": 990}],
        "discount": 0, "total": 990, "due": 100, "fulfilment": {"phase": "Booked", "verified": now,
        "booked": now, "courier": "Delhivery"}, "deliveredAt": now,
    }  # fmt: skip
    db.execute("INSERT INTO catalogue VALUES ('bag', ?, 0, 1)", [json.dumps(item)])
    db.execute("INSERT INTO stock VALUES ('bag', 4)")
    db.execute(
        "INSERT INTO orders VALUES (?, 'r1', 'delivered', 'live', 'p', 'pay_1', 'AWB12345', ?, ?)",
        ["a" * 48, json.dumps(details), now],
    )
    db.commit()
    yield path, db
    db.close()


@pytest.mark.django_db(databases="__all__", transaction=True)
def test_import_from_the_earlier_oms(earlier_oms):
    path, db = earlier_oms
    call_command("import_legacy", "gogully", str(path), "--dry-run", verbosity=0)
    with use_brand("gogully"):
        assert not Order.objects.exists()
    call_command("import_legacy", "gogully", str(path), verbosity=0)
    with use_brand("gogully"):
        o = Order.objects.get()
        assert (o.fulfilment, o.settlement, o.balance) == ("delivered", "pending", 89000)
        assert o.shipment.provider == "nimbuspost" and payments.captured(o) == 10000
        assert stock() == 4


def test_import_refuses_trial_orders(earlier_oms):
    path, db = earlier_oms
    db.execute("UPDATE orders SET mode = 'demo'")
    db.commit()
    with pytest.raises(CommandError, match="real data only"):
        call_command("import_legacy", "gogully", str(path), verbosity=0)
