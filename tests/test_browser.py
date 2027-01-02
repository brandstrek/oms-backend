"""The React dashboard in a real browser. Run `npm run build` in frontend/ first."""

import os
import re
import uuid
from datetime import timedelta

import pytest
from django.utils import timezone
from playwright.sync_api import Error, expect, sync_playwright

from apps.audit.models import Activity
from apps.catalog.models import Coupon, Review
from apps.customers.models import CheckoutDraft
from apps.dashboard.actions import perform
from apps.dashboard.pages import PAGES
from apps.orders import services as orders
from apps.orders.models import Order
from apps.returns import services as returns
from apps.shipments import services as shipments
from core.tenancy import use_brand

from .conftest import OWNER, PASSWORD, place, product, reserve, stock
from .test_orders import to_booked, to_delivered, to_shipped

pytestmark = [
    pytest.mark.browser,
    pytest.mark.django_db(databases="__all__", transaction=True, serialized_rollback=False),
]
SIZES = {"desktop": (1440, 900), "tablet": (820, 1100), "mobile": (390, 844)}
# Playwright runs an event loop in this thread. The ORM calls here stay synchronous.
os.environ["DJANGO_ALLOW_ASYNC_UNSAFE"] = "true"


@pytest.fixture(scope="module")
def chrome():
    with sync_playwright() as pw:
        try:
            b = pw.chromium.launch(channel="chrome")
        except Error:
            b = pw.chromium.launch()
        yield b
        b.close()


@pytest.fixture
def visit(chrome, live_server, people):
    contexts, problems = [], []

    def run(role, size="desktop"):
        w, h = SIZES[size]
        c = chrome.new_context(
            viewport={"width": w, "height": h}, base_url=live_server.url,
            is_mobile=w < 900, has_touch=w < 900,
        )  # fmt: skip
        contexts.append(c)
        c.set_default_timeout(8000)
        p = c.new_page()
        p.on("pageerror", lambda e: problems.append(str(e)))
        p.on("console", lambda m: problems.append(m.text) if m.type == "error" else None)
        p.goto("/app/")
        p.get_by_label("Username").fill(role.lower())
        p.get_by_label("Password").fill(PASSWORD)
        p.get_by_role("button", name="Sign in").click()
        if role == "Owner":
            p.get_by_role("button", name="Gogully").click()
        expect(p.locator("#content h1")).to_be_visible()
        return p

    run.problems = problems  # type: ignore[attr-defined]
    yield run
    for c in contexts:
        c.close()
    assert not problems


@pytest.fixture
def order(transactional_db):
    with use_brand("gogully"):
        product("bag", stock=5)
        return place()


@pytest.fixture
def busy(transactional_db):
    """One record of every kind, so each page shows its rows and buttons."""

    def run(name, /, **data):
        perform(OWNER, name, data, str(uuid.uuid4()))

    today = timezone.localdate()
    with use_brand("gogully"):
        product("bag", stock=40)
        mini = product("mini", stock=0, cost=None)
        place()
        packing, booked, failed, moving = place(), place(), place(), place()
        orders.verify(OWNER, order_id=packing.id)
        to_booked(booked)
        shipments.schedule_pickup(OWNER, order_id=booked.id, day=today + timedelta(days=1))
        to_booked(failed)
        shipments.dispatch(OWNER, order_id=failed.id)
        shipments.report_ndr(OWNER, order_id=failed.id, reason="Customer unavailable")
        to_shipped(moving)
        for reason in ("Too small", "Damaged"):
            done = to_delivered(place())
            returns.open_case(OWNER, order_id=done.id, kind="Return", reason=reason)
        returns.receive(OWNER, order_id=done.id, restock=True)
        to_delivered(place())
        orders.cancel(OWNER, order_id=place().id)
        run("supplier", name="Acme", phone="9876543210")
        from apps.purchasing.models import PurchaseOrder, Supplier

        s = Supplier.objects.get()
        run("po", supplier_id=s.id, due=str(today), lines="bag, 4, 300")
        po = PurchaseOrder.objects.get()
        run(
            "po_pay",
            purchase_id=po.id,
            version=po.version,
            amount="100",
            memo="UPI 1",
            day=str(today),
        )
        run("expense", spent=str(today), category="Rent", memo="Shop", amount="500")
        run("location", zone="A", rack="1", bin="1")
        run("daily")
        run("capital", direction="in", day=str(today), amount="9000", memo="Start")
        CheckoutDraft.objects.create(
            id=uuid.uuid4(), items=[{"slug": "bag", "quantity": 1}], total=99000,
            consent=True, updated_at=timezone.now(),
        )  # fmt: skip
        Coupon.objects.create(code="SAVE", percent=5)
        Review.objects.create(product=mini, email="a@b.in", name="Ana", stars=4, body="Good")


def panel(p):
    return p.get_by_role("dialog").first


def confirm(p, name):
    """Press the button of the dialog on top."""
    p.get_by_role("dialog").last.get_by_role("button", name=name, exact=True).click()


@pytest.mark.parametrize("role", ["Owner", "Operations", "Fulfilment", "Returns"])
def test_every_page_fits(visit, busy, role):
    """Each page loads without errors and never scrolls sideways, at every size."""
    p = visit(role)
    wide = "document.documentElement.scrollWidth > document.documentElement.clientWidth"
    pages = [k for k, page in PAGES.items() if role in page.roles]
    for name in [*pages, *(["portfolio", "products?new=1"] if role == "Owner" else [])]:
        # Move inside the app, as a link does.
        p.evaluate(
            "u => { history.pushState({}, '', u); dispatchEvent(new PopStateEvent('popstate')); }",
            f"/app/{name}",
        )
        p.wait_for_function(
            """() => document.querySelector("#content h1") && !document
                .querySelector("#content [aria-busy=true], #content [aria-label=Loading]")"""
        )
        assert not p.locator("#content [role=alert]").count(), name
        for size, (w, h) in SIZES.items():
            p.set_viewport_size({"width": w, "height": h})
            assert not p.evaluate(wide), (name, size)
        assert not visit.problems, (name, visit.problems)


def test_order_lifecycle(visit, order):
    staff = visit("Fulfilment")
    staff.goto("/app/orders")
    staff.get_by_role("button", name=order.reference).first.click()
    panel(staff).get_by_role("button", name="Move to shipping").click()
    expect(panel(staff)).to_contain_text("Next: Pack and book")
    staff.goto("/app/packing")
    code = staff.get_by_label("Barcode")
    code.fill("wrong")
    code.press("Enter")
    expect(staff.locator("#content [role=alert]")).to_contain_text("Rejected")
    code.fill("bag")
    code.press("Enter")
    expect(staff.locator("#content")).to_contain_text("Pack complete")
    staff.get_by_role("button", name="Choose courier").click()
    booking = panel(staff)
    expect(booking).to_contain_text("NimbusPost is not connected yet")
    booking.get_by_label("Courier", exact=False).first.select_option("DTDC")
    booking.get_by_label("AWB number").fill("D100200300")
    booking.get_by_label("Courier fee").fill("74")
    booking.get_by_label("Delivery days").fill("3")
    booking.get_by_role("button", name="Save booking").click()
    panel(staff).get_by_role("button", name="Mark handed over").click()
    panel(staff).get_by_role("button", name="Mark delivered").click()
    confirm(staff, "Mark delivered")
    expect(panel(staff)).to_contain_text("Waiting for the courier to transfer")
    assert "Fee" not in panel(staff).inner_text()

    owner = visit("Owner")
    owner.goto("/app/finance")
    owner.get_by_label("CSV: transfer_id").fill("PAY-001,D100200300,890")
    owner.get_by_role("button", name="Import statement").click()
    expect(owner.get_by_role("table", name="Settlements")).to_contain_text("Settled")
    with use_brand("gogully"):
        assert Order.objects.get(pk=order.pk).completed and stock() == 4


def test_new_order_shows_on_the_overview(visit, order):
    p = visit("Owner", "mobile")
    p.goto("/app/new-order")
    p.get_by_label("Quantity of").first.fill("2")
    expect(p.locator("#content")).to_contain_text("Items total ₹1,980")
    p.get_by_label("Already handed over in person").check()
    p.get_by_label("Discount").fill("80")
    p.get_by_label("Paid now").fill("1900")
    p.get_by_label("Payment reference").fill("UPI-77")
    p.get_by_label("Customer name").fill("Asha Nair")
    p.get_by_label("Mobile").fill("9876543210")
    p.get_by_role("button", name="Create order").click()
    expect(p.locator("[popover=manual] [role=status]")).to_contain_text("handed over")
    with use_brand("gogully"):
        assert Order.objects.count() == 2 and stock() == 2
    p.goto("/app/overview")
    cards = p.locator("#content dl").first
    expect(cards).to_contain_text("Confirmed sales revenue₹1,900")
    p.get_by_role("button", name="Show as table: Order status").click()
    expect(p.get_by_role("row", name="Sale · Delivered")).to_contain_text("1 · 50%")


def test_overview_charts_show_exact_values(visit, busy):
    p = visit("Owner")
    p.goto("/app/overview")
    batches = p.locator("figure", has_text="Manufacturing batches")
    expect(batches.get_by_role("img")).to_have_attribute("aria-label", re.compile("Paid ₹100"))
    batches.get_by_text(re.compile("^PO-")).hover()
    expect(batches).to_contain_text("Acme")
    profit = p.locator("figure", has_text="From sales to profit")
    expect(profit.get_by_role("img")).to_have_attribute("aria-label", re.compile("Net profit: "))
    expect(p.get_by_role("link", name=re.compile("Ready to ship"))).not_to_have_count(0)
    stock_chart = p.locator("figure", has_text="Stock in, out and left")
    stock_chart.get_by_role("button").click()
    expect(stock_chart.get_by_role("table")).to_contain_text("Black Messenger")
    p.get_by_role("group", name="Period").get_by_role("button", name="7 days").click()
    expect(p).to_have_url(re.compile("from="))


def test_offline_blocks_writes_then_retry_runs_once(visit, order):
    p = visit("Operations", "mobile")
    p.goto(f"/app/orders?order={order.id}")
    verify = panel(p).get_by_role("button", name="Move to shipping")
    expect(verify).to_be_visible()
    p.context.set_offline(True)
    verify.click()
    expect(p.get_by_text("You are offline. Nothing was sent.").first).to_be_visible()
    p.context.set_offline(False)
    verify.click()
    expect(panel(p)).to_contain_text("Next: Pack and book")
    with use_brand("gogully"):
        assert Activity.objects.filter(operation="Move to shipping").count() == 1


def test_mobile_menu_and_bulk_selection(visit, order):
    p = visit("Operations", "mobile")
    p.get_by_role("button", name="More").click()
    menu = p.get_by_role("dialog", name="All pages")
    menu.get_by_role("button", name="Shipping", exact=True).click()
    menu.get_by_role("link", name="Shipping", exact=True).click()
    expect(p.locator("h1")).to_have_text("Shipping")
    p.goto("/app/orders")
    p.get_by_label(f"Select {order.reference}").locator("visible=true").check()
    expect(p.get_by_text("1 order selected")).to_be_visible()
    p.get_by_role("button", name="Apply").click()
    confirm(p, "Apply to 1")
    expect(p.get_by_role("list", name="Orders")).to_contain_text("Packing")


def test_owner_forms(visit, order):
    p = visit("Owner")
    p.get_by_role("button", name="Create", exact=True).click()
    p.get_by_role("menuitem", name="Expense").click()
    box = panel(p)
    box.get_by_label("Memo").fill("Shop rent")
    box.get_by_label("Amount").fill("1500")
    box.get_by_role("button", name="Save expense").click()
    expect(p.get_by_role("dialog")).to_have_count(0)
    p.goto("/app/expenses")
    expect(p.get_by_role("table", name="Expenses")).to_contain_text("₹1,500")
    p.goto("/app/products?edit=bag")
    p.get_by_label("Selling price").fill("1090")
    p.get_by_label("MRP").fill("1290")
    p.get_by_role("button", name="Save product").click()
    expect(p.locator("[popover=manual] [role=status]")).to_be_visible()
    p.goto("/app/products")
    expect(p.get_by_role("table", name="Products")).to_contain_text("₹1,090")
    p.goto("/app/suppliers")
    p.get_by_role("button", name="Add supplier").click()
    panel(p).get_by_label("Name").fill("Acme")
    panel(p).get_by_label("Phone").fill("9876543210")
    panel(p).get_by_role("button", name="Add supplier").click()
    expect(p.get_by_role("table", name="Suppliers")).to_contain_text("Acme")
    p.goto("/app/purchases?new=1")
    panel(p).get_by_label("Quantity 1").fill("3")
    panel(p).get_by_label("Unit cost 1").fill("350")
    panel(p).get_by_label("Delivery date").fill("2027-02-01")
    panel(p).get_by_role("button", name="Create purchase order").click()
    expect(p.locator("#content")).to_contain_text("0 / 3 received")


def test_search_theme_and_business_switch(visit, order):
    p = visit("Owner")
    p.keyboard.press("Control+k")
    p.get_by_role("combobox").fill("margins")
    p.keyboard.press("Enter")
    expect(p.locator("h1")).to_have_text("Product margins")
    p.get_by_role("button", name="Change theme").click()
    p.get_by_role("menuitemradio", name="Dark").click()
    expect(p.locator("html")).to_have_class("dark")
    p.goto("/app/orders?q=" + order.reference)
    expect(p.get_by_role("table", name="Orders")).to_contain_text(order.reference)
    p.get_by_role("button", name="Business: Gogully").click()
    p.get_by_role("menuitemradio", name="Second").click()
    expect(p.get_by_role("button", name="Business: Second")).to_be_visible()
    p.goto("/app/orders")
    expect(p.locator("#content")).to_contain_text("No orders match this view")


def test_staff_password_and_two_factor(visit, order):
    p = visit("Owner")
    p.goto("/app/team")
    p.get_by_role("button", name="Add staff").click()
    panel(p).get_by_label("Name", exact=False).first.fill("Ana")
    panel(p).get_by_label("Username").fill("ana")
    panel(p).get_by_role("button", name="Create account").click()
    issued = panel(p).locator("dd").nth(1).inner_text()
    panel(p).get_by_role("button", name="I copied them").click()
    import pyotp

    p.goto("/app/security")
    secret = p.locator("code").inner_text()
    box = p.get_by_role("region", name="Two-factor authentication")
    box.get_by_label("Password").fill(PASSWORD)
    box.get_by_label("Authenticator code").fill(pyotp.TOTP(secret).now())
    box.get_by_role("button", name="Turn on").click()
    expect(box.locator("li")).to_have_count(8)
    code = box.locator("li").first.inner_text()
    box.get_by_role("button", name="I saved the codes").click()
    p.get_by_role("button", name="Account menu").click()
    p.get_by_role("menuitem", name="Sign out").click()
    p.get_by_label("Username").fill("owner")
    p.get_by_label("Password").fill(PASSWORD)
    p.get_by_role("button", name="Sign in").click()
    p.get_by_label("Code").fill(code)
    p.get_by_role("button", name="Continue").click()
    expect(p.get_by_role("heading", name="Choose a business")).to_be_visible()
    p.get_by_role("button", name="Sign out").click()
    p.get_by_label("Username").fill("ana")
    p.get_by_label("Password").fill(issued)
    p.get_by_role("button", name="Sign in").click()
    p.get_by_label("Current password").fill(issued)
    p.get_by_label("New password", exact=False).first.fill("another-Good-pass9")
    p.get_by_label("New password again").fill("another-Good-pass9")
    p.get_by_role("button", name="Change password").click()
    expect(p.locator("#content h1")).to_be_visible()


def test_unpaid_website_order_does_not_look_paid(visit, transactional_db):
    with use_brand("gogully"):
        product("bag", stock=5)
        waiting = reserve(partial=False)
    p = visit("Owner")
    p.goto("/app/orders")
    expect(p.locator("#content")).to_contain_text("No orders match this view")
    p.get_by_role("button", name="Not paid").click()
    row = p.get_by_role("row").filter(has_text=waiting.reference)
    expect(row).to_contain_text("Not paid")
    expect(row).not_to_contain_text("In full")
    row.get_by_role("button", name=waiting.reference).first.click()
    expect(panel(p)).to_contain_text("Not paid yet")


def test_paid_order_moves_to_shipping_from_the_list(visit, order):
    p = visit("Fulfilment")
    p.goto("/app/orders")
    p.get_by_role("button", name=order.reference).first.click()
    expect(panel(p)).to_contain_text("Payment verified. ₹100 received. The courier collects ₹890.")
    p.goto("/app/orders")
    row = p.get_by_role("row").filter(has_text=order.reference)
    row.get_by_role("button", name="Move to shipping").click()
    expect(row.get_by_role("button", name="Move to shipping")).to_have_count(0)
    p.goto("/app/shipping")
    expect(p.get_by_role("row").filter(has_text=order.reference)).to_contain_text("Packing")
