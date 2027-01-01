import uuid

from django.db import models
from django.db.models import Q


class Order(models.Model):
    """Payment, fulfilment, return and settlement states are independent."""

    class Fulfilment(models.TextChoices):
        UNPAID = "unpaid", "Awaiting payment"
        VERIFY = "verify", "Verify"
        PACKING = "packing", "Packing"
        BOOKED = "booked", "Booked"
        SHIPPED = "shipped", "In transit"
        OUT = "out", "Out for delivery"
        DELIVERED = "delivered", "Delivered"
        RTO = "rto", "Return to origin"
        CANCELLED = "cancelled", "Cancelled"
        EXPIRED = "expired", "Expired"

    class Payment(models.TextChoices):
        PENDING = "pending", "Pending"
        COD = "cod", "Pay on delivery"
        ADVANCE = "advance", "Advance paid"
        PAID = "paid", "Paid"
        FAILED = "failed", "Failed"
        REVERSED = "reversed", "Reversed"
        FREE = "free", "Not required"
        REVIEW = "review", "Needs review"

    class Returns(models.TextChoices):
        NONE = "none", "None"
        INBOUND = "inbound", "Inbound"
        REFUND_DUE = "refund_due", "Refund due"
        REFUNDED = "refunded", "Refunded"
        REPLACED = "replaced", "Replaced"
        CLOSED = "closed", "Closed"

    class Settlement(models.TextChoices):
        NONE = "none", "Not applicable"
        PENDING = "pending", "Pending"
        MISMATCH = "mismatch", "Amount mismatch"
        SETTLED = "settled", "Settled"

    class Purpose(models.TextChoices):
        SALE = "sale", "Sale"
        PROMOTION = "promotion", "Promotion"
        SHOOT = "shoot", "Shooting"

    id = models.CharField(primary_key=True, max_length=48)
    request = models.CharField(max_length=64, unique=True, null=True)
    purpose = models.CharField(max_length=10, choices=Purpose, default=Purpose.SALE)
    fulfilment = models.CharField(max_length=10, choices=Fulfilment)
    payment = models.CharField(max_length=10, choices=Payment)
    returns = models.CharField(max_length=10, choices=Returns, default=Returns.NONE)
    settlement = models.CharField(max_length=10, choices=Settlement, default=Settlement.NONE)

    customer = models.ForeignKey("customers.Customer", models.PROTECT, related_name="orders")
    address = models.JSONField(help_text="Snapshot from checkout")
    coupon = models.CharField(max_length=32, blank=True)
    discount = models.BigIntegerField(default=0)
    total = models.BigIntegerField()
    due = models.BigIntegerField(help_text="Paid before delivery, in paise")
    other_cost = models.BigIntegerField(default=0)
    gateway_order = models.CharField(max_length=60, blank=True, help_text="ID of the payment")
    invoice_number = models.CharField(
        max_length=40, blank=True, help_text="Given when the order is confirmed"
    )
    tax = models.JSONField(null=True, help_text="Tax rule snapshot")
    replacement_for = models.OneToOneField(
        "self", models.PROTECT, null=True, blank=True, related_name="replacement"
    )
    risk_note = models.CharField(max_length=180, blank=True)
    legacy = models.JSONField(null=True, help_text="Original record, kept for audits")

    created_at = models.DateTimeField(db_index=True)
    verified_at = models.DateTimeField(null=True, blank=True)
    delivered_at = models.DateTimeField(null=True, blank=True)
    settled_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["fulfilment", "-created_at"])]
        constraints = [
            models.CheckConstraint(
                condition=Q(total__gte=0, discount__gte=0, due__gte=0, due__lte=models.F("total")),
                name="order_amounts_valid",
            )
        ]

    def __str__(self):
        return self.reference

    @property
    def reference(self) -> str:
        return "GG" + self.id[-12:].upper()

    @property
    def balance(self) -> int:
        """COD amount the courier collects."""
        return self.total - self.due

    @property
    def is_cod(self) -> bool:
        return self.total > self.due

    @property
    def completed(self) -> bool:
        return (
            self.fulfilment == self.Fulfilment.DELIVERED
            and self.settlement in {self.Settlement.NONE, self.Settlement.SETTLED}
            and self.returns not in {self.Returns.INBOUND, self.Returns.REFUND_DUE}
        )


class OrderLine(models.Model):
    order = models.ForeignKey(Order, models.CASCADE, related_name="lines")
    product = models.ForeignKey("catalog.Product", models.PROTECT)
    title = models.CharField(max_length=170)
    quantity = models.PositiveIntegerField()
    price = models.BigIntegerField(help_text="Paise per unit at checkout")
    unit_cost = models.BigIntegerField(null=True, blank=True, help_text="Paise at checkout")

    class Meta:
        ordering = ["id"]
        constraints = [
            models.CheckConstraint(condition=Q(quantity__gte=1, price__gte=0), name="line_valid")
        ]

    @property
    def amount(self) -> int:
        return self.price * self.quantity


class OrderEvent(models.Model):
    """Append-only state history."""

    order = models.ForeignKey(Order, models.CASCADE, related_name="events")
    axis = models.CharField(max_length=12)
    before = models.CharField(max_length=12, blank=True)
    after = models.CharField(max_length=12)
    note = models.CharField(max_length=300, blank=True)
    actor_id = models.CharField(max_length=60)
    actor_name = models.CharField(max_length=120)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "id"]


class Invitation(models.Model):
    """A private link for one customer, one item and full cash on delivery."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    digest = models.CharField(max_length=64, unique=True, help_text="SHA-256 of the secret")
    product = models.ForeignKey("catalog.Product", models.PROTECT)
    price = models.BigIntegerField(help_text="Paise at the time of the invitation")
    phone = models.CharField(max_length=10)
    order = models.OneToOneField(Order, models.PROTECT, null=True, related_name="invitation")
    created_by = models.CharField(max_length=120)
    created_at = models.DateTimeField()
    expires_at = models.DateTimeField()
    revoked_at = models.DateTimeField(null=True)

    class Meta:
        ordering = ["-created_at"]
