from django.db import models


class Activity(models.Model):
    """Append-only record of owner and staff operations."""

    legacy_id = models.CharField(max_length=64, blank=True)
    actor_id = models.CharField(max_length=60, blank=True)
    actor = models.CharField(max_length=120)
    operation = models.CharField(max_length=200)
    target = models.CharField(max_length=1000)
    created_at = models.DateTimeField(db_index=True)

    class Meta:
        ordering = ["-created_at", "-id"]


class WorkEvent(models.Model):
    """Counts work for staff performance."""

    actor_id = models.CharField(max_length=60, blank=True)
    actor = models.CharField(max_length=120)
    kind = models.CharField(max_length=30)
    reference = models.CharField(max_length=20)
    seconds = models.PositiveIntegerField(null=True)
    created_at = models.DateTimeField(db_index=True)


class IdempotencyKey(models.Model):
    """One completed dashboard submission. A repeated key returns the saved message."""

    key = models.CharField(primary_key=True, max_length=100)
    action = models.CharField(max_length=60)
    actor_id = models.CharField(max_length=60)
    message = models.CharField(max_length=300)
    digest = models.CharField(max_length=64, default="", help_text="SHA-256 of the entry")
    created_at = models.DateTimeField(auto_now_add=True)
