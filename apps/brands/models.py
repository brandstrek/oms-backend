from django.conf import settings
from django.db import models


class Brand(models.Model):
    slug = models.SlugField(primary_key=True, max_length=31)
    name = models.CharField(max_length=80)
    active = models.BooleanField(default=True)

    def __str__(self):
        return self.name


class Membership(models.Model):
    class Role(models.TextChoices):
        OWNER = "Owner"
        OPERATIONS = "Operations"
        FULFILMENT = "Fulfilment"
        RETURNS = "Returns"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, models.CASCADE, related_name="memberships")
    brand = models.ForeignKey(Brand, models.PROTECT, related_name="memberships")
    role = models.CharField(max_length=20, choices=Role)
    active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "brand"], name="one_role_per_brand")]
