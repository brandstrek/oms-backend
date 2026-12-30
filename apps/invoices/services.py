"""PDF invoices, labels and packing slips."""

import io

from django.db.models import Prefetch
from django.http import HttpResponse, HttpResponseRedirect
from django.utils import timezone
from reportlab.graphics.barcode import code128
from reportlab.lib.colors import HexColor
from reportlab.pdfgen.canvas import Canvas

from apps.analytics.services import tax_split
from apps.brands.services import brand_name
from apps.orders.models import Order, OrderLine
from apps.shipments.services import provider_labels
from core.errors import OmsError
from core.money import grouped

INK, GREEN, MUTED, PALE = map(HexColor, ("#142638", "#08614F", "#4D6175", "#EBF5F2"))
ACTIVE = ["verify", "packing", "booked", "shipped", "out", "delivered"]


def rs(paise: int) -> str:
    return f"INR {'-' if paise < 0 else ''}{grouped(abs(paise) // 100)}" + (
        f".{abs(paise) % 100:02d}" if paise % 100 else ""
    )


def _text(c, value, x, y, size=11, bold=False, color=INK, right=False):
    safe = str(value).encode("latin-1", "replace").decode("latin-1")
    c.setFillColor(color)
    c.setFont("Helvetica-Bold" if bold else "Helvetica", size)
    (c.drawRightString if right else c.drawString)(x, y, safe)


def _orders(ids: list[str]) -> list[Order]:
    lines = Prefetch("lines", OrderLine.objects.select_related("product"))
    found = Order.objects.select_related("shipment").prefetch_related(lines).in_bulk(ids)
    return [found[i] for i in ids if i in found]


def _address(c, o, x, y, step=16):
    a = o.address
    place = ", ".join(v for v in (a["city"], f"{a['state']} {a['pin']}".strip()) if v)
    for i, row in enumerate(filter(None, [a["name"], a["street"], place])):
        _text(c, row[:60], x, y - i * step, 12 if not i else 11, bold=not i)


def invoice_pdf(o: Order) -> bytes:
    out, name = io.BytesIO(), brand_name()
    c = Canvas(out, pagesize=(595, 842))
    c.setTitle(o.invoice_number)
    lines, size, t = list(o.lines.all()), 14, tax_split(o)
    seller = [t["seller"], t["address"], f"GSTIN {t['registration']}" if t["registration"] else ""]
    pages = max(1, -(-len(lines) // size))
    for n in range(pages):
        _text(c, name, 40, 777, 26, True, GREEN)
        _text(c, "TAX INVOICE" if t["registration"] else "INVOICE", 555, 781, 20, True, right=True)
        for i, row in enumerate(filter(None, seller)):
            _text(c, row[:80], 40, 757 - i * 13, 9, color=MUTED)
        _text(c, o.invoice_number, 555, 752, 11, True, right=True)
        _text(c, "BILL TO", 40, 701, 9, True, GREEN)
        _address(c, o, 40, 681)
        _text(c, f"Order  {o.reference}", 555, 699, 11, True, right=True)
        placed = timezone.localtime(o.created_at)
        _text(c, f"{placed:%d %b %Y}", 555, 679, 11, color=MUTED, right=True)
        plan = "Prepaid" if not o.is_cod else "Partial COD" if o.due else "COD"
        _text(c, plan, 555, 658, 11, True, GREEN, True)
        c.setFillColor(PALE)
        c.rect(40, 589, 515, 32, stroke=0, fill=1)
        _text(c, "ITEM", 49, 600, 10, True)
        for label, x in (("QTY", 337), ("UNIT", 434), ("AMOUNT", 545)):
            _text(c, label, x, 600, 10, True, right=True)
        y = 563
        for line in lines[n * size : (n + 1) * size]:
            _text(c, line.title[:48], 49, y, 10)
            for v, x in ((line.quantity, 337), (rs(line.price), 434), (rs(line.amount), 545)):
                _text(c, v, x, y, 10, right=True)
            y -= 25
        if n == pages - 1:
            y -= 12
            for i, (label, v) in enumerate([
                ("Subtotal", o.total + o.discount), ("Discount", -o.discount),
                ("Invoice total", o.total), ("Paid in advance", o.due),
                ("Pay on delivery", o.balance),
            ]):  # fmt: skip
                _text(c, label, 306, y - i * 23, 11, i == 2)
                _text(c, rs(v), 545, y - i * 23, 11, True, right=True)
            notes = ["Shipping included" + (f"  |  Coupon {o.coupon}" if o.coupon else "")]
            if t["registration"]:
                notes += [
                    f"GST included {t['rate']}%  |  HSN {t['hsn'] or '-'}",
                    f"Taxable value {rs(t['base'])}  |  Tax {rs(t['tax'])}",
                    f"CGST {rs(t['cgst'])}  |  SGST {rs(t['sgst'])}  |  IGST {rs(t['igst'])}",
                ]
            for i, row in enumerate(notes):
                _text(c, row, 40, y - i * 16, 8)
        _text(c, "Thank you for your order.", 40, 40, 9, color=MUTED)
        _text(c, f"{n + 1} / {pages}", 555, 40, 10, True, right=True)
        c.showPage()
    c.save()
    return out.getvalue()


def labels_pdf(orders: list[Order]) -> bytes:
    """4 x 6 inch labels."""
    out, name = io.BytesIO(), brand_name()
    c = Canvas(out, pagesize=(288, 432))
    c.setTitle(f"{name}-labels")
    for o in orders:
        _text(c, name, 18, 394, 20, True, GREEN)
        _text(c, o.reference, 18, 369, 11, True)
        _text(c, o.shipment.courier, 270, 369, 10, True, GREEN, True)
        c.setFillColor(PALE)
        c.rect(18, 315, 252, 35, stroke=0, fill=1)
        cod = f"COLLECT {rs(o.balance)}" if o.is_cod else "PREPAID / COLLECT ZERO"
        _text(c, cod, 26, 327, 13, True)
        _text(c, "SHIP TO", 18, 291, 9, True, MUTED)
        a = o.address
        _text(c, a["name"][:32], 18, 270, 14, True)
        _text(c, a["street"][:46], 18, 251)
        _text(c, f"{a['city']}, {a['state']}"[:46], 18, 233)
        _text(c, a["pin"], 18, 208, 18, True)
        _text(c, a["phone"], 270, 208, 11, True, right=True)
        units = sum(x.quantity for x in o.lines.all())
        _text(c, f"1 parcel  /  {units} units", 18, 176, 10, color=MUTED)
        bar = code128.Code128(o.shipment.awb, barHeight=67, barWidth=1.05)
        bar.drawOn(c, (288 - bar.width) / 2, 80)
        c.setFillColor(INK)
        c.setFont("Helvetica-Bold", 12)
        c.drawCentredString(144, 58, o.shipment.awb)
        _text(c, f"Return to {name} if undelivered", 18, 23, 9, color=MUTED)
        c.showPage()
    c.save()
    return out.getvalue()


def packing_slip_pdf(o: Order) -> bytes:
    out, name = io.BytesIO(), brand_name()
    c = Canvas(out, pagesize=(420, 595))
    c.setTitle(f"{o.reference}-packing-slip")
    lines = list(o.lines.all())
    for start in range(0, len(lines), 16):
        _text(c, name, 30, 545, 18, True, GREEN)
        _text(c, f"PACKING SLIP  {o.reference}", 390, 547, 11, True, right=True)
        _address(c, o, 30, 512)
        _text(c, "SKU", 30, 445, 9, True, MUTED)
        _text(c, "UNITS", 390, 445, 9, True, MUTED, True)
        for i, x in enumerate(lines[start : start + 16]):
            _text(c, f"{x.product.slug}  |  {x.title}"[:60], 30, 422 - i * 22, 10)
            _text(c, x.quantity, 390, 422 - i * 22, 11, True, right=True)
        _text(c, "Please check your items. Tell us if anything is missing.", 30, 28, 8, color=MUTED)
        c.showPage()
    c.save()
    return out.getvalue()


def barcode_pdf(slug: str, title: str) -> bytes:
    """A Code 128 SKU label. The page grows with the SKU length."""
    out = io.BytesIO()
    bar = code128.Code128(slug, barHeight=48, barWidth=0.9)
    width = max(216, bar.width + 24)
    c = Canvas(out, pagesize=(width, 108))
    c.setTitle(f"{slug}-barcode")
    _text(c, title[:42], 12, 88, 9, True)
    bar.drawOn(c, (width - bar.width) / 2, 30)
    c.setFont("Helvetica-Bold", 9)
    c.drawCentredString(width / 2, 14, slug)
    c.showPage()
    c.save()
    return out.getvalue()


def pdf_response(data: bytes, name: str, inline: bool = False) -> HttpResponse:
    response = HttpResponse(data, content_type="application/pdf")
    mode = "inline" if inline else "attachment"
    response["Content-Disposition"] = f'{mode}; filename="{name}.pdf"'
    response["Cache-Control"] = "private, no-store"
    response["X-Robots-Tag"] = "noindex"
    return response


def invoice_ready(o: Order) -> bool:
    """Free orders have no invoice number."""
    return bool(o.invoice_number) and o.fulfilment in ACTIVE


def invoice_response(order_id: str) -> HttpResponse:
    found = _orders([order_id])
    if not found or not invoice_ready(found[0]):
        return HttpResponse("Document unavailable", status=404, content_type="text/plain")
    return pdf_response(invoice_pdf(found[0]), found[0].invoice_number)


def labels_response(ids: list[str]) -> HttpResponse:
    found = _orders(ids)
    ok = 0 < len(ids) <= 25 and len(found) == len(ids) == len(set(ids))
    if not ok or any(o.fulfilment not in {"booked", "shipped", "out"} for o in found):
        return HttpResponse("Document unavailable", status=404, content_type="text/plain")
    try:
        url = provider_labels(found)
    except OmsError as e:
        return HttpResponse(str(e), status=409, content_type="text/plain")
    if url:
        return HttpResponseRedirect(url)
    return pdf_response(labels_pdf(found), "labels", inline=True)
