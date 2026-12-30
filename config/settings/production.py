from django.core.exceptions import ImproperlyConfigured

from .base import *
from .base import ALLOWED_HOSTS, REDIS_URL, SECRET_KEY, env, flag

if len(SECRET_KEY) < 50:
    raise ImproperlyConfigured("SECRET_KEY must contain at least 50 characters.")
if not ALLOWED_HOSTS:
    raise ImproperlyConfigured("Set ALLOWED_HOSTS.")
if not REDIS_URL:
    raise ImproperlyConfigured("Set REDIS_URL. Workers and shared caching need it.")
if len(env("FIELD_KEY")) < 50:
    raise ImproperlyConfigured("FIELD_KEY must contain at least 50 characters.")

REQUIRE_OWNER_2FA = flag("REQUIRE_OWNER_2FA", True)
SECURE_SSL_REDIRECT = True
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_REDIRECT_EXEMPT = [r"^healthz/"]
SECURE_HSTS_SECONDS = 31536000
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
SECURE_HSTS_PRELOAD = True
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
