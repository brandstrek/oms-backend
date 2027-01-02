"""Every dashboard button. One entry joins a form, a service and the roles that may use it."""

import hashlib
import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field

from django import forms
from django.db import IntegrityError

from apps.audit.models import IdempotencyKey
from apps.audit.services import record
from apps.catalog import services as catalog
from apps.catalog.models import Product
from apps.customers import services as customers
from apps.customers.models import Customer
from apps.finance import services as finance
from apps.finance.models import Expense
from apps.integrations.couriers import COURIERS, RULES, SERVICE_NAMES
from apps.inventory import services as inventory
from apps.inventory.models import Location
from apps.notifications.alerts import mark_read
from apps.orders import invitations
from apps.orders import services as orders
from apps.orders.models import Order
from apps.payments import services as payments
from apps.purchasing import services as purchasing
from apps.returns import services as returns
from apps.settlements import services as settlements
from apps.shipments import services as shipments
from core.actors import Actor
from core.errors import OmsError, check
from core.money import rupees
from core.tenancy import brand_atomic, require_brand

OWNER = {"Owner"}
DISPATCH = {"Owner", "Operations", "Fulfilment"}
RETURNS = {"Owner", "Operations", "Returns"}
ANYONE = DISPATCH | RETURNS
SELLERS = {"Owner", "Operations"}
PHONE = r"^[6-9][0-9]{9}$"


class Rupees(forms.IntegerField):
    """The user enters whole rupees. The service receives paise."""

    def clean(self, value):
        amount = super().clean(value)
        return None if amount is None else rupees(amount)


class Lines(forms.CharField):
    """Purchase lines, one per row: SKU, quantity, unit cost."""

    widget = forms.Textarea(attrs={"rows": 4, "placeholder": "messenger, 10, 400"})

    def clean(self, value):
        rows = []
        for n, row in enumerate(super().clean(value).splitlines(), 1):
            if not row.strip():
                continue
            m = re.fullmatch(r"\s*([a-z0-9-]{1,60})\s*,\s*(\d{1,5})\s*,\s*(\d{1,6})\s*", row)
            if not m or not int(m[2]) or not int(m[3]):
                raise forms.ValidationError(f"Row {n}: use product code, quantity, unit cost.")
            rows.append({"slug": m[1], "quantity": int(m[2]), "cost": rupees(int(m[3]))})
        return rows


class Basket(forms.CharField):
    """Order items as sku:quantity, separated by commas."""

    def clean(self, value):
        rows = []
        for part in super().clean(value).split(","):
            m = re.fullmatch(r"([a-z0-9-]{1,60}):([1-9][0-9]?)", part.strip())
            if not m:
                raise forms.ValidationError("Choose at least one product.")
            rows.append({"slug": m[1], "quantity": int(m[2])})
        return rows


class Images(forms.CharField):
    def clean(self, value):
        return [v.strip() for v in super().clean(value).splitlines() if v.strip()]


def text(low=2, high=180, **kw):
    return forms.CharField(min_length=low, max_length=high, **kw)


def whole(low=1, high=99_999, **kw):
    return forms.IntegerField(min_value=low, max_value=high, **kw)


def choice(values, **kw):
    return forms.ChoiceField(choices=[v if isinstance(v, tuple) else (v, v) for v in values], **kw)


def order_id():
    return forms.RegexField(r"^[a-f0-9]{48}$", widget=forms.HiddenInput)


def places():
    names = Location.objects.values_list("name", flat=True)
    return [(inventory.DOCK,) * 2, *((n, n) for n in names)]


def yes(**kw):
    return forms.BooleanField(required=False, **kw)


def flag():
    """A hidden yes/no value."""
    return forms.TypedChoiceField(choices=[("yes", "Yes"), ("no", "No")],
                                  coerce=lambda v: v == "yes")  # fmt: skip


SLUG = r"^[a-z0-9]+(?:-[a-z0-9]+)*$"
TAX = r"^[a-zA-Z0-9 -]{2,24}$"
GSTIN = r"^[0-9]{2}[A-Za-z]{5}[0-9]{4}[A-Za-z][0-9A-Za-z][Zz][0-9A-Za-z]$"
PLACE = r"^[A-Za-z0-9 -]{1,24}$"


@dataclass(frozen=True)
class Action:
    run: Callable[..., str]
    label: str
    roles: set[str]
    fields: dict[str, Callable[[], forms.Field]] = field(default_factory=dict)
    confirm: str = ""
    danger: bool = False
    push: str = ""

    def form(self, data=None, initial=None) -> forms.Form:
        members = {k: make() for k, make in self.fields.items()}
        return type("ActionForm", (forms.Form,), members)(data, initial=initial)


def _new_order(actor: Actor, **entry) -> str:
    keys = ("name", "phone", "email", "street", "city", "state", "pin", "notes")
    address = {k: entry.pop(k) for k in keys} | {"whatsapp": entry.pop("updates")}
    return orders.create(actor, address=address, **entry)


def _optional(high: int, **kw):
    return text(0, high, required=False, **kw)


def _return_choices():
    return choice(["Return", "Exchange"], label="Type")


def _all_products():
    return choice([(p.slug, str(p)) for p in Product.objects.all()], label="Product")


def _products():
    found = Product.objects.filter(archived=False, stock__available__gt=0)
    return choice([(p.slug, str(p)) for p in found], label="Product")


def _revoke(actor: Actor, membership_id: int) -> str:
    from apps.accounts.services import revoke_staff

    return revoke_staff(actor, brand=require_brand(), membership_id=membership_id)


def _bulk(actor: Actor, ids: str, operation: str, revision: int) -> str:
    return shipments.bulk(actor, ids=ids.split(","), operation=operation, revision=revision)


def _daily(actor: Actor) -> str:
    from apps.analytics.services import save_daily

    return save_daily(actor)


ACTIONS: dict[str, Action] = {
    # Orders
    "new_order": Action(_new_order, "Create order", SELLERS, {
        "purpose": lambda: choice(Order.Purpose.choices, label="Type"),
        "items": lambda: Basket(error_messages={"required": "Choose at least one product."}),
        "discount": lambda: Rupees(min_value=0, max_value=999_999, label="Discount ₹"),
        "paid": lambda: Rupees(min_value=0, max_value=9_999_999, label="Paid now ₹"),
        "method": lambda: choice(payments.METHODS, label="Paid by"),
        "reference": lambda: _optional(80, label="Payment reference"),
        "day": lambda: forms.DateField(label="Order date"),
        "handover": lambda: yes(label="Already handed over in person"),
        "name": lambda: text(2, 150, label="Customer name"),
        "phone": lambda: forms.RegexField(PHONE, label="Mobile (+91)"),
        "email": lambda: forms.EmailField(required=False, max_length=200),
        "street": lambda: _optional(150, label="House, street and area"),
        "city": lambda: _optional(150), "state": lambda: _optional(150),
        "pin": lambda: forms.RegexField(r"^[1-9][0-9]{5}$", required=False, label="PIN code"),
        "notes": lambda: _optional(300, label="Delivery notes"),
        "updates": lambda: yes(label="The customer agreed to SMS updates"),
    }, push="new_order"),
    "hand_over": Action(orders.hand_over, "Hand over in person", DISPATCH,
                        {"order_id": order_id}, "Did the customer receive the goods?",
                        push="deliver"),
    "verify": Action(orders.verify, "Move to shipping", DISPATCH, {"order_id": order_id},
                     push="verify"),
    "check_payment": Action(payments.check_payment, "Check payment", DISPATCH,
                            {"order_id": order_id}),
    "cancel": Action(orders.cancel, "Cancel order", DISPATCH, {
        "order_id": order_id, "reason": lambda: text(),
    }, "Cancel this order and release its stock?", True),
    "risk": Action(orders.review_risk, "Save review", OWNER, {
        "order_id": order_id, "note": lambda: text(label="Verification note"),
    }),
    "order_cost": Action(finance.set_order_cost, "Save cost", OWNER, {
        "order_id": order_id, "amount": lambda: Rupees(label="Other costs ₹", min_value=0,
                                                       max_value=9_999_999),
    }),
    "bulk": Action(_bulk, "Apply", DISPATCH, {
        "ids": lambda: forms.RegexField(r"^[a-f0-9]{48}(,[a-f0-9]{48}){0,24}$"),
        "operation": lambda: choice([("verify", "Move to shipping"),
                                     ("book", "Book recommended courier"),
                                     ("dispatch", "Hand over")]),
        "revision": lambda: whole(0),
    }, "Apply this step to every selected order?"),
    "invite": Action(invitations.invite, "Create private link", OWNER, {
        "slug": _products, "phone": lambda: forms.RegexField(PHONE, label="Customer mobile (+91)"),
    }),
    "revoke_invite": Action(invitations.revoke, "Withdraw", OWNER, {
        "invitation_id": lambda: text(36, 36, widget=forms.HiddenInput),
    }, "Withdraw this private link? The customer can no longer use it.", True),
    # Shipping
    "scan": Action(shipments.scan, "Check unit", DISPATCH, {
        "order_id": order_id, "code": lambda: text(1, 80, label="Barcode"),
    }),
    "scan_policy": Action(shipments.set_scan_policy, "Save", OWNER, {"required": flag}),
    "pickup": Action(shipments.schedule_pickup, "Schedule pickup", DISPATCH, {
        "order_id": order_id, "day": lambda: forms.DateField(label="Pickup date"),
    }),
    "book": Action(shipments.book, "Book shipment", DISPATCH, {
        "order_id": order_id, "revision": lambda: whole(0),
        "grams": lambda: whole(1, 30000, label="Weight (g)"),
        "length": lambda: whole(1, 200, label="Length (cm)"),
        "width": lambda: whole(1, 200, label="Width (cm)"),
        "height": lambda: whole(1, 200, label="Height (cm)"),
        "courier": lambda: text(1, 60),
    }, "Book this courier now? NimbusPost charges your wallet."),
    "cancel_booking": Action(shipments.cancel_booking, "Cancel booking", DISPATCH,
                             {"order_id": order_id},
                             "Cancel this courier booking? The order returns to packing.", True),
    "close_lost": Action(shipments.close_lost, "Close as lost", SELLERS, {
        "order_id": order_id, "note": lambda: text(label="What the courier said"),
    }),
    "sync_tracking": Action(shipments.sync_tracking, "Update tracking", DISPATCH),
    "nimbus_check": Action(shipments.check_connection, "Check connection", OWNER),
    "book_manual": Action(shipments.book_manual, "Save booking", DISPATCH, {
        "order_id": order_id,
        "courier": lambda: choice(COURIERS),
        "awb": lambda: forms.RegexField(r"^\s*[A-Za-z0-9-]{5,50}\s*$", label="AWB number"),
        "fee": lambda: Rupees(min_value=0, max_value=99_999, label="Courier fee ₹"),
        "days": lambda: whole(1, 60, label="Delivery days"),
        "grams": lambda: whole(1, 30000, label="Weight (g)"),
        "length": lambda: whole(1, 200, label="Length (cm)"),
        "width": lambda: whole(1, 200, label="Width (cm)"),
        "height": lambda: whole(1, 200, label="Height (cm)"),
    }),
    "dispatch": Action(shipments.dispatch, "Mark handed over", DISPATCH, {"order_id": order_id}),
    "out": Action(shipments.out_for_delivery, "Out for delivery", DISPATCH,
                  {"order_id": order_id}),
    "deliver": Action(shipments.deliver, "Mark delivered", DISPATCH, {"order_id": order_id},
                      "Mark this order as delivered?", push="deliver"),
    "ndr": Action(shipments.report_ndr, "Report failed attempt", DISPATCH, {
        "order_id": order_id,
        "reason": lambda: choice(["Customer unavailable", "Incorrect address", "Customer refused",
                                  "Payment unavailable", "Delivery delay", "Other"]),
        "note": lambda: text(0, required=False, label="Note"),
    }, push="ndr"),
    "retry": Action(shipments.retry, "Request reattempt", DISPATCH, {
        "order_id": order_id, "note": lambda: text(label="Delivery instructions"),
    }),
    "rto": Action(shipments.start_rto, "Return to origin", DISPATCH, {"order_id": order_id},
                  "Stop delivery attempts and return this parcel?", True),
    "courier_policy": Action(shipments.save_policy, "Save preferences", OWNER, {
        "revision": lambda: whole(0),
        "cod": lambda: choice(RULES, label="COD orders"),
        "prepaid": lambda: choice(RULES, label="Prepaid orders"),
        "enabled": lambda: forms.MultipleChoiceField(
            choices=[(n, n) for n in SERVICE_NAMES], widget=forms.CheckboxSelectMultiple,
            label="Allowed couriers"),
        "fee_limit": lambda: Rupees(min_value=0, max_value=99_999,
                                    label="Maximum fee ₹ (0 = unlimited)"),
        "override": lambda: yes(label="Staff may override the recommendation"),
    }),
    # Returns and payments
    "open_case": Action(returns.open_case, "Start return", RETURNS, {
        "order_id": order_id, "kind": _return_choices, "reason": lambda: text(),
    }, push="open_case"),
    "receive": Action(returns.receive, "Receive parcel", RETURNS, {
        "order_id": order_id,
        "restock": lambda: forms.TypedChoiceField(
            choices=[("yes", "Good · restock all"), ("no", "Damaged · do not restock")],
            coerce=lambda v: v == "yes", label="Condition"),
        "inspection": lambda: text(0, required=False, label="Inspection note"),
    }, "Confirm receipt and stock condition?", push="receive"),
    "refund": Action(payments.refund, "Record refund", OWNER, {
        "order_id": order_id, "method": lambda: choice(payments.METHODS, label="Sent by"),
        "reference": lambda: _optional(80, label="Refund reference"),
    }, "Did you send this refund to the customer?"),
    "reverse": Action(payments.reverse, "Reverse payment", OWNER, {
        "order_id": order_id, "reason": lambda: text(),
    }, "Reverse the payment, cancel the order and release its stock?", True),
    # Settlements
    "settle": Action(settlements.settle_one, "Record COD received", OWNER,
                     {"order_id": order_id}, "Did the courier pay the full amount?"),
    "statement": Action(settlements.import_statement, "Import statement", OWNER, {
        "text": lambda: forms.CharField(
            label="CSV: transfer_id,awb,amount", max_length=12_000,
            widget=forms.Textarea(attrs={"rows": 5, "placeholder": "PAY-001,AWB1234567890,890"})),
    }),
    # Catalogue
    "product": Action(catalog.save_product, "Save product", OWNER, {
        "revision": lambda: whole(0), "previous_stock": lambda: whole(0),
        # Empty for a new product: the application creates the code.
        "slug": lambda: forms.RegexField(SLUG, max_length=60, required=False,
                                         widget=forms.HiddenInput),
        "name": lambda: text(1, 80), "color": lambda: text(1, 80, label="Colour / variant"),
        "family": lambda: text(0, 80, required=False, label="Variant family"),
        "price": lambda: Rupees(min_value=1, max_value=999_999, label="Selling price ₹"),
        "original_price": lambda: Rupees(min_value=1, max_value=999_999, label="MRP ₹"),
        "stock": lambda: whole(0),
        "description": lambda: text(1, 3000, widget=forms.Textarea(attrs={"rows": 5})),
        "features": lambda: text(1, 3000, widget=forms.Textarea(attrs={"rows": 3})),
        "images": lambda: Images(label="Photos, one path per line. The first is the cover",
                                 widget=forms.Textarea(attrs={"rows": 4})),
    }),
    "archive": Action(catalog.archive, "Archive", OWNER, {
        "slug": lambda: text(1, 60), "revision": lambda: whole(), "archived": flag,
    }, "Change the visibility of this product?"),
    "coupon": Action(catalog.save_coupon, "Save coupon", OWNER, {
        "code": lambda: forms.RegexField(r"^[A-Za-z0-9_-]{3,32}$"),
        "percent": lambda: whole(0, 90, label="Percent (0 disables)"),
        "minimum": lambda: Rupees(min_value=0, max_value=999_999, label="Minimum spend ₹"),
    }),
    "moderate": Action(catalog.moderate, "Publish", OWNER,
                       {"review_id": lambda: whole(high=2**62), "approve": flag}),
    # Inventory
    "correct": Action(inventory.correct, "Apply correction", OWNER, {
        "slug": lambda: text(1, 60), "previous": lambda: whole(0),
        "delta": lambda: whole(-99_999, label="Change, for example -2"), "memo": lambda: text(),
    }),
    "write_off": Action(inventory.write_off, "Move to damaged", OWNER, {
        "slug": lambda: text(1, 60), "count": lambda: whole(), "memo": lambda: text(),
    }, "Move these units to damaged stock?"),
    "unit_cost": Action(inventory.save_unit_cost, "Save cost", OWNER, {
        "slug": lambda: text(1, 60),
        "amount": lambda: Rupees(min_value=0, max_value=999_999, label="Unit cost ₹"),
        "backfill": lambda: yes(label="Fill missing costs on old orders"),
    }),
    "location": Action(inventory.add_location, "Add bin", OWNER, {
        k: lambda: forms.RegexField(PLACE) for k in ("zone", "rack", "bin")
    }),
    "transfer": Action(inventory.transfer, "Move stock", OWNER, {
        "slug": _all_products,
        "source": lambda: choice(places(), label="From"),
        "target": lambda: choice(places(), label="To"), "count": lambda: whole(),
    }),
    # Purchasing
    "supplier": Action(purchasing.save_supplier, "Save supplier", OWNER, {
        "supplier_id": lambda: text(0, 64, required=False, widget=forms.HiddenInput),
        "name": lambda: text(2, 80), "contact": lambda: text(0, 80, required=False),
        "phone": lambda: forms.RegexField(r"^[0-9+ ()-]{6,25}$"),
        "email": lambda: forms.EmailField(required=False, max_length=200),
        "notes": lambda: text(0, 300, required=False),
    }),
    "supplier_active": Action(purchasing.set_supplier_active, "Archive", OWNER,
                              {"supplier_id": lambda: text(1, 64), "active": flag}),
    "po": Action(purchasing.create, "Create purchase order", OWNER, {
        "supplier_id": lambda: text(1, 64, label="Supplier"),
        "due": lambda: forms.DateField(label="Delivery date"),
        "lines": lambda: Lines(label="Items: product code, quantity, unit cost ₹"),
    }),
    "po_receive": Action(purchasing.receive, "Receive stock", OWNER, {
        "purchase_id": lambda: text(1, 64), "version": lambda: whole(),
        "slug": lambda: text(1, 60), "count": lambda: whole(label="Units"),
    }),
    "po_pay": Action(purchasing.pay, "Record payment", OWNER, {
        "purchase_id": lambda: text(1, 64), "version": lambda: whole(),
        "amount": lambda: Rupees(min_value=1, max_value=99_999_999, label="Amount ₹"),
        "memo": lambda: text(label="Reference"),
        "day": lambda: forms.DateField(label="Paid on"),
    }),
    "po_reverse": Action(purchasing.reverse_payment, "Reverse", OWNER, {
        "payment_id": lambda: whole(high=2**62), "memo": lambda: text(label="Reason"),
    }, "Add a reversal entry for this payment?", True),
    "po_cancel": Action(purchasing.cancel, "Cancel purchase", OWNER,
                        {"purchase_id": lambda: text(1, 64), "version": lambda: whole()},
                        "Cancel this purchase order?", True),
    # Customers and carts
    "customer": Action(customers.save_profile, "Save profile", OWNER, {
        "customer_id": lambda: whole(high=2**62), "tag": lambda: choice(Customer.Tag.values),
        "notes": lambda: text(0, 1000, required=False),
    }),
    "remind": Action(customers.send_reminders, "Send reminders", OWNER),
    # Finance and settings
    "expense": Action(finance.add_expense, "Save expense", OWNER, {
        "spent": lambda: forms.DateField(label="Date"),
        "category": lambda: choice(Expense.Category.values), "memo": lambda: text(2, 200),
        "amount": lambda: Rupees(min_value=1, max_value=99_999_999, label="Amount ₹"),
    }),
    "void_expense": Action(finance.void_expense, "Void", OWNER,
                           {"expense_id": lambda: text(1, 64)}, "Void this expense?", True),
    "capital": Action(finance.add_capital, "Save entry", OWNER, {
        "direction": lambda: choice([("in", "Money put in"), ("out", "Money taken out")],
                                    label="Type"),
        "day": lambda: forms.DateField(label="Date"),
        "amount": lambda: Rupees(min_value=1, max_value=99_999_999, label="Amount ₹"),
        "memo": lambda: text(2, 200),
    }),
    "void_capital": Action(finance.void_capital, "Void", OWNER,
                           {"capital_id": lambda: text(1, 64)}, "Void this entry?", True),
    "tax": Action(finance.save_tax, "Save tax settings", OWNER, {
        "rate": lambda: forms.DecimalField(min_value=0, max_value=100, decimal_places=2,
                                           label="Rate %"),
        "state": lambda: forms.RegexField(TAX, label="Seller state"),
        "hsn": lambda: forms.RegexField(r"^[0-9]{4,8}$", required=False, label="HSN code"),
        "registration": lambda: forms.RegexField(GSTIN, required=False, label="GSTIN"),
        "legal_name": lambda: _optional(120, label="Legal name on invoices"),
        "address": lambda: _optional(300, label="Business address on invoices"),
    }),
    "rules": Action(finance.save_rules, "Update rules", OWNER, {
        "days": lambda: whole(1, 365, label="Demand window (days)"),
        "lead": lambda: whole(1, 365, label="Lead time (days)"),
        "buffer": lambda: whole(1, 365, label="Safety days"),
        "high": lambda: Rupees(min_value=1, max_value=999_999, label="High COD from ₹"),
    }),
    "daily": Action(_daily, "Save interim report", OWNER),
    "read_alerts": Action(mark_read, "Mark all read", ANYONE),
    "revoke": Action(_revoke, "Revoke access", OWNER,
                     {"membership_id": lambda: whole(high=2**62)},
                     "Revoke access and end every session of this person?", True),
}  # fmt: skip


def perform(actor: Actor, name: str, data, key: str) -> str:
    """Validate and run one action.

    The same key and entry return the first result. The same key with a different entry is
    refused, so a new entry can never be answered with an old result.
    """
    action = ACTIONS.get(name)
    if action is None:
        raise OmsError("Unknown operation.")
    check(actor.role in action.roles, "Your role cannot do this.")
    form = action.form(data)
    if not form.is_valid():
        name_, errors = next(iter(form.errors.items()))
        label = form.fields[name_].label or name_.replace("_", " ").capitalize()
        raise OmsError(f"{label}: {errors[0]}")
    check(re.fullmatch(r"[a-f0-9-]{36}", key), "Reload the page and try again.")
    token = f"{actor.id}:{key}"
    entry = json.dumps([name, form.cleaned_data], sort_keys=True, default=str)
    digest = hashlib.sha256(entry.encode()).hexdigest()
    old = IdempotencyKey.objects.filter(pk=token).first()
    if old is None:
        try:
            with brand_atomic():
                saved = IdempotencyKey.objects.create(
                    key=token, action=name, actor_id=actor.id, message="", digest=digest
                )
                message = action.run(actor, **form.cleaned_data)
                if message.startswith("Rejected"):
                    saved.delete()  # A rejected scan changed nothing. The form stays usable.
                else:
                    saved.message = message[:300]
                    saved.save(update_fields=["message"])
                if name != "read_alerts":
                    record(actor, action.label, message)
                if action.push:
                    from core.tasks import announce

                    brand = require_brand()
                    orders.on_commit(lambda: announce(brand, action.push))
                return message
        except IntegrityError:
            old = IdempotencyKey.objects.filter(pk=token).first()
            if old is None:
                raise
    check(old.digest == digest, "This form was already used. Reload the page for a new entry.")
    return old.message
