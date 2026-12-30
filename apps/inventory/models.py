from django.db import models
from django.db.models import Q


class StockItem(models.Model):
    """Sellable units. Orders remove units when placed, so `available` excludes reservations."""

    product = models.OneToOneField("catalog.Product", models.PROTECT, related_name="stock")
    available = models.IntegerField()
    damaged = models.IntegerField(default=0)
    unit_cost = models.BigIntegerField(null=True, blank=True, help_text="Paise")
    low_at = models.PositiveIntegerField(default=3)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(available__gte=0, damaged__gte=0), name="stock_never_negative"
            )
        ]


class Location(models.Model):
    name = models.CharField(max_length=80, unique=True)


class BinBalance(models.Model):
    """Units in a named bin. The remainder is in Receiving."""

    stock = models.ForeignKey(StockItem, models.CASCADE, related_name="bins")
    location = models.ForeignKey(Location, models.PROTECT)
    quantity = models.IntegerField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["stock", "location"], name="one_balance_per_bin"),
            models.CheckConstraint(condition=Q(quantity__gte=0), name="bin_never_negative"),
        ]


class Movement(models.Model):
    """Append-only stock ledger."""

    legacy_id = models.CharField(max_length=100, blank=True)
    product = models.ForeignKey("catalog.Product", models.PROTECT, related_name="movements")
    delta = models.IntegerField()
    balance = models.IntegerField()
    reason = models.CharField(max_length=80)
    reference = models.CharField(max_length=300)
    actor = models.CharField(max_length=120, blank=True)
    created_at = models.DateTimeField(db_index=True)

    class Meta:
        ordering = ["-created_at", "-id"]


class CostHistory(models.Model):
    product = models.ForeignKey("catalog.Product", models.CASCADE, related_name="costs")
    amount = models.BigIntegerField(help_text="Paise")
    source = models.CharField(max_length=80)
    created_at = models.DateTimeField(auto_now_add=True)
