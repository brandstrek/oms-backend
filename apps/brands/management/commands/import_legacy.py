"""Copy one brand from the Next.js OMS. The source is opened read-only."""

import json
import re
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import psycopg
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Sum
from psycopg.rows import dict_row

from apps.accounts.hashers import LegacyKeyHasher
from apps.accounts.models import User
from apps.audit.models import Activity, WorkEvent
from apps.brands.models import Brand, Membership
from apps.catalog.models import Coupon, Product, Review
from apps.catalog.services import _webp, store_webp
from apps.customers.models import CheckoutDraft, Customer
from apps.finance.models import DailyReport, Expense, Policy
from apps.inventory.models import BinBalance, Location, Movement, StockItem
from apps.notifications.models import Message
from apps.orders.models import Order, OrderEvent, OrderLine
from apps.payments.models import PaymentEntry
from apps.purchasing.models import PurchaseLine, PurchaseOrder, Supplier, SupplierPayment
from apps.returns.models import ReturnCase
from apps.settlements.models import Remittance
from apps.shipments.models import CourierPolicy, DeliveryAttempt, PackSession, Shipment
from core.money import rupees
from core.tenancy import brand_atomic, use_brand

F, P, R, S = Order.Fulfilment, Order.Payment, Order.Returns, Order.Settlement
TABLES = [
    "catalogue",
    "stock",
    "media",
    "coupons",
    "orders",
    "reviews",
    "employees",
    "activity",
    "courier_settings",
    "purchase_costs",
    "remittances",
    "suppliers",
    "purchases",
    "vendor_payments",
    "movements",
    "expenses",
    "contacts",
    "console_data",
    "factors",
    "snapshots",
    "push_devices",
]
KNOWN = {"slug", "old", "name", "color", "originalPrice", "price", "description", "images",
         "features", "stock", "archived", "revision"}  # fmt: skip


def when(ms) -> datetime:
    return datetime.fromtimestamp(int(ms) / 1000, UTC)


def read_source(source: str, schema: str) -> dict[str, list[dict]]:
    if re.match(r"postgres(ql)?://", source):
        if not re.fullmatch(r"[a-z_]+", schema):
            raise CommandError("Invalid schema name.")
        with psycopg.connect(source, row_factory=dict_row) as c:
            c.read_only = True
            c.isolation_level = psycopg.IsolationLevel.REPEATABLE_READ
            return {t: c.execute(f'SELECT * FROM "{schema}".{t}').fetchall() for t in TABLES}
    path = Path(source).resolve()
    if not path.is_file():
        raise CommandError("Source file not found.")
    db = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    try:
        db.execute("BEGIN")
        return {
            t: [dict(r) for r in db.execute(f"SELECT rowid AS _row, * FROM {t} ORDER BY rowid")]
            for t in TABLES
        }
    finally:
        db.close()


class DryRunDone(Exception):
    pass


class Command(BaseCommand):
    help = "Import one legacy brand into an empty brand database, then verify it."

    def add_arguments(self, parser):
        parser.add_argument("brand", choices=settings.BRAND_SLUGS)
        parser.add_argument("source", help="PostgreSQL URL or SQLite path. Use a copy")
        parser.add_argument("--schema", default="gogully")
        parser.add_argument("--dry-run", action="store_true", help="Verify, then roll back")

    def handle(self, *args, brand, source, schema, dry_run, **options):
        self.data = read_source(source, schema)
        if any(o["mode"] != "live" for o in self.data["orders"]):
            raise CommandError("The source contains demo or test orders. Import real data only.")
        self.brand = brand
        try:
            with use_brand(brand):
                if Product.objects.exists() or Order.objects.exists():
                    raise CommandError("Import needs an empty brand database.")
                # Both databases commit together only when every check passes. The control
                # rows are keyed by legacy ID, so a retry after a partial commit is safe.
                with transaction.atomic(using="default"), brand_atomic():
                    self.load()
                    report = self.verify()
                    if dry_run:
                        raise DryRunDone
        except DryRunDone:
            self.stdout.write("Dry run: rolled back.")
        self.stdout.write(json.dumps(report, indent=2))

    def bucket(self, name) -> list[tuple[str, Any, int]]:
        return [
            (r["token"], json.loads(r["payload"]), r["created"])
            for r in self.data["console_data"] if r["bucket"] == name
        ]  # fmt: skip

    def load(self):
        self.catalogue()
        self.purchasing()
        self.settings()
        self.orders()
        self.ledgers()
        self.staff()

    def catalogue(self):
        import io

        from PIL import Image

        for m in self.data["media"]:
            content = bytes(m["image"])
            thumb = _webp(Image.open(io.BytesIO(content)), 240)
            if store_webp(content, thumb, when(m["created"])) != m["id"]:
                raise CommandError(f"Photo {m['id']} does not match its checksum.")
        stock = {s["slug"]: s["qty"] for s in self.data["stock"]}
        costs = {c["slug"]: rupees(c["amount"]) for c in self.data["purchase_costs"]}
        self.products = {}
        order = (
            "_row" if self.data["catalogue"] and "_row" in self.data["catalogue"][0] else "rowid"
        )
        for r in sorted(self.data["catalogue"], key=lambda r: r[order]):
            c = json.loads(r["content"])
            p = Product.objects.create(
                slug=r["slug"], legacy_slug=c.get("old", ""), family=c["name"], name=c["name"],
                color=c["color"], price=rupees(c["price"]),
                original_price=rupees(c["originalPrice"]), description=c["description"],
                features=c.get("features", ""), images=c["images"], archived=bool(r["archived"]),
                revision=r["revision"], extra={k: v for k, v in c.items() if k not in KNOWN},
            )  # fmt: skip
            self.products[p.slug] = p
            StockItem.objects.create(
                product=p, available=stock[p.slug], unit_cost=costs.get(p.slug)
            )
        for c in self.data["coupons"]:
            Coupon.objects.create(
                code=c["code"], percent=c["percent"], minimum=rupees(c["minimum"])
            )
        for r in self.data["reviews"]:
            Review.objects.create(
                product=self.products[r["slug"]], email=r["email"], name=r["name"],
                stars=r["stars"], body=r["body"], approved=bool(r["approved"]),
            )  # fmt: skip

    def purchasing(self):
        for s in self.data["suppliers"]:
            Supplier.objects.create(
                id=s["id"], name=s["name"], contact=s["contact"], email=s["email"],
                phone=s["phone"], notes=s["notes"], active=bool(s["active"]),
                created_at=when(s["created"]),
            )  # fmt: skip
        for p in self.data["purchases"]:
            po = PurchaseOrder.objects.create(
                id=p["id"], supplier_id=p["supplier"], due=p["due"], phase=p["phase"],
                version=p["version"], created_at=when(p["created"]),
            )  # fmt: skip
            for x in json.loads(p["lines"]):
                PurchaseLine.objects.create(
                    purchase=po, product=self.products[x["slug"]], quantity=x["quantity"],
                    received=x["received"], unit_cost=rupees(x["cost"]),
                )  # fmt: skip
        for p in self.data["vendor_payments"]:
            SupplierPayment.objects.create(
                legacy_id=p["id"], purchase_id=p["purchase"], amount=rupees(p["amount"]),
                memo=p["memo"], created_at=when(p["created"]),
            )  # fmt: skip

    def settings(self):
        values = {k: v for k, v, _ in self.bucket("settings")}
        rules, tax = values.get("rules", {}), values.get("gst", {})
        Policy.objects.create(
            tax_rate=str(tax.get("rate", 18)), tax_state=tax.get("state", "Kerala"),
            tax_hsn=tax.get("hsn", ""), tax_registration=tax.get("registration", ""),
            forecast_days=rules.get("days", 30), lead_days=rules.get("lead", 7),
            buffer_days=rules.get("buffer", 5), high_cod=rupees(rules.get("high", 2500)),
        )  # fmt: skip
        for c in self.data["courier_settings"]:
            d = json.loads(c["content"])
            CourierPolicy.objects.create(
                revision=c["revision"], cod=d["cod"], prepaid=d["prepaid"], enabled=d["enabled"],
                override=d["override"], fee_limit=rupees(d["limit"]),
                require_scan=values.get("strict", False),
            )  # fmt: skip
        if not self.data["courier_settings"] and values.get("strict"):
            from apps.integrations.couriers import SERVICE_NAMES

            CourierPolicy.objects.create(enabled=SERVICE_NAMES, require_scan=True)
        places = {}
        for name in values.get("bins", []):
            if name != "Receiving":
                places[name] = Location.objects.create(name=name)
        for slug, bins, _ in self.bucket("bins"):
            for name, n in bins.items():
                BinBalance.objects.create(
                    stock=StockItem.objects.get(product__slug=slug), location=places[name],
                    quantity=n,
                )  # fmt: skip

    def orders(self):
        contacts = {c["email"].lower(): c for c in self.data["contacts"]}
        held = {r["awb"] for r in self.data["remittances"] if r["outcome"] == "Amount mismatch"}
        risk = {k: v for k, v, _ in self.bucket("risk")}
        links = {}
        # Oldest first, so the customer record keeps the most recent contact details.
        for o in sorted(self.data["orders"], key=lambda o: int(o["created"])):
            d = json.loads(o["details"])
            a, f, case = d["address"], d.get("fulfilment"), d.get("aftercare")
            email, created = a["email"].lower(), when(o["created"])
            meta = contacts.get(email, {})
            customer, _ = Customer.objects.update_or_create(
                email=email,
                defaults={"name": a["name"], "phone": a["phone"], "city": a["city"],
                          "tag": meta.get("tag", "Standard"), "notes": meta.get("notes", "")},
            )  # fmt: skip
            state, pay = self.states(o, d)
            returns = R.NONE
            if case:
                returns = next(r for r in R if r.label == case["state"])
            cod = d["total"] - d["due"]
            settlement = S.NONE
            if state == F.DELIVERED and cod:
                settlement = (
                    S.SETTLED if d.get("settlement") else
                    S.MISMATCH if o["awb"] in held else S.PENDING
                )  # fmt: skip
            order = Order.objects.create(
                id=o["id"], request=o["request"], fulfilment=state, payment=pay,
                returns=returns, settlement=settlement, customer=customer, address=a,
                coupon=d.get("coupon", ""), discount=rupees(d["discount"]),
                total=rupees(d["total"]), due=rupees(d["due"]),
                other_cost=rupees(d.get("cost", 0)),
                invoice_number=d.get("invoice") or "GG-" + o["id"][-12:].upper(),
                tax={**d["tax"], "rate": str(d["tax"]["rate"])} if d.get("tax") else None,
                risk_note=risk.get(o["id"], ""), legacy={"status": o["status"], "details": d,
                "provider": o["provider"], "payment": o["payment"]}, created_at=created,
                verified_at=when(f["verified"]) if f else None,
                delivered_at=when(d["deliveredAt"]) if d.get("deliveredAt") else None,
                settled_at=when(d["settlement"]) if d.get("settlement") else None,
            )  # fmt: skip
            costs = {c["slug"]: rupees(c["amount"]) for c in d.get("costs") or []}
            for x in d["items"]:
                OrderLine.objects.create(
                    order=order, product=self.products[x["slug"]], title=x["title"],
                    quantity=x["quantity"], price=rupees(x["price"]),
                    unit_cost=costs.get(x["slug"]),
                )  # fmt: skip
            OrderEvent.objects.create(
                order=order, axis="fulfilment", after=state, note="Imported from the legacy OMS",
                actor_id="import", actor_name="Migration",
            )  # fmt: skip
            self.order_parts(order, o, d, created)
            if case and case.get("replacement"):
                links[case["replacement"]] = o["id"]
        for new, old in links.items():
            Order.objects.filter(pk=new).update(replacement_for=old)

    @staticmethod
    def states(o, d):
        f, case = d.get("fulfilment"), d.get("aftercare")
        free = bool(d.get("replacementFor")) and not d["total"]
        paid = P.FREE if free else P.PAID if d["due"] == d["total"] else P.ADVANCE
        status = o["status"]
        if status == "confirmed":
            phase = f["phase"] if f else ""
            return {"": F.VERIFY, "Booked": F.BOOKED}.get(phase, F.PACKING), paid
        if status == "cancelled":
            if case and case["kind"] == "Failed delivery":
                return F.RTO, paid
            return F.CANCELLED, paid if case else P.FAILED
        return {
            "shipped": (F.SHIPPED, paid), "delivered": (F.DELIVERED, paid),
            "expired": (F.EXPIRED, P.FAILED), "needs review": (F.UNPAID, P.REVIEW),
            "pending": (F.UNPAID, P.PENDING),
        }[status]  # fmt: skip

    def order_parts(self, order, o, d, created):
        f, case = d.get("fulfilment") or {}, d.get("aftercare")
        if order.payment in {P.PAID, P.ADVANCE}:
            PaymentEntry.objects.create(
                order=order, kind="capture", amount=order.due, provider="legacy",
                reference=o["payment"] or f"legacy_pay_{order.id}", created_at=created,
            )  # fmt: skip
        if case and case["state"] == "Refunded":
            PaymentEntry.objects.create(
                order=order, kind="refund", amount=-rupees(case["amount"]), provider="legacy",
                reference=f"legacy_rfnd_{order.id}", created_at=created,
            )  # fmt: skip
        if order.settled_at:
            PaymentEntry.objects.create(
                order=order, kind="cod", amount=order.balance, provider="legacy",
                reference=f"legacy_cod_{order.id}", created_at=order.settled_at,
            )  # fmt: skip
        if o["awb"]:
            b = f.get("booking") or {}
            parcel = b.get("parcel") or {}
            Shipment.objects.create(
                order=order, awb=o["awb"], provider="nimbuspost",
                courier=b.get("name") or f.get("courier") or "NimbusPost",
                fee=rupees(b["fee"]) if b else None, days=b.get("days"),
                grams=parcel.get("grams"), length=parcel.get("length"),
                width=parcel.get("width"), height=parcel.get("height"),
                chargeable=b.get("chargeable"), rule=b.get("rule", ""),
                recommended=b.get("recommended", ""), manual=b.get("manual", False),
                policy_revision=b.get("revision", 0),
                booked_at=when(f["booked"]) if f.get("booked") else None,
            )  # fmt: skip
        for a in d.get("attempts") or []:
            DeliveryAttempt.objects.create(
                order=order, reason=a["reason"], note=a["note"],
                resolution=a.get("resolution", ""), instruction=a.get("instruction", ""),
                created_at=when(a["at"]),
            )  # fmt: skip
        if case:
            ReturnCase.objects.create(
                order=order, kind=case["kind"], reason=case["reason"],
                amount=rupees(case["amount"]), restocked=case.get("restocked"),
            )  # fmt: skip

    def ledgers(self):
        for m in self.data["movements"]:
            Movement.objects.create(
                legacy_id=m["id"], product=self.products[m["slug"]], delta=m["delta"],
                balance=m["balance"], reason=m["reason"], reference=m["ref"],
                created_at=when(m["created"]),
            )  # fmt: skip
        for r in self.data["remittances"]:
            Remittance.objects.create(
                ref=r["ref"], awb=r["awb"], amount=rupees(r["amount"]), outcome=r["outcome"],
                created_at=when(r["created"]),
            )  # fmt: skip
        for e in self.data["expenses"]:
            Expense.objects.create(
                id=e["id"], spent=e["spent"], category=e["category"], memo=e["memo"],
                amount=rupees(e["amount"]), voided=bool(e["voided"]), created_at=when(e["created"]),
            )  # fmt: skip
        for a in self.data["activity"]:
            Activity.objects.create(
                legacy_id=a["id"], actor=a["actor"], operation=a["operation"][:200],
                target=a["target"][:1000], created_at=when(a["created"]),
            )  # fmt: skip
        for _, e, at in self.bucket("event"):
            WorkEvent.objects.create(
                actor=e["actor"], kind=e["kind"], reference=e["ref"], seconds=e.get("seconds"),
                created_at=when(at),
            )  # fmt: skip
        for key, m, at in self.bucket("message"):
            Message.objects.create(
                key=key, kind=m["kind"], reference=m["ref"], text=m["text"], created_at=when(at)
            )
        for key, x, _ in self.bucket("draft"):
            CheckoutDraft.objects.create(
                id=key, items=x["items"], total=rupees(x["total"]), consent=x["consent"],
                updated_at=when(x["updated"]), order_id=x.get("order"),
                reminded_at=when(x["sent"]) if x.get("sent") else None,
            )  # fmt: skip
        for key, x, _ in self.bucket("scans"):
            if x["start"] and Order.objects.filter(pk=key).exists():
                PackSession.objects.create(
                    order_id=key, counts=x["counts"], started_at=when(x["start"]),
                    done_at=when(x["done"]) if x.get("done") else None,
                )  # fmt: skip
        closed = {k for k, _, _ in self.bucket("closed")}
        for key, x, _ in self.bucket("daily"):
            money = {k: rupees(x[k]) for k in ("sales", "profit", "overhead", "cod")}
            DailyReport.objects.create(date=key, data={**x, **money}, closed=key in closed)

    def staff(self):
        """Keep staff keys working. The key is the password; it is replaced at next sign-in."""
        label = settings.BRAND_SLUGS and self.brand
        Brand.objects.get_or_create(slug=self.brand, defaults={"name": self.brand.title()})
        hasher = LegacyKeyHasher()
        for e in self.data["employees"]:
            user, created = User.objects.get_or_create(
                legacy_id=f"{label}:{e['id']}"[:60],
                defaults={
                    "username": f"{label}-{e['id'][:8]}", "display_name": e["name"],
                    "password": hasher.encode_digest(e["credential"], hasher.salt()),
                    "must_change_password": True,
                },
            )  # fmt: skip
            if created:
                Membership.objects.create(
                    user=user, brand_id=self.brand, role=e["permission"], active=bool(e["active"])
                )

    def verify(self) -> dict:
        """Compare counts and money totals. Any difference rolls back the import."""
        d = self.data
        details = [json.loads(o["details"]) for o in d["orders"]]
        checks = {
            "products": (len(d["catalogue"]), Product.objects.count()),
            "stock units": (
                sum(s["qty"] for s in d["stock"]),
                StockItem.objects.aggregate(n=Sum("available"))["n"] or 0,
            ),
            "orders": (len(d["orders"]), Order.objects.count()),
            "order value": (
                rupees(sum(x["total"] for x in details)),
                Order.objects.aggregate(n=Sum("total"))["n"] or 0,
            ),
            "order lines": (sum(len(x["items"]) for x in details), OrderLine.objects.count()),
            "movements": (len(d["movements"]), Movement.objects.count()),
            "remittances": (
                rupees(sum(r["amount"] for r in d["remittances"])),
                Remittance.objects.aggregate(n=Sum("amount"))["n"] or 0,
            ),
            "supplier payments": (
                rupees(sum(p["amount"] for p in d["vendor_payments"])),
                SupplierPayment.objects.aggregate(n=Sum("amount"))["n"] or 0,
            ),
            "expenses": (len(d["expenses"]), Expense.objects.count()),
            "reviews": (len(d["reviews"]), Review.objects.count()),
        }
        bad = {k: v for k, v in checks.items() if v[0] != v[1]}
        if bad:
            raise CommandError(f"Verification failed, nothing was saved: {bad}")
        return {
            "verified": {k: v[0] for k, v in checks.items()},
            "not imported": {
                "two-factor enrolments (enrol again)": len(d["factors"]),
                "restore points (keep the source backup)": len(d["snapshots"]),
                "push devices (enable again)": len(d["push_devices"]),
            },
        }
