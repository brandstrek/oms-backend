from django.db import models


class ReturnCase(models.Model):
    class Kind(models.TextChoices):
        RETURN = "Return"
        EXCHANGE = "Exchange"
        FAILED = "Failed delivery"
        CANCELLATION = "Cancellation"

    order = models.OneToOneField("orders.Order", models.PROTECT, related_name="case")
    kind = models.CharField(max_length=20, choices=Kind)
    reason = models.CharField(max_length=180)
    amount = models.BigIntegerField(help_text="Refund amount in paise")
    restocked = models.BooleanField(null=True)
    inspection = models.CharField(max_length=180, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    received_at = models.DateTimeField(null=True, blank=True)
