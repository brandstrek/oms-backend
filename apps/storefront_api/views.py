import json
import logging
import re

from django.conf import settings
from django.core.files.storage import default_storage
from django.http import HttpResponse, JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST
from drf_spectacular.utils import (
    OpenApiParameter,
    OpenApiTypes,
    extend_schema,
    inline_serializer,
)
from rest_framework import serializers as s
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.catalog.models import MediaAsset
from apps.invoices.services import invoice_response
from apps.payments import services as payments
from core.actors import STOREFRONT
from core.errors import OmsError
from core.tenancy import use_brand

from . import contract
from .auth import channel_brand

log = logging.getLogger(__name__)
FALLBACK = "Unable to complete the request. Check your order before retrying."


def _private(response):
    response["Cache-Control"] = "private, no-store"
    return response


def _fail(message: str):
    return JsonResponse({"error": message}, status=400)


@csrf_exempt  # Authenticated with a bearer key. Cookies are never read here.
@require_POST
def store(request):
    """Legacy POST /api/store for storefront servers."""
    brand = channel_brand(request)
    if not brand:
        return _fail("Invalid origin.")
    if not request.headers.get("Content-Type", "").startswith("application/json"):
        return _fail("Expected JSON.")
    try:
        text = request.body.decode()
        if len(text) >= 18000:
            return _fail("Request too large.")
        body = json.loads(text)
        if not isinstance(body, dict):
            raise contract.EntryError
        action = contract.ACTIONS.get(str(body.get("action")))
        if action is None:
            return _fail("Channel action denied.")
        expected = request.headers.get("X-OMS-Brand")
        if expected and expected != brand:
            return _fail("Business changed. Reload before continuing.")
        with use_brand(brand):
            return _private(JsonResponse(action(body)))
    except OmsError as e:
        return _fail(str(e))
    except contract.EntryError:
        return _fail("Please check your entries.")
    except Exception:
        log.exception("Storefront request failed")
        return _fail(FALLBACK)


@csrf_exempt  # Authenticated with the signature of the body.
@require_POST
def razorpay(request, brand: str):
    """Razorpay reports captured payments here. It repeats a report until it gets status 200."""
    if brand not in settings.BRAND_SLUGS:
        return HttpResponse(status=404)
    try:
        with use_brand(brand):
            payments.webhook(
                STOREFRONT, body=request.body,
                signature=request.headers.get("X-Razorpay-Signature", ""),
            )  # fmt: skip
    except OmsError as e:
        log.warning("Razorpay report refused: %s", e)
        return _fail(str(e))
    return JsonResponse({"ok": True})


def media_response(asset_id: str, thumbnail: bool = False):
    asset = (
        MediaAsset.objects.filter(pk=asset_id).first()
        if re.fullmatch(r"[a-f0-9]{64}", asset_id)
        else None
    )
    if asset is None:
        return HttpResponse(status=404)
    with default_storage.open((thumbnail and asset.thumbnail) or asset.file) as f:
        response = HttpResponse(f.read(), content_type="image/webp")
    response["X-Content-Type-Options"] = "nosniff"
    response["Cache-Control"] = "private,no-store"
    return response


@require_GET
def channel(request):
    """Legacy GET /api/channel."""
    brand = channel_brand(request)
    if not brand:
        return HttpResponse(status=403)
    op, key = request.GET.get("op"), request.GET.get("id", "")
    with use_brand(brand):
        if op == "catalogue":
            return _private(JsonResponse(contract.catalogue(), safe=False))
        if op == "status":
            return _private(JsonResponse(contract.status()))
        if op == "reviews":
            return _private(JsonResponse(contract.reviews(key), safe=False))
        if op == "media":
            return media_response(key)
        if op == "invoice" and "kind" not in request.GET and len(request.GET.getlist("id")) == 1:
            return invoice_response(key)
        if op == "order":
            data = contract.receipt(key)
            if data:
                return _private(JsonResponse(data))
    return HttpResponse(status=404)


class ItemIn(s.Serializer):
    slug = s.CharField(max_length=60)
    quantity = s.IntegerField(min_value=1, max_value=99)


class CartIn(s.Serializer):
    items = ItemIn(many=True)
    coupon = s.CharField(max_length=32, allow_blank=True)
    partial = s.BooleanField(  # type: ignore[assignment]
        help_text="True collects a ₹100 advance. The balance is COD"
    )


class AddressIn(s.Serializer):
    name = s.CharField()
    email = s.EmailField()
    phone = s.CharField()
    street = s.CharField()
    city = s.CharField()
    state = s.CharField()
    pin = s.CharField()
    notes = s.CharField(allow_blank=True)
    whatsapp = s.BooleanField(required=False)


class PurchaseIn(CartIn):
    request = s.UUIDField(help_text="Idempotency key. Repeat it to get the same order")
    expected = s.IntegerField(help_text="Total shown to the shopper, in whole rupees")
    draft = s.UUIDField(required=False)
    address = AddressIn()


class QuotedItem(ItemIn):
    price = s.IntegerField()
    title = s.CharField()


class QuoteOut(s.Serializer):
    items = QuotedItem(many=True)
    coupon = s.CharField()
    total = s.IntegerField()
    discount = s.IntegerField()
    due = s.IntegerField()


class ProductOut(s.Serializer):
    slug = s.CharField()
    name = s.CharField()
    color = s.CharField()
    price = s.IntegerField()
    originalPrice = s.IntegerField()
    description = s.CharField()
    features = s.CharField()
    images = s.ListField(child=s.CharField())
    stock = s.IntegerField()
    revision = s.IntegerField()


ErrorOut = inline_serializer("Error", {"error": s.CharField()})
PaymentOut = inline_serializer("OrderPayment", {
    "id": s.CharField(), "paid": s.BooleanField(required=False),
    "expired": s.BooleanField(required=False, help_text="Order again with a new request ID"),
    "provider": s.CharField(required=False, help_text="Payment ID for the payment window"),
    "key": s.CharField(required=False, help_text="Public key for the payment window"),
    "amount": s.IntegerField(required=False, help_text="Paise to pay now"),
})  # fmt: skip


class ChannelView(APIView):
    """Version 1. It uses the same rules as the legacy endpoints, with resource URLs."""

    def dispatch(self, request, *args, **kwargs):
        brand = channel_brand(request)
        if not brand:
            return super().dispatch(request, *args, **kwargs)
        with use_brand(brand):
            return super().dispatch(request, *args, **kwargs)

    def handle_exception(self, exc):
        if isinstance(exc, OmsError):
            return Response({"error": str(exc)}, status=409)
        if isinstance(exc, contract.EntryError):
            return Response({"error": "Please check your entries."}, status=400)
        return super().handle_exception(exc)

    def body(self) -> dict:
        if not isinstance(self.request.data, dict):
            raise contract.EntryError
        return dict(self.request.data)


class ProductsV1(ChannelView):
    @extend_schema(responses=ProductOut(many=True))
    def get(self, request):
        return Response(contract.catalogue())


class QuotesV1(ChannelView):
    @extend_schema(request=CartIn, responses={200: QuoteOut, 400: ErrorOut, 409: ErrorOut})
    def post(self, request):
        return Response(contract.quote(self.body()))


class OrdersV1(ChannelView):
    @extend_schema(request=PurchaseIn, responses={201: PaymentOut, 400: ErrorOut, 409: ErrorOut})
    def post(self, request):
        return Response(contract.purchase(self.body()), status=201)


class OrderV1(ChannelView):
    @extend_schema(
        parameters=[OpenApiParameter("order_id", str, "path")],
        responses={200: OpenApiTypes.OBJECT, 404: None},
    )
    def get(self, request, order_id):
        data = contract.receipt(order_id)
        return Response(data) if data else Response(status=404)
