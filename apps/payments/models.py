from django.db import models


class PaymentEntry(models.Model):
    """Append-only money movements for an order. Refunds and reversals are negative."""

    class Kind(models.TextChoices):
        CAPTURE = "capture", "Payment received"
        FAILURE = "failure", "Failed attempt"
        REFUND = "refund", "Refund"
        REVERSAL = "reversal", "Reversal"
        COD = "cod", "COD settlement"

    order = models.ForeignKey("orders.Order", models.PROTECT, related_name="payments")
    kind = models.CharField(max_length=10, choices=Kind)
    amount = models.BigIntegerField(help_text="Paise")
    provider = models.CharField(max_length=20, help_text="How the money moved")
    reference = models.CharField(max_length=100, unique=True)
    note = models.CharField(max_length=200, blank=True)
    created_at = models.DateTimeField()

    class Meta:
        ordering = ["-created_at", "-id"]


class WebhookEvent(models.Model):
    """The unique event ID makes webhook processing idempotent."""

    provider = models.CharField(max_length=20)
    event_id = models.CharField(max_length=100)
    kind = models.CharField(max_length=60)
    received_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["provider", "event_id"], name="event_once")]
