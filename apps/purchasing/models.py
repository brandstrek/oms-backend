from django.db import models
from django.db.models import F, Q, Sum


class Supplier(models.Model):
    id = models.CharField(primary_key=True, max_length=64)
    name = models.CharField(max_length=80)
    contact = models.CharField(max_length=80, blank=True)
    email = models.EmailField(max_length=200, blank=True)
    phone = models.CharField(max_length=25)
    notes = models.CharField(max_length=300, blank=True)
    active = models.BooleanField(default=True)
    created_at = models.DateTimeField()

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class PurchaseOrder(models.Model):
    class Phase(models.TextChoices):
        ORDERED = "Ordered"
        PARTIAL = "Partial"
        RECEIVED = "Received"
        CANCELLED = "Cancelled"

    id = models.CharField(primary_key=True, max_length=64)
    supplier = models.ForeignKey(Supplier, models.PROTECT, related_name="purchases")
    due = models.DateField()
    phase = models.CharField(max_length=12, choices=Phase, default=Phase.ORDERED)
    version = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField()

    class Meta:
        ordering = ["-created_at"]

    @property
    def total(self) -> int:
        if self.phase == self.Phase.CANCELLED:
            return 0
        return sum(line.quantity * line.unit_cost for line in self.lines.all())

    @property
    def paid(self) -> int:
        return self.payments.aggregate(n=Sum("amount"))["n"] or 0

    @property
    def balance(self) -> int:
        return self.total - self.paid


class PurchaseLine(models.Model):
    purchase = models.ForeignKey(PurchaseOrder, models.CASCADE, related_name="lines")
    product = models.ForeignKey("catalog.Product", models.PROTECT)
    quantity = models.PositiveIntegerField()
    received = models.PositiveIntegerField(default=0)
    unit_cost = models.BigIntegerField(help_text="Paise")

    class Meta:
        ordering = ["id"]
        constraints = [
            models.UniqueConstraint(fields=["purchase", "product"], name="one_line_per_product"),
            models.CheckConstraint(condition=Q(received__lte=F("quantity")), name="no_overreceipt"),
        ]

    @property
    def remaining(self) -> int:
        return self.quantity - self.received


class SupplierPayment(models.Model):
    """Append-only. A correction is a new row with a negative amount."""

    legacy_id = models.CharField(max_length=64, blank=True)
    purchase = models.ForeignKey(PurchaseOrder, models.PROTECT, related_name="payments")
    amount = models.BigIntegerField(help_text="Paise")
    memo = models.CharField(max_length=200)
    reverses = models.OneToOneField("self", models.PROTECT, null=True, blank=True)
    created_at = models.DateTimeField()

    class Meta:
        ordering = ["-created_at"]
