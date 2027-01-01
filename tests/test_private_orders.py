"""Private order links: one customer, one item, full cash on delivery."""

from datetime import timedelta

import pytest
from django.utils import timezone

from apps.catalog.models import Product
from apps.orders import invitations
from apps.orders import services as orders
from apps.orders.models import Invitation, Order
from core.errors import OmsError
from core.money import rupees
from core.tenancy import use_brand

from .conftest import ADDRESS, OWNER, ROOT, STAFF, act, stock
from .test_storefront_api import post

pytestmark = pytest.mark.django_db(databases="__all__")
PHONE = str(ADDRESS["phone"])


@pytest.fixture
def secret(gogully):
    invitations.invite(OWNER, slug="bag", phone=PHONE)
    return invitations.token(Invitation.objects.get())


def place(secret, price=99000, **changes):
    return invitations.place(secret, address=ADDRESS | changes, price=price)


def test_invited_customer_orders_once(secret):
    seen = invitations.view(secret)
    assert seen["offer"]["price"] == 990 and not seen["placed"] and "id" not in seen
    first, again = place(secret), place(secret)
    assert first == again and first["placed"]
    o = Order.objects.get()
    assert (o.fulfilment, o.payment, o.due, o.balance) == ("verify", "cod", 0, 99000)
    assert first["ref"] == o.reference and stock() == 4
    assert invitations.view(secret)["id"] == o.id
    with pytest.raises(OmsError, match="already used"):
        invitations.revoke(OWNER, invitation_id=str(Invitation.objects.get().pk))


def test_link_is_only_for_the_invited_number_and_price(secret):
    with pytest.raises(OmsError, match="mobile number"):
        place(secret, phone="9000000000")
    with pytest.raises(OmsError, match="Review your full"):
        place(secret, price=100)
    Product.objects.update(price=rupees(500))
    assert place(secret)["offer"]["price"] == 990  # The promised price stays.


@pytest.mark.parametrize("change", ["expired", "revoked"])
def test_closed_links_do_not_work(secret, change):
    i = Invitation.objects.get()
    if change == "revoked":
        invitations.revoke(OWNER, invitation_id=str(i.pk))
    else:
        Invitation.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
    for use in (invitations.view, place):
        with pytest.raises(OmsError, match="invalid or expired"):
            use(secret)
    for bad in ("a" * 48, "x", "A" * 48):
        with pytest.raises(OmsError, match="invalid or expired"):
            invitations.view(bad)
    assert not Order.objects.exists()


def test_sold_out_item_is_refused(secret):
    orders.reserve(OWNER, request="r", items=[{"slug": "bag", "quantity": 5}], coupon="",
                   partial=False, expected=rupees(4950), address=ADDRESS)  # fmt: skip
    with pytest.raises(OmsError, match="sold out now"):
        place(secret)
    with pytest.raises(OmsError, match="sold out"):
        invitations.invite(OWNER, slug="bag", phone=PHONE)
    with pytest.raises(OmsError, match="Owner access"):
        invitations.invite(STAFF["Operations"], slug="bag", phone=PHONE)


def test_link_works_from_the_page_to_the_website(sign_in, shop, client):
    c = sign_in("Owner")
    assert act(c, "invite", slug="bag", phone=PHONE).json()["ok"]
    row = c.get(f"{ROOT}pages/private-orders").json()["page"]["rows"][0]
    address, _, secret = row["link"].partition("/private-order#")
    assert address.startswith("http") and len(secret) == 48 and row["state"] == "Open"
    with use_brand("gogully"):
        assert secret not in str(Invitation.objects.values())  # Only its digest is stored.
    ask = {"action": "pilotShop", "invite": secret}
    assert post(client, ask | {"op": "view"}).json()["offer"]["title"]
    entry = ask | {"op": "place", "address": ADDRESS, "price": 990}
    assert post(client, entry).status_code == 400  # The customer must confirm.
    done = post(client, entry | {"confirm": True}).json()
    assert done["placed"] and done["id"]
    row = c.get(f"{ROOT}pages/private-orders").json()["page"]["rows"][0]
    assert (row["state"], row["link"], row["order"]["reference"]) == ("Ordered", "", done["ref"])


@pytest.mark.django_db(databases="__all__", transaction=True)
def test_a_link_belongs_to_its_brand(secret):
    with use_brand("second"), pytest.raises(OmsError, match="invalid or expired"):
        invitations.view(secret)
