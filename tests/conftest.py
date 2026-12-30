import json
import uuid

import pytest
from django.conf import settings

from apps.accounts.models import User
from apps.brands.models import Brand, Membership
from apps.catalog.models import Product
from apps.inventory.models import StockItem
from apps.orders import services as orders
from apps.orders.models import Order
from apps.payments import services as payments
from core.actors import Actor
from core.money import rupees
from core.tenancy import brand_atomic, use_brand

from .fakes import FakeCourier, FakeGateway, FakeSms

OWNER = Actor("1", "Olive", "Owner")
STAFF = {r: Actor(r, r, r) for r in ("Operations", "Fulfilment", "Returns")}
ADDRESS = {
    "name": "Asha Nair", "email": "asha@example.com", "phone": "9876543210",
    "street": "12 Main Road", "city": "Kochi", "state": "Kerala", "pin": "682001",
    "notes": "", "whatsapp": True,
}  # fmt: skip
PASSWORD = "correct-horse-battery"
ROOT = "/api/dashboard/"


def product(slug, price=990, stock=5, cost=400, **extra):
    p = Product.objects.create(
        slug=slug,
        name=extra.get("name", "Messenger"),
        color=extra.get("color", "Black"),
        price=rupees(price),
        original_price=rupees(extra.get("mrp", price)),
        description="d",
        features="f",
        images=["/gogully/bag-0-0.jpg"],
    )
    StockItem.objects.create(
        product=p, available=stock, unit_cost=None if cost is None else rupees(cost)
    )
    return p


def reserve(slug="bag", qty=1, partial=True, coupon="", request=None, expected=None, items=None):
    items = items or [{"slug": slug, "quantity": qty}]
    if expected is None:
        expected = orders.quote(items, coupon, partial).total
    return orders.reserve(
        OWNER,
        request=request or str(uuid.uuid4()),
        items=items,
        coupon=coupon,
        partial=partial,
        expected=expected,
        address=ADDRESS,
    )


def place(*args, **kwargs):
    """A website order whose payment arrived."""
    order = reserve(*args, **kwargs)
    with brand_atomic():
        order = Order.objects.select_for_update().get(pk=order.pk)
        if order.fulfilment == Order.Fulfilment.UNPAID:
            payments.capture(order, OWNER, "Razorpay", f"pay_{order.id}")
    return order


def post(client, path, **data):
    return client.post(ROOT + path, json.dumps(data), "application/json")


def act(client, name, key=None, /, **data):
    """Press one dashboard button."""
    return post(client, f"actions/{name}", key=key or str(uuid.uuid4()), data=data)


def fresh(order) -> Order:
    return Order.objects.get(pk=order.pk)


def stock(slug="bag") -> int:
    return StockItem.objects.get(product__slug=slug).available


@pytest.fixture(autouse=True)
def brands(request):
    if "db" in request.fixturenames or "transactional_db" in request.fixturenames:
        for b in settings.BRAND_SLUGS:
            Brand.objects.get_or_create(slug=b, defaults={"name": b.title()})


@pytest.fixture
def gateway(monkeypatch):
    """Razorpay is connected."""
    fake = FakeGateway()
    monkeypatch.setattr("apps.payments.services.payment_gateway", lambda: fake)
    monkeypatch.setattr("apps.storefront_api.contract.payment_gateway", lambda: fake)
    return fake


@pytest.fixture
def courier(monkeypatch):
    """NimbusPost is connected."""
    fake = FakeCourier()
    for module in ("shipments.services", "integrations.couriers", "dashboard.pages"):
        monkeypatch.setattr(f"apps.{module}.courier_provider", lambda: fake)
    return fake


@pytest.fixture
def sms(monkeypatch):
    """The SMS service is connected."""
    fake = FakeSms()
    for module in ("apps.notifications.services", "apps.customers.services", "core.tasks"):
        monkeypatch.setattr(f"{module}.sms_gateway", lambda: fake)
    return fake


@pytest.fixture
def gogully(db):
    with use_brand("gogully"):
        product("bag")
        yield


@pytest.fixture
def people(db, brands):
    """One owner for every brand. Each staff member belongs to GoGully only."""
    out = {}
    for role in ("Owner", "Operations", "Fulfilment", "Returns"):
        u = User.objects.create_user(role.lower(), password=PASSWORD, display_name=role)
        for b in settings.BRAND_SLUGS if role == "Owner" else ["gogully"]:
            Membership.objects.create(user=u, brand_id=b, role=role)
        out[role] = u
    return out


@pytest.fixture
def sign_in(client, people):
    def run(role, brand="gogully"):
        client.force_login(people[role])
        s = client.session
        s["brand"] = brand
        s.save()
        return client

    return run


@pytest.fixture
def shop(db):
    """One delivered order and two that wait for verification."""
    from .test_orders import to_delivered

    with use_brand("gogully"):
        product("bag", stock=20)
        return [to_delivered(place()), place(), place()]


@pytest.fixture
def media(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path
    return tmp_path
