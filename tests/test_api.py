"""The JSON that feeds the React dashboard."""

import inspect
import json
import re
import uuid

import pyotp
import pytest
from django.test import Client

from apps.accounts.models import User
from apps.audit.models import Activity
from apps.catalog.models import Product
from apps.dashboard.actions import ACTIONS
from apps.dashboard.encode import encode
from apps.dashboard.pages import PAGES
from apps.orders import services as orders
from apps.orders.models import Order
from core.tenancy import use_brand

from .conftest import OWNER, PASSWORD, ROOT, act, place, post, product, stock
from .test_orders import to_booked, to_delivered

pytestmark = pytest.mark.django_db(databases="__all__")
# Names that only the owner may receive.
SECRET = {"unit_cost", "fee", "other_cost", "margin", "profit", "pnl", "cash", "goods"}


ENTRY = {
    "purpose": "sale", "items": "bag:2", "discount": 80, "paid": 500, "method": "UPI",
    "reference": "UPI-1", "day": "2026-01-05", "handover": False, "name": "Asha Nair",
    "phone": "9876543210", "email": "", "street": "12 Main Road", "city": "Kochi",
    "state": "Kerala", "pin": "682001", "notes": "", "updates": True,
}  # fmt: skip


def names(value) -> set[str]:
    if isinstance(value, dict):
        return set(value) | set().union(*map(names, value.values()), set())
    return set().union(*map(names, value), set()) if isinstance(value, list) else set()


@pytest.mark.django_db(databases="__all__", transaction=True)
def test_every_page_enforces_its_roles(sign_in, shop):
    with use_brand("gogully"):
        to_booked(shop[1])
    for role in ("Owner", "Operations", "Fulfilment", "Returns"):
        c = sign_in(role)
        for name, page in PAGES.items():
            r = c.get(f"{ROOT}pages/{name}")
            assert r.status_code == (200 if role in page.roles else 403), (role, name)
            assert "no-store" in r["Cache-Control"]
            if role != "Owner" and r.status_code == 200:
                assert not names(r.json()) & SECRET, (role, name)
        assert c.get(ROOT + "portfolio").status_code == (200 if role == "Owner" else 403)
    assert c.get(ROOT + "pages/unknown").status_code == 404


def test_session_lists_only_allowed_work(sign_in, shop):
    for role in ("Owner", "Operations", "Fulfilment", "Returns"):
        s = sign_in(role).get(ROOT + "session").json()
        assert s["stage"] == "ready" and s["brand"]["slug"] == "gogully"
        shown = {i["key"] for g in s["nav"] for i in g["items"]}
        assert shown == {k for k, p in PAGES.items() if role in p.roles}
        assert set(s["forms"]) == {k for k, a in ACTIONS.items() if role in a.roles}


def test_every_action_enforces_its_roles(sign_in, shop):
    for role in ("Operations", "Fulfilment", "Returns"):
        c = sign_in(role)
        for name, action in ACTIONS.items():
            if role not in action.roles:
                r = act(c, name)
                assert r.status_code == 422 and "cannot do this" in r.json()["error"], (role, name)
    assert post(sign_in("Operations"), "staff", name="Ana", username="ana").status_code == 403


def test_order_detail_hides_owner_figures(sign_in, shop):
    with use_brand("gogully"):
        to_booked(shop[1])
    url = f"{ROOT}orders/{shop[1].id}"
    owner = sign_in("Owner").get(url).json()
    assert owner["order"]["shipment"]["fee"] and "other_cost" in owner
    assert not names(sign_in("Fulfilment").get(url).json()) & SECRET
    assert sign_in("Returns").get(url).status_code == 404


def test_courier_rates(sign_in, shop, courier):
    c, o = sign_in("Fulfilment"), shop[1]
    with use_brand("gogully"):
        orders.verify(OWNER, order_id=o.id)
    first = c.get(f"{ROOT}orders/{o.id}").json()
    assert first["rates"]["choices"] and first["parcel"]["chargeable"]
    url = f"{ROOT}orders/{o.id}/rates?length=10&width=10&height=10&grams="
    assert c.get(url + "500").json()["parcel"]["grams"] == 500
    assert c.get(url + "0").status_code == c.get(url + "x").status_code == 422


def test_actions_run_once_and_explain_errors(sign_in, shop):
    c, key, o = sign_in("Owner"), str(uuid.uuid4()), shop[1]
    assert "Verification note" in act(c, "risk", key, order_id=o.id, note="x").json()["error"]
    a = act(c, "risk", key, order_id=o.id, note="Called")
    b = act(c, "risk", key, order_id=o.id, note="Called")
    assert a.json() == b.json() and a.json()["ok"]
    assert act(c, "risk", key, order_id=o.id, note="Other").status_code == 422
    act(c, "verify", order_id=o.id)
    r = act(c, "scan", order_id=o.id, code="wrong").json()
    assert not r["ok"] and r["message"].startswith("Rejected")
    for bad in ("[]", "{", '{"key": 1}', '{"key": "a", "data": 3}'):
        r = c.post(ROOT + "actions/verify", bad, "application/json")
        assert r.status_code in {400, 422}


def test_repeated_submission_runs_once(sign_in, shop):
    c, key = sign_in("Owner"), str(uuid.uuid4())
    a, b = act(c, "new_order", key, **ENTRY), act(c, "new_order", key, **ENTRY)
    assert a.status_code == b.status_code == 200 and a.json() == b.json()
    with use_brand("gogully"):
        assert Order.objects.count() == 4
        assert Activity.objects.filter(operation="Create order").count() == 1


def test_rejected_scan_does_not_block_the_next_scan(sign_in, shop):
    c, key, o = sign_in("Fulfilment"), str(uuid.uuid4()), shop[1]
    with use_brand("gogully"):
        orders.verify(OWNER, order_id=o.id)
    assert act(c, "scan", key, order_id=o.id, code="wrong").json()["message"].startswith("Rejected")
    assert act(c, "scan", key, order_id=o.id, code="bag").json()["message"].startswith("Pack")


def test_order_detail_opens_in_every_state(sign_in, shop):
    c = sign_in("Owner")
    with use_brand("gogully"):
        to_booked(shop[1])
        orders.cancel(OWNER, order_id=shop[2].id)
    for o in shop:
        assert c.get(f"{ROOT}orders/{o.id}").status_code == 200


def test_services_and_forms_match(gogully):
    """Every form field is a parameter of its service."""
    for name, a in ACTIONS.items():
        p = inspect.signature(a.run).parameters
        if not any(x.kind == x.VAR_KEYWORD for x in p.values()):
            assert set(a.fields) <= set(p), name
        assert a.form().fields.keys() == a.fields.keys()


def test_lists_and_switches_reach_the_form(sign_in, shop):
    c = sign_in("Owner")
    p = c.get(ROOT + "pages/couriers").json()
    entry = {**p["initial"], "enabled": ["Delhivery", "Xpressbees"], "override": False}
    assert act(c, "courier_policy", **entry).status_code == 200
    now = c.get(ROOT + "pages/couriers").json()["initial"]
    assert now["enabled"] == ["Delhivery", "Xpressbees"] and now["override"] is False


@pytest.mark.django_db(databases="__all__", transaction=True)
def test_brands_stay_separate(client, people, shop):
    assert client.get(ROOT + "pages/orders").json()["stage"] == "signed_out"
    client.force_login(people["Operations"])
    s = client.session
    s["brand"] = "second"  # No membership there.
    s.save()
    r = client.get(ROOT + "pages/orders")
    assert r.status_code == 401 and r.json()["stage"] == "brand"
    assert post(client, "brand", brand="second").status_code == 404
    client.force_login(people["Owner"])
    assert post(client, "brand", brand="second").status_code == 200
    assert client.get(ROOT + "pages/orders").json()["page"]["total"] == 0
    assert client.get(f"{ROOT}orders/{shop[0].id}").status_code == 404
    rows = client.get(ROOT + "portfolio").json()["rows"]
    assert {r["brand"]["slug"]: r["count"] for r in rows}["gogully"] == 3


def test_writes_need_a_csrf_token(people):
    c = Client(enforce_csrf_checks=True)
    assert post(c, "login", username="owner", password=PASSWORD).status_code == 403
    token = c.get(ROOT + "session").json()["csrf"]
    data = json.dumps({"username": "owner", "password": PASSWORD})
    r = c.post(ROOT + "login", data, "application/json", headers={"X-CSRFToken": token})
    assert r.status_code == 200


def test_sign_in_two_factor_and_recovery(client, people):
    def stage():
        return client.get(ROOT + "session").json()["stage"]

    assert post(client, "login", username="owner", password="wrong").status_code == 422
    assert post(client, "login", username="owner", password=PASSWORD).status_code == 200
    assert stage() == "brand"
    post(client, "brand", brand="third")
    secret = client.get(ROOT + "factor/setup").json()["secret"]
    code = pyotp.TOTP(secret).now()
    codes = post(client, "factor", password=PASSWORD, code=code).json()["codes"]
    assert len(codes) == 8 and stage() == "ready"
    assert client.get(ROOT + "factor/setup").json() == {"enabled": True}
    post(client, "logout")
    post(client, "login", username="owner", password=PASSWORD)
    assert stage() == "code" and client.get(ROOT + "pages/orders").status_code == 401
    assert post(client, "login", code=code).status_code == 422  # already used
    assert post(client, "login", code=codes[0]).status_code == 200 and stage() == "brand"
    factor = User.objects.get(username="owner").factor
    assert secret not in factor.secret
    post(client, "logout")
    post(client, "login", username="owner", password=PASSWORD)
    assert post(client, "login", code=codes[0]).status_code == 422  # already used


def test_login_is_rate_limited(client, people):
    for _ in range(10):
        post(client, "login", username="owner", password="wrong")
    r = post(client, "login", username="owner", password=PASSWORD)
    assert r.status_code == 422 and "Please wait" in r.json()["error"]


def test_a_business_that_left_the_settings_is_not_offered(client, people, settings):
    settings.BRAND_SLUGS = ["gogully"]
    post(client, "login", username="owner", password=PASSWORD)
    s = client.get(ROOT + "session").json()
    assert s["stage"] == "ready" and [b["slug"] for b in s["brands"]] == ["gogully"]


def test_setup_steps_come_first(sign_in, people, settings):
    settings.REQUIRE_OWNER_2FA = True
    c = sign_in("Owner")
    assert c.get(ROOT + "session").json()["stage"] == "factor"
    assert c.get(ROOT + "pages/orders").status_code == 401
    assert c.get(ROOT + "factor/setup").status_code == 200
    assert sign_in("Operations").get(ROOT + "pages/orders").status_code == 200


def test_staff_lifecycle(sign_in, shop):
    c, staff = sign_in("Owner"), Client()
    issued = post(c, "staff", name="Ana", username="ana", role="Fulfilment").json()["password"]
    assert issued not in c.get(ROOT + "pages/team").content.decode()
    post(staff, "login", username="ana", password=issued)
    assert staff.get(ROOT + "session").json()["stage"] == "password"
    new = "another-Good-pass9"
    assert post(staff, "password", old=issued, new=new, again="x").status_code == 422
    assert post(staff, "password", old=issued, new=new, again=new).status_code == 200
    assert staff.get(ROOT + "pages/orders").status_code == 200
    m = User.objects.get(username="ana").memberships.get()
    assert act(c, "revoke", membership_id=m.pk).status_code == 200
    assert staff.get(ROOT + "session").json()["stage"] == "signed_out"
    assert post(c, "staff", name="X Y", username="xyz", role="Owner").status_code == 422


def test_saved_filters(sign_in, shop):
    c = sign_in("Owner")
    assert post(c, "views", name="Open", query="status=verify").status_code == 200
    view = c.get(ROOT + "pages/orders").json()["views"][0]
    assert view["query"] == "status=verify"
    post(c, "views", delete=view["id"])
    assert c.get(ROOT + "pages/orders").json()["views"] == []


def test_order_default_filter_uses_effective_search_filters(sign_in, shop):
    Order.objects.filter(pk=shop[1].pk).update(payment=Order.Payment.PENDING)
    Order.objects.filter(pk=shop[2].pk).update(payment=Order.Payment.FAILED)
    c = sign_in("Owner")

    assert c.get(ROOT + "pages/orders?q=+++").json()["page"]["total"] == 1
    assert c.get(ROOT + "pages/orders?status=unknown").json()["page"]["total"] == 1
    assert c.get(ROOT + "pages/orders?status=verify").json()["page"]["total"] == 2


def test_encoder_refuses_unlisted_records(people):
    with pytest.raises(TypeError):
        encode({"user": people["Owner"]}, OWNER)


def test_overview_counts_orders(sign_in, shop):
    with use_brand("gogully"):
        to_booked(shop[1])
        to_delivered(place())
    d = sign_in("Owner").get(ROOT + "pages/overview").json()["data"]
    assert (d["count"], d["units"], d["value"]) == (4, 4, 396000)
    assert {r["name"]: r["count"] for r in d["outcomes"] if r["count"]} == {
        "Sale · Delivered": 2, "Sale · In progress": 2
    }  # fmt: skip


def test_new_order_entry(sign_in, shop):
    c = sign_in("Operations")
    assert act(c, "new_order", **ENTRY).status_code == 200
    with use_brand("gogully"):
        o = Order.objects.get(created_at__year=2026, created_at__month=1)
        assert (o.total, o.due, o.balance, o.fulfilment) == (190000, 50000, 140000, "verify")
        assert o.customer.email == "asha@example.com"  # Found by phone number.
        assert o.invoice_number and stock() == 15
    for change, message in (
        ({"items": "bag"}, "at least one product"), ({"pin": ""}, "full delivery address"),
        ({"reference": ""}, "payment reference"), ({"discount": 1980}, "less than the total"),
        ({"day": "2999-01-01"}, "earlier date"), ({"purpose": "shoot"}, "free"),
        ({"handover": True, "reference": "UPI-2"}, "full payment"),
        ({"reference": "UPI-1"}, "already recorded"),
    ):  # fmt: skip
        r = act(c, "new_order", **{**ENTRY, **change})
        assert r.status_code == 422 and message in r.json()["error"], change


def test_react_names_match_the_server():
    """Every page and action has its React part, and no React part is unknown."""
    from django.conf import settings

    src = settings.BASE_DIR / "frontend" / "src"
    main = (src / "main.tsx").read_text("utf-8")
    listed = set(re.findall(r"""([\w-]+)"?: \w+\.[A-Z]""", main))
    assert listed == set(PAGES) | {"portfolio"}
    code = "".join(f.read_text("utf-8") for f in src.rglob("*.tsx"))
    used = set(re.findall(r'<Action(?:Button|Form)[^>]*? name="(\w+)"', code))
    used |= set(re.findall(r'useAction\("(\w+)"', code))
    used |= set(re.findall(r'form: "(\w+)"', code))
    assert used == set(ACTIONS)


def test_switching_business_keeps_open_requests_signed_in(sign_in):
    c = sign_in("Owner")
    early = Client()  # A page that was still loading when the owner switched.
    early.cookies["sessionid"] = c.cookies["sessionid"].value
    assert post(c, "brand", brand="second").status_code == 200
    assert early.get(ROOT + "pages/orders").status_code == 200


def test_new_products_get_their_code_automatically(sign_in):
    with use_brand("gogully"):
        product("bag")
    c = sign_in("Owner")
    entry = {
        "revision": 0, "previous_stock": 0, "name": "Mini Bag", "color": "Sand Beige",
        "price": 890, "original_price": 990, "stock": 4, "description": "d", "features": "f",
        "images": "/gogully/bag-0-0.jpg",
    }  # fmt: skip
    for name in ("Mini Bag", "Mini Bag", "बैग"):
        answer = act(c, "product", **entry | {"name": name, "color": entry["color"]})
        assert answer.json()["ok"], answer.json()
    with use_brand("gogully"):
        codes = list(Product.objects.values_list("slug", flat=True))
        assert codes == ["bag", "sand-beige-mini-bag", "sand-beige-mini-bag-2", "sand-beige"]
        assert stock("sand-beige-mini-bag") == 4
    # An edit keeps the code, so links and printed barcodes stay valid.
    changed = entry | {"slug": "sand-beige-mini-bag", "revision": 1, "previous_stock": 4}
    assert act(c, "product", **changed | {"name": "Tiny Bag"}).json()["ok"]
    assert not act(c, "product", **entry | {"revision": 1}).json().get("ok")
    with use_brand("gogully"):
        assert Product.objects.get(slug="sand-beige-mini-bag").name == "Tiny Bag"
        assert Product.objects.count() == 4
