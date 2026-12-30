from django.db import models


class Customer(models.Model):
    class Tag(models.TextChoices):
        STANDARD = "Standard"
        VIP = "VIP"
        WHOLESALE = "Wholesale"
        FOLLOW_UP = "Follow up"

    # Always lower case. Empty when a customer ordered by phone or chat.
    email = models.EmailField(max_length=200, unique=True, null=True, blank=True)
    name = models.CharField(max_length=150)
    phone = models.CharField(max_length=20)
    city = models.CharField(max_length=150)
    tag = models.CharField(max_length=12, choices=Tag, default=Tag.STANDARD)
    notes = models.TextField(max_length=1000, blank=True)

    def __str__(self):
        return self.name


class CheckoutDraft(models.Model):
    id = models.UUIDField(primary_key=True)
    items = models.JSONField()
    total = models.BigIntegerField(help_text="Paise")
    consent = models.BooleanField(default=False)
    phone = models.CharField(max_length=20, blank=True, help_text="Only with consent")
    updated_at = models.DateTimeField()
    reminded_at = models.DateTimeField(null=True, blank=True)
    order = models.ForeignKey("orders.Order", models.SET_NULL, null=True, blank=True)

    class Meta:
        ordering = ["-updated_at"]
