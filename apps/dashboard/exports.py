import csv
import io
import re
from collections.abc import Sequence
from datetime import date

from django.http import HttpResponse
from django.utils import timezone
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from apps.analytics import services as reports
from apps.brands.services import brand_name
from apps.catalog.models import Product
from apps.customers.models import Customer
from apps.finance.models import Capital, Expense
from apps.inventory.models import Movement
from apps.purchasing.models import PurchaseOrder, Supplier, SupplierPayment
from core.errors import check

Row = Sequence[str | int | None]


def rs(paise: int | None) -> str | int | None:
    """Exact rupees. Whole amounts stay integers; others become decimal text."""
    if paise is None or not paise % 100:
        return None if paise is None else paise // 100
    return f"{'-' if paise < 0 else ''}{abs(paise) // 100}.{abs(paise) % 100:02d}"


def day(value) -> str:
    return timezone.localtime(value).strftime("%Y-%m-%d") if value else ""


def sales(a: date, b: date) -> Sequence[Row]:
    rows: list[Row] = [["Order", "Date", "Customer", "Fulfilment", "Payment", "Return",
                        "Settlement", "Total INR", "Online INR", "COD INR", "AWB", "Courier",
                        "Net sales INR", "Product cost INR", "Other costs INR",
                        "Contribution INR"]]  # fmt: skip
    for o in reports.orders_between(a, b):
        r = reports.order_results(o)
        s = getattr(o, "shipment", None)
        rows.append([
            o.reference, day(o.created_at), o.address["name"], o.get_fulfilment_display(),
            o.get_payment_display(), o.get_returns_display(), o.get_settlement_display(),
            rs(o.total), rs(o.due), rs(o.balance), s.awb if s else "", s.courier if s else "",
            *(rs(sum(getattr(x, k) for x in r)) for k in ("sales", "goods", "fees", "profit")),
        ])  # fmt: skip
    return rows


def profit(a: date, b: date) -> Sequence[Row]:
    p = reports.profit_and_loss(a, b)
    return [
        ["Metric", "INR"], ["Period start", str(a)], ["Period end", str(b)],
        ["Net sales", rs(p["sales"])], ["Cost of goods", rs(p["goods"])],
        ["Gross profit", rs(p["gross"])], ["Shipping and order expenses", rs(p["fees"])],
        *([c, rs(n)] for c, n in p["categories"]), ["Operating expenses", rs(p["overhead"])],
        ["Estimated profit before tax", rs(p["net"])], ["Missing cost lines", p["missing"]],
    ]  # fmt: skip


def tax_orders(a: date, b: date):
    for o in reports.orders_between(a, b).filter(fulfilment__in=reports.SOLD, replacement_for=None):
        case = getattr(o, "case", None)
        returned = case and case.kind == "Return" and o.returns != "inbound"
        if o.invoice_number and (o.tax or {}).get("registration") and not returned:
            yield o, reports.tax_split(o)


def gst(a: date, b: date) -> Sequence[Row]:
    head: Row = ["Invoice", "Date IST", "Destination", "Registration", "HSN", "Rate %",
                 "Base INR", "CGST", "SGST", "IGST", "Total INR"]  # fmt: skip
    return [head] + [
        [o.invoice_number, day(o.created_at), o.address["state"], t["registration"], t["hsn"],
         t["rate"], rs(t["base"]), rs(t["cgst"]), rs(t["sgst"]), rs(t["igst"]), rs(o.total)]
        for o, t in tax_orders(a, b)
    ]  # fmt: skip


def inventory(a: date, b: date) -> Sequence[Row]:
    return [["Code", "Product", "Colour", "Available", "Damaged", "Price INR", "Unit cost INR",
             "State"]] + [
        [p.slug, p.name, p.color, p.stock.available, p.stock.damaged, rs(p.price),
         rs(p.stock.unit_cost), "Archived" if p.archived else "Active"]
        for p in Product.objects.select_related("stock")
    ]  # fmt: skip


def movements(a: date, b: date) -> Sequence[Row]:
    rows = Movement.objects.filter(created_at__date__range=(a, b)).select_related("product")
    return [["Time IST", "Code", "Change", "Balance", "Reason", "Reference", "Person"]] + [
        [timezone.localtime(m.created_at).strftime("%Y-%m-%d %H:%M"), m.product.slug, m.delta,
         m.balance, m.reason, m.reference, m.actor]
        for m in rows
    ]  # fmt: skip


def capital(a: date, b: date) -> Sequence[Row]:
    return [["ID", "Date", "Memo", "Amount INR", "Status"]] + [
        [c.id, str(c.day), c.memo, rs(c.amount), "Void" if c.voided else "Active"]
        for c in Capital.objects.filter(day__range=(a, b))
    ]


def expenses(a: date, b: date) -> Sequence[Row]:
    return [["ID", "Date", "Category", "Memo", "Amount INR", "Status"]] + [
        [e.id, str(e.spent), e.category, e.memo, rs(e.amount), "Void" if e.voided else "Active"]
        for e in Expense.objects.filter(spent__range=(a, b))
    ]


def suppliers(a: date, b: date) -> Sequence[Row]:
    return [["ID", "Supplier", "Contact", "Phone", "Email", "Notes", "Status"]] + [
        [s.id, s.name, s.contact, s.phone, s.email, s.notes, "Active" if s.active else "Archived"]
        for s in Supplier.objects.all()
    ]


def purchases(a: date, b: date) -> Sequence[Row]:
    found = PurchaseOrder.objects.filter(created_at__date__range=(a, b))
    return [["PO", "Supplier", "Ordered", "Due", "Status", "Items", "Total INR", "Paid INR",
             "Balance INR"]] + [
        [p.id, p.supplier.name, day(p.created_at), str(p.due), p.phase,
         ", ".join(f"{x.product.slug} {x.received}/{x.quantity} @ {rs(x.unit_cost)}"
                   for x in p.lines.all()), rs(p.total), rs(p.paid), rs(p.balance)]
        for p in found.select_related("supplier").prefetch_related("lines__product")
    ]  # fmt: skip


def payments(a: date, b: date) -> Sequence[Row]:
    return [["PO", "Date", "Reference", "Paid INR"]] + [
        [p.purchase_id, day(p.created_at), p.memo, rs(p.amount)]
        for p in SupplierPayment.objects.filter(created_at__date__range=(a, b))
    ]


def customers(a: date, b: date) -> Sequence[Row]:
    rows: list[Row] = [["Name", "Email", "Phone", "City", "Tag", "Net purchases",
                        "Lifetime sales INR", "Returns", "Notes"]]  # fmt: skip
    for c in Customer.objects.prefetch_related(
        "orders__lines__product", "orders__case", "orders__shipment"
    ):
        s = customer_summary(c)
        rows.append([c.name, c.email, c.phone, c.city, c.tag, s["count"], rs(s["value"]),
                     s["returns"], c.notes])  # fmt: skip
    return rows


def customer_summary(c: Customer) -> dict:
    orders = list(c.orders.all())
    kept = [o for o in orders if sum(r.sales for r in reports.order_results(o)) > 0]
    return {
        "orders": orders, "count": len(kept), "value": sum(o.total for o in kept),
        "returns": sum(getattr(o, "case", None) is not None and o.case.kind == "Return"
                       for o in orders),
    }  # fmt: skip


REPORTS = {f.__name__: f for f in (sales, profit, gst, inventory, movements, expenses, capital,
                                   suppliers, purchases, payments, customers)}  # fmt: skip


def safe(value: str | int | None) -> str | int | None:
    """Stop spreadsheet programs from running text as a formula."""
    if isinstance(value, str) and re.match(r"^[\s\x00-\x1f]*[=+@-]", value):
        return value if re.fullmatch(r"-?\d+\.\d\d", value) else "'" + value
    return value


def export(name: str, kind: str, start: date, end: date) -> HttpResponse:
    check(name in REPORTS and kind in {"csv", "xlsx", "pdf"}, "Unknown report.")
    check(start <= end, "Check the dates.")
    rows, title = REPORTS[name](start, end), f"{brand_name()} · {name.title()}"
    data, mime = {
        "csv": (_csv, "text/csv; charset=utf-8"), "pdf": (_pdf, "application/pdf"),
        "xlsx": (_xlsx, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
    }[kind]  # fmt: skip
    response = HttpResponse(data(rows, title), content_type=mime)
    filename = f"{brand_name()}-{name}-{timezone.localdate()}.{kind}"
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    response["Cache-Control"] = "private, no-store"
    return response


def _csv(rows: Sequence[Row], title: str) -> bytes:
    out = io.StringIO()
    csv.writer(out).writerows([[safe(v) for v in r] for r in rows])
    return ("\ufeff" + out.getvalue()).encode()


def _xlsx(rows: Sequence[Row], title: str) -> bytes:
    book, out = Workbook(), io.BytesIO()
    sheet = book.active
    assert sheet is not None
    for r in rows:
        sheet.append([safe(v) for v in r])
    for cell in sheet[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="0F5B50")
    for column in sheet.columns:
        width = max(len(str(c.value or "")) for c in column) + 3
        sheet.column_dimensions[column[0].column_letter].width = min(50, max(12, width))
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions
    book.save(out)
    return out.getvalue()


def _pdf(rows: Sequence[Row], title: str) -> bytes:
    from xml.sax.saxutils import escape

    out, styles = io.BytesIO(), getSampleStyleSheet()
    small = styles["BodyText"].clone("small", fontSize=6.5, leading=8)
    body = [[Paragraph(escape("" if v is None else str(v)), small) for v in r] for r in rows]
    width = (landscape(A4)[0] - 48) / len(rows[0])
    table = Table(body, repeatRows=1, colWidths=[width] * len(rows[0]))
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#DDEBE8")),
        ("LINEBELOW", (0, 0), (-1, -1), 0.3, colors.HexColor("#CCD5DB")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ]))  # fmt: skip
    made = timezone.localtime().strftime("%d %b %Y, %H:%M")
    note = Paragraph(f"Created {made} IST", small)
    SimpleDocTemplate(out, pagesize=landscape(A4), title=title, leftMargin=24, rightMargin=24,
                      topMargin=24, bottomMargin=24).build(
        [Paragraph(escape(title), styles["Heading2"]), note, Spacer(1, 8), table]
    )  # fmt: skip
    return out.getvalue()
