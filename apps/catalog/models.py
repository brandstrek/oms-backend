from django.db import models
from django.db.models import Q


class MediaAsset(models.Model):
    """An uploaded photo. The ID is the SHA-256 of the WebP bytes, as in the legacy OMS."""

    id = models.CharField(primary_key=True, max_length=64)
    file = models.CharField(max_length=200)  # storage path: brands/<slug>/media/<id>.webp
    thumbnail = models.CharField(max_length=200, blank=True)
    size = models.PositiveIntegerField()
    created_at = models.DateTimeField()


class Product(models.Model):
    """One sellable SKU. Variants of a design share `family`."""

    slug = models.CharField(max_length=60, unique=True)
    legacy_slug = models.CharField(max_length=120, blank=True)
    family = models.CharField(max_length=80, blank=True, db_index=True)
    name = models.CharField(max_length=80)
    color = models.CharField(max_length=80)
    price = models.BigIntegerField(help_text="Paise")
    original_price = models.BigIntegerField(help_text="Paise")
    description = models.TextField(max_length=3000)
    features = models.TextField(max_length=3000)
    images = models.JSONField(default=list)
    archived = models.BooleanField(default=False)
    revision = models.PositiveIntegerField(default=1)
    extra = models.JSONField(default=dict, help_text="Unknown legacy keys, returned unchanged")

    class Meta:
        ordering = ["id"]
        constraints = [
            models.CheckConstraint(
                condition=Q(price__gt=0, original_price__gte=models.F("price")),
                name="product_price_valid",
            )
        ]

    def __str__(self):
        return f"{self.color} {self.name}"

    @property
    def image(self) -> str:
        return self.images[0] if self.images else ""


class Coupon(models.Model):
    code = models.CharField(max_length=32, primary_key=True)
    percent = models.PositiveSmallIntegerField()
    minimum = models.BigIntegerField(default=0, help_text="Paise")

    class Meta:
        ordering = ["code"]
        constraints = [
            models.CheckConstraint(condition=Q(percent__lte=90, minimum__gte=0), name="coupon_ok")
        ]


class Review(models.Model):
    product = models.ForeignKey(Product, models.PROTECT, related_name="reviews")
    email = models.EmailField(max_length=200)
    name = models.CharField(max_length=50)
    stars = models.PositiveSmallIntegerField()
    body = models.TextField(max_length=1000)
    approved = models.BooleanField(default=False)

    class Meta:
        ordering = ["id"]
        constraints = [
            models.UniqueConstraint(fields=["product", "email"], name="one_review_per_buyer"),
            models.CheckConstraint(condition=Q(stars__range=(1, 5)), name="review_stars"),
        ]
