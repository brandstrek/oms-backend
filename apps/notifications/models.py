from django.db import models


class Message(models.Model):
    """One text message to a customer. It is sent once, when an SMS service is connected."""

    class Status(models.TextChoices):
        UNSENT = "unsent", "Not sent"
        SENT = "sent", "Sent"
        FAILED = "failed", "Failed"

    key = models.CharField(max_length=120, unique=True)
    kind = models.CharField(max_length=30)
    reference = models.CharField(max_length=20)
    text = models.TextField()
    phone = models.CharField(max_length=20, blank=True)
    status = models.CharField(max_length=6, choices=Status, default=Status.UNSENT)
    created_at = models.DateTimeField()

    class Meta:
        ordering = ["-created_at"]


class NoticeRead(models.Model):
    person = models.CharField(max_length=60)
    notice = models.CharField(max_length=128)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["person", "notice"], name="read_once")]


class PushKey(models.Model):
    id = models.PositiveSmallIntegerField(primary_key=True, default=1)
    public_key = models.TextField()
    private_key = models.TextField()  # encrypted


class PushDevice(models.Model):
    device = models.CharField(primary_key=True, max_length=64)
    person = models.CharField(max_length=60)
    role = models.CharField(max_length=20)
    endpoint = models.TextField(unique=True)
    subscription = models.JSONField()
    created_at = models.DateTimeField(auto_now_add=True)
