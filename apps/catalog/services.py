import hashlib
import io
import re
import warnings

from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.db.models import Q
from django.utils import timezone
from django.utils.text import slugify
from PIL import Image, ImageOps

from apps.inventory import services as stock_service
from apps.inventory.models import StockItem
from core.actors import Actor
from core.errors import OmsError, check
from core.tenancy import brand_atomic, require_brand

from .models import Coupon, MediaAsset, Product, Review

MAX_UPLOAD = 8 * 1024 * 1024
MAX_PIXELS = 32_000_000
RESERVED = {"backpack", "roslin-black-laptop-backpack", "constructor", "prototype", "tostring"}


def upload_image(data: bytes) -> str:
    """Validate, strip metadata, convert to WebP and store. Return the storefront path."""
    check(0 < len(data) <= MAX_UPLOAD, "Choose an image up to 8 MB.")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            source = Image.open(io.BytesIO(data), formats=["JPEG", "PNG", "WEBP"])
            check(source.width * source.height <= MAX_PIXELS, "Use up to 32 megapixels.")
            image = ImageOps.exif_transpose(source)
            image = image.convert("RGBA" if "A" in image.getbands() else "RGB")
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError,
            Image.DecompressionBombWarning) as e:  # fmt: skip
        raise OmsError("Cannot process this image. Use a JPEG, PNG or WebP.") from e
    return "/media/" + store_webp(_webp(image, 1600), _webp(image, 240))


def _webp(image: Image.Image, side: int) -> bytes:
    copy, out = image.copy(), io.BytesIO()
    copy.thumbnail((side, side))
    copy.save(out, "WEBP", quality=86)
    return out.getvalue()


def store_webp(content: bytes, thumbnail: bytes, created=None) -> str:
    key = hashlib.sha256(content).hexdigest()
    if not MediaAsset.objects.filter(pk=key).exists():
        base = f"brands/{require_brand()}/media/{key}"
        MediaAsset.objects.create(
            id=key, size=len(content), created_at=created or timezone.now(),
            file=default_storage.save(f"{base}.webp", ContentFile(content)),
            thumbnail=default_storage.save(f"{base}-240.webp", ContentFile(thumbnail)),
        )  # fmt: skip
    return key


def _valid_image(path: str) -> bool:
    m = re.fullmatch(r"/media/([a-f0-9]{64})", path)
    if m:
        return MediaAsset.objects.filter(pk=m[1]).exists()
    return any(path in p for p in Product.objects.values_list("images", flat=True))


def _new_slug(name: str, color: str) -> str:
    """A free code from the colour and name. The website address and the barcode use it."""
    base = slugify(f"{color} {name}")[:50].strip("-") or "product"
    slug, n = base, 1
    while slug in RESERVED or Product.objects.filter(Q(slug=slug) | Q(legacy_slug=slug)).exists():
        n += 1
        slug = f"{base}-{n}"
    return slug


def save_product(
    actor: Actor, *, slug: str, revision: int, stock: int, previous_stock: int, **fields
) -> str:
    """Create (revision 0) or update a listing. Prices are in paise."""
    check(actor.owner, "Owner access required.")
    check(fields["price"] <= fields["original_price"], "Selling price cannot exceed MRP.")
    images = fields["images"]
    check(1 <= len(images) <= 12, "Add 1 to 12 photos.")
    check(len(set(images)) == len(images), "Remove duplicate photos.")
    with brand_atomic():
        if not slug:
            check(revision == 0, "This listing changed. Reload before saving.")
            slug = _new_slug(fields["name"], fields["color"])
        product = Product.objects.select_for_update().filter(slug=slug).first()
        if product is None:
            check(revision == 0, "This listing changed. Reload before saving.")
            check(
                slug not in RESERVED and not Product.objects.filter(legacy_slug=slug).exists(),
                "Choose a different URL slug.",
            )
        else:
            check(revision, "This URL already exists. Check archived products too.")
            check(product.revision == revision, "This listing changed. Reload before saving.")
        known = set(product.images) if product else set()
        check(all(i in known or _valid_image(i) for i in images), "Choose a valid product photo.")
        if product is None:
            product = Product.objects.create(slug=slug, **fields)
            item = StockItem.objects.create(product=product, available=0)
            stock_service.move(item, stock, "Opening balance", "New product", actor)
        else:
            for k, v in fields.items():
                setattr(product, k, v)
            product.revision += 1
            product.save()
            if stock != previous_stock:
                item = stock_service.lock_stock([product.pk])[product.pk]
                check(
                    item.available == previous_stock,
                    "Stock changed while editing. Reload before adjusting stock.",
                )
                stock_service.move(
                    item, stock - previous_stock, "Adjustment", "Product edit", actor
                )
    return f"Saved {product}"


def archive(actor: Actor, *, slug: str, revision: int, archived: bool) -> str:
    check(actor.owner, "Owner access required.")
    changed = Product.objects.filter(slug=slug, revision=revision).update(
        archived=archived, revision=revision + 1
    )
    check(changed, "Listing changed. Reload and try again.")
    return f"{'Archived' if archived else 'Restored'} {slug}"


def save_coupon(actor: Actor, *, code: str, percent: int, minimum: int) -> str:
    Coupon.objects.update_or_create(
        code=code.upper(), defaults={"percent": percent, "minimum": minimum}
    )
    return f"Coupon saved · {code.upper()}"


def moderate(actor: Actor, *, review_id: int, approve: bool) -> str:
    check(Review.objects.filter(pk=review_id).update(approved=approve), "Unknown review.")
    return "Review published" if approve else "Review hidden"
