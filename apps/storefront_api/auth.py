import hmac

from django.conf import settings
from drf_spectacular.extensions import OpenApiAuthenticationExtension
from rest_framework.authentication import BaseAuthentication
from rest_framework.permissions import BasePermission


def channel_brand(request) -> str | None:
    """Map a bearer key to one brand. The client never names the brand."""
    given = request.headers.get("Authorization", "").encode()
    found = None
    for brand, key in settings.CHANNEL_KEYS.items():
        if len(key) >= 32 and hmac.compare_digest(given, f"Bearer {key}".encode()):
            found = brand
    return found


class ChannelAuthentication(BaseAuthentication):
    def authenticate(self, request):
        brand = channel_brand(request)
        return (None, brand) if brand else None

    def authenticate_header(self, request):
        return "Bearer"


class IsChannel(BasePermission):
    def has_permission(self, request, view):
        return bool(request.auth)


class ChannelScheme(OpenApiAuthenticationExtension):
    target_class = ChannelAuthentication
    name = "channelKey"

    def get_security_definition(self, auto_schema):
        return {"type": "http", "scheme": "bearer", "description": "The channel key of one brand"}
