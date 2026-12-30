from django.contrib.auth.models import AbstractUser
from django.db import models
from django.utils.crypto import salted_hmac


class User(AbstractUser):
    display_name = models.CharField(max_length=80)
    must_change_password = models.BooleanField(default=False)
    legacy_id = models.CharField(max_length=60, blank=True)  # "brand:employee id"
    session_version = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["legacy_id"], condition=~models.Q(legacy_id=""), name="user_legacy_id"
            )
        ]

    def _get_session_auth_hash(self, secret=None):
        """Changing session_version ends every session of this user."""
        value = f"{self.password}:{self.session_version}"
        return salted_hmac("oms.session", value, secret=secret, algorithm="sha256").hexdigest()


class SecondFactor(models.Model):
    """TOTP secret, encrypted at rest. Recovery codes are stored as keyed digests."""

    user = models.OneToOneField(User, models.CASCADE, related_name="factor")
    secret = models.TextField()
    recovery = models.JSONField(default=list)
    last_step = models.BigIntegerField(default=-1)
    enabled_at = models.DateTimeField(auto_now_add=True)


class RateBucket(models.Model):
    key = models.CharField(max_length=200, primary_key=True)
    hits = models.PositiveIntegerField()
    expires_at = models.DateTimeField(db_index=True)


class SecurityEvent(models.Model):
    user = models.ForeignKey(User, models.SET_NULL, null=True)
    event = models.CharField(max_length=60)
    detail = models.CharField(max_length=200, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)


class SavedView(models.Model):
    """A saved order filter. It belongs to one user and one brand."""

    user = models.ForeignKey(User, models.CASCADE, related_name="views")
    brand = models.CharField(max_length=31)
    name = models.CharField(max_length=40)
    query = models.CharField(max_length=500)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["user", "brand", "name"], name="view_name_once")
        ]
