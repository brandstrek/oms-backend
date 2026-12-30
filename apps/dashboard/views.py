"""Everything the dashboard opens that is not JSON: the React page, files and the mobile app."""

from pathlib import Path
from urllib.parse import urlencode

from django.conf import settings
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_GET

from apps.audit.services import record
from apps.catalog.models import Product
from apps.invoices import services as documents
from apps.storefront_api.views import media_response
from core.errors import OmsError

from .access import signed_in
from .actions import OWNER
from .exports import export
from .pages import PAGES, order_query, period

# The React page --------------------------------------------------------------------------


@require_GET
@ensure_csrf_cookie
def app(request, path=""):
    """The React page. It loads its data after sign-in, so it holds nothing private."""
    built = Path(settings.BASE_DIR) / "static" / "app" / "index.html"
    if not built.exists():
        return HttpResponse("Run `npm run build` in frontend/ first.", status=503)
    response = HttpResponse(built.read_bytes())
    response["Cache-Control"] = "no-cache"
    return response


@require_GET
def home(request):
    return redirect("app", path="")


@require_GET
def old_bookmark(request):
    """Addresses of the Next.js OMS: /admin?tab=orders and /staff?tab=orders."""
    tab = request.GET.get("tab", "")
    tab = {"batch": "orders", "reports": "overview", "backups": "exports"}.get(tab, tab)
    if tab not in PAGES:
        return redirect("home")
    q = request.GET.get("q", "")[:100]
    return redirect(f"/app/{tab}" + (f"?{urlencode({'q': q})}" if q else ""))


# Files -----------------------------------------------------------------------------------


@require_GET
@signed_in
def media(request, asset_id):
    return media_response(asset_id, "thumb" in request.GET)


@require_GET
@signed_in
def document(request, kind, key):
    if kind == "barcode" and request.actor.owner:
        p = get_object_or_404(Product, slug=key)
        return documents.pdf_response(documents.barcode_pdf(p.slug, str(p)), p.slug, True)
    if not request.actor.dispatch:
        raise Http404
    if kind == "invoice":
        return documents.invoice_response(key)
    if kind == "labels":
        return documents.labels_response(key.split(","))
    if kind == "slip":
        o = get_object_or_404(order_query(), pk=key)
        return documents.pdf_response(documents.packing_slip_pdf(o), f"{o.reference}-slip", True)
    raise Http404


@require_GET
@signed_in(roles=OWNER)
def download(request, name, kind):
    p = period(request)
    try:
        response = export(name, kind, p["start"], p["end"])
    except OmsError as e:
        return HttpResponse(str(e), status=400, content_type="text/plain")
    record(request.actor, "Exported report", f"{name}.{kind}")
    return response


# Mobile app ------------------------------------------------------------------------------


@require_GET
def service_worker(request):
    response = render(request, "sw.js", content_type="text/javascript")
    response["Cache-Control"] = "no-cache"
    return response


@require_GET
def manifest(request):
    return render(request, "manifest.webmanifest", content_type="application/manifest+json")


@require_GET
def offline(request):
    return render(request, "offline.html")
