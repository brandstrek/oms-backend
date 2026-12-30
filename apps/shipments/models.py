from django.db import models


class CourierPolicy(models.Model):
    """One row per brand database."""

    id = models.PositiveSmallIntegerField(primary_key=True, default=1)
    revision = models.PositiveIntegerField(default=0)
    cod = models.CharField(max_length=20, default="Balanced")
    prepaid = models.CharField(max_length=20, default="Cheapest")
    enabled = models.JSONField()
    override = models.BooleanField(default=True)
    fee_limit = models.BigIntegerField(default=0, help_text="Paise. Zero means unlimited")
    require_scan = models.BooleanField(default=False)


class PackSession(models.Model):
    order = models.OneToOneField("orders.Order", models.CASCADE, related_name="pack")
    counts = models.JSONField(default=dict)
    started_at = models.DateTimeField()
    done_at = models.DateTimeField(null=True, blank=True)


class Shipment(models.Model):
    order = models.OneToOneField("orders.Order", models.PROTECT, related_name="shipment")
    provider = models.CharField(max_length=20, default="manual")
    provider_order = models.CharField(max_length=60, blank=True)
    link = models.URLField(max_length=300, blank=True, help_text="Tracking page of the courier")
    awb = models.CharField(max_length=50, unique=True)
    courier = models.CharField(max_length=60)
    fee = models.BigIntegerField(null=True, help_text="Paise. Null for legacy bookings")
    days = models.PositiveSmallIntegerField(null=True)
    grams = models.PositiveIntegerField(null=True)
    length = models.PositiveSmallIntegerField(null=True)
    width = models.PositiveSmallIntegerField(null=True)
    height = models.PositiveSmallIntegerField(null=True)
    chargeable = models.PositiveIntegerField(null=True)
    rule = models.CharField(max_length=20, blank=True)
    recommended = models.CharField(max_length=60, blank=True)
    manual = models.BooleanField(default=False)
    policy_revision = models.PositiveIntegerField(default=0)
    booked_at = models.DateTimeField(null=True)
    pickup_at = models.DateField(null=True, blank=True)
    dispatched_at = models.DateTimeField(null=True, blank=True)


class TrackingEvent(models.Model):
    shipment = models.ForeignKey(Shipment, models.CASCADE, related_name="tracking")
    status = models.CharField(max_length=60)
    note = models.CharField(max_length=200, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "id"]


class DeliveryAttempt(models.Model):
    """A non-delivery report (NDR). An empty resolution means it is open."""

    order = models.ForeignKey("orders.Order", models.CASCADE, related_name="attempts")
    reason = models.CharField(max_length=80)
    note = models.CharField(max_length=180, blank=True)
    resolution = models.CharField(max_length=5, blank=True)  # Retry or RTO
    instruction = models.CharField(max_length=180, blank=True)
    created_at = models.DateTimeField()

    class Meta:
        ordering = ["created_at", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["order"], condition=models.Q(resolution=""), name="one_open_ndr"
            )
        ]
