from django.db import models


class Remittance(models.Model):
    """One courier statement line. The transfer ID is unique, so an import can be repeated."""

    ref = models.CharField(primary_key=True, max_length=64)
    awb = models.CharField(max_length=50, db_index=True)
    amount = models.BigIntegerField(help_text="Paise")
    outcome = models.CharField(max_length=40)
    created_at = models.DateTimeField()

    class Meta:
        ordering = ["-created_at"]
