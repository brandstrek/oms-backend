"""Exports, printed documents and who may open them."""

import io

import pytest
from openpyxl import load_workbook
from pypdf import PdfReader

from apps.dashboard.exports import REPORTS, safe
from core.tenancy import use_brand

from .test_orders import to_booked

pytestmark = pytest.mark.django_db(databases="__all__")


@pytest.mark.parametrize("name", list(REPORTS))
def test_exports(sign_in, shop, name):
    c = sign_in("Owner")
    text = c.get(f"/export/{name}.csv").content.decode("utf-8-sig")
    assert text.splitlines()[0]
    assert load_workbook(io.BytesIO(c.get(f"/export/{name}.xlsx").content)).active.max_row >= 1
    assert PdfReader(io.BytesIO(c.get(f"/export/{name}.pdf").content)).pages


def test_export_blocks_formulas():
    assert safe("=1+1") == "'=1+1" and safe("  @x") == "'  @x"
    assert safe("-12.50") == "-12.50" and safe(-5) == -5


def test_documents(sign_in, shop):
    c, o = sign_in("Fulfilment"), shop[1]
    assert c.get(f"/document/labels/{o.id}/").status_code == 404
    with use_brand("gogully"):
        to_booked(o)
        o.refresh_from_db()
        awb = o.shipment.awb
    label = PdfReader(io.BytesIO(c.get(f"/document/labels/{o.id}/").content))
    text = label.pages[0].extract_text()
    assert awb in text and "COLLECT INR 890" in text
    invoice = PdfReader(io.BytesIO(c.get(f"/document/invoice/{o.id}/").content))
    text = invoice.pages[0].extract_text()
    assert o.invoice_number in text and "TAX INVOICE" not in text and "GSTIN" not in text
    assert c.get(f"/document/slip/{o.id}/").status_code == 200
    assert sign_in("Owner").get("/document/barcode/bag/").status_code == 200
    assert sign_in("Returns").get(f"/document/invoice/{o.id}/").status_code == 404


def test_files_need_a_role(client, sign_in, shop):
    for url in ("/export/sales.csv", f"/document/invoice/{shop[0].id}/", "/media/x"):
        assert client.get(url).url == "/"
    for role in ("Operations", "Fulfilment", "Returns"):
        assert sign_in(role).get("/export/sales.csv").status_code == 403
