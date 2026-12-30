import base64
import hashlib
import hmac

from cryptography.fernet import Fernet
from django.conf import settings


def _derive(purpose: str) -> bytes:
    return hmac.new(settings.FIELD_KEY.encode(), purpose.encode(), hashlib.sha256).digest()


def seal(purpose: str, value: str) -> str:
    return Fernet(base64.urlsafe_b64encode(_derive(purpose))).encrypt(value.encode()).decode()


def unseal(purpose: str, value: str) -> str:
    return Fernet(base64.urlsafe_b64encode(_derive(purpose))).decrypt(value.encode()).decode()


def keyed_digest(purpose: str, value: str) -> str:
    return hmac.new(_derive(purpose), value.encode(), hashlib.sha256).hexdigest()
