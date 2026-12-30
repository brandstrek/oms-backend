"""Settings shared by every environment. Secrets come only from the environment."""

import os
import re
from pathlib import Path
from urllib.parse import unquote, urlsplit

from django.core.exceptions import ImproperlyConfigured
from django.utils.csp import CSP

BASE_DIR = Path(__file__).resolve().parents[2]


def env(name: str, default: str = "") -> str:
    return os.environ.get(name, default)


def flag(name: str, default: bool = False) -> bool:
    return env(name, "yes" if default else "no").lower() in {"1", "yes", "true"}


def database(name: str) -> dict:
    url = urlsplit(env(name))
    if url.scheme not in {"postgres", "postgresql"} or not url.path.strip("/"):
        raise ImproperlyConfigured(f"{name} must be a PostgreSQL URL.")
    options: dict = {"connect_timeout": 10}
    if "sslmode=" in url.query:
        options["sslmode"] = url.query.split("sslmode=")[1].split("&")[0]
    return {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": unquote(url.path.lstrip("/")),
        "USER": unquote(url.username or ""),
        "PASSWORD": unquote(url.password or ""),
        "HOST": url.hostname or "",
        "PORT": str(url.port or 5432),
        "CONN_MAX_AGE": int(env("DB_CONN_MAX_AGE", "60")),
        "CONN_HEALTH_CHECKS": True,
        "OPTIONS": options,
    }


SECRET_KEY = env("SECRET_KEY")
DEBUG = False
ALLOWED_HOSTS = [h for h in env("ALLOWED_HOSTS").split(",") if h]
CSRF_TRUSTED_ORIGINS = [o for o in env("CSRF_TRUSTED_ORIGINS").split(",") if o]

# The brand registry is configuration: a brand exists only when it has a database.
BRAND_SLUGS = [b.strip() for b in env("BRANDS", "gogully").split(",")]
if any(not re.fullmatch(r"[a-z][a-z0-9_]{1,30}", b) for b in BRAND_SLUGS):
    raise ImproperlyConfigured("BRANDS contains an invalid slug.")
DATABASES = {"default": database("CONTROL_DATABASE_URL")}
for _brand in BRAND_SLUGS:
    DATABASES[f"brand_{_brand}"] = database(f"BRAND_{_brand.upper()}_DATABASE_URL")
_targets = [(d["HOST"], d["PORT"], d["NAME"]) for d in DATABASES.values()]
if len(set(_targets)) != len(_targets):
    raise ImproperlyConfigured("Every brand needs its own database.")
DATABASE_ROUTERS = ["core.tenancy.BrandRouter"]

CONTROL_APPS = {"auth", "contenttypes", "sessions", "accounts", "brands"}
BRAND_APPS = [
    "catalog", "inventory", "purchasing", "customers", "orders", "payments",
    "shipments", "returns", "settlements", "finance", "notifications", "audit",
]  # fmt: skip

INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.staticfiles",
    "rest_framework",
    "drf_spectacular",
    "core",
    "apps.accounts",
    "apps.brands",
    *[f"apps.{a}" for a in BRAND_APPS],
    "apps.integrations",
    "apps.analytics",
    "apps.invoices",
    "apps.dashboard",
    "apps.storefront_api",
]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.middleware.csp.ContentSecurityPolicyMiddleware",
    "core.middleware.RequestIdMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "core.middleware.BrandMiddleware",
]
ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"
TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
    }
]

AUTH_USER_MODEL = "accounts.User"
PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.Argon2PasswordHasher",
    "apps.accounts.hashers.LegacyKeyHasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
]
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": f"django.contrib.auth.password_validation.{n}", "OPTIONS": o}
    for n, o in [
        ("UserAttributeSimilarityValidator", {}),
        ("MinimumLengthValidator", {"min_length": 12}),
        ("CommonPasswordValidator", {}),
        ("NumericPasswordValidator", {}),
    ]
]
SESSION_COOKIE_AGE = 8 * 3600
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"
X_FRAME_OPTIONS = "DENY"
SECURE_REFERRER_POLICY = "same-origin"
SECURE_CSP = {
    "default-src": [CSP.SELF],
    "script-src": [CSP.SELF],
    "style-src": [CSP.SELF],
    "img-src": [CSP.SELF, "data:", "blob:"],
    "media-src": [CSP.SELF, "blob:"],
    "connect-src": [CSP.SELF],
    "worker-src": [CSP.SELF],
    "object-src": [CSP.NONE],
    "base-uri": [CSP.NONE],
    "form-action": [CSP.SELF],
    "frame-ancestors": [CSP.NONE],
}

LANGUAGE_CODE = "en-in"
TIME_ZONE = "Asia/Kolkata"
USE_TZ = True
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_DIRS = [BASE_DIR / "static"]
MEDIA_ROOT = Path(env("MEDIA_ROOT", str(BASE_DIR / "var" / "media")))
if env("S3_BUCKET"):
    _default_storage = {
        "BACKEND": "storages.backends.s3.S3Storage",
        "OPTIONS": {
            "bucket_name": env("S3_BUCKET"),
            "endpoint_url": env("S3_ENDPOINT_URL") or None,
            "region_name": env("S3_REGION") or None,
            "querystring_auth": True,
            "querystring_expire": 300,
            "file_overwrite": False,
        },
    }
else:
    _default_storage = {"BACKEND": "django.core.files.storage.FileSystemStorage"}
STORAGES = {
    "default": _default_storage,
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}

REDIS_URL = env("REDIS_URL")
CACHES = {
    "default": (
        {"BACKEND": "django.core.cache.backends.redis.RedisCache", "LOCATION": REDIS_URL}
        if REDIS_URL
        else {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}
    )
}
CELERY_BROKER_URL = REDIS_URL or "memory://"
CELERY_TASK_ALWAYS_EAGER = not REDIS_URL
CELERY_TASK_ACKS_LATE = True
CELERY_TASK_TIME_LIMIT = 300
CELERY_TIMEZONE = TIME_ZONE

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": ["apps.storefront_api.auth.ChannelAuthentication"],
    "DEFAULT_PERMISSION_CLASSES": ["apps.storefront_api.auth.IsChannel"],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
}
SPECTACULAR_SETTINGS = {
    "TITLE": "Business OMS storefront API",
    "VERSION": "1.0.0",
    "SERVE_INCLUDE_SCHEMA": False,
}

CRON_SECRET = env("CRON_SECRET")
STOREFRONT_URL = env("STOREFRONT_URL", "https://gogully.vercel.app")
FIELD_KEY = env("FIELD_KEY") or SECRET_KEY
REQUIRE_OWNER_2FA = flag("REQUIRE_OWNER_2FA")
CHANNEL_KEYS = {
    b: env("OMS_CHANNEL_KEY" if b == "gogully" else f"OMS_{b.upper()}_CHANNEL_KEY")
    for b in BRAND_SLUGS
}
RESERVATION_MINUTES = 30


def razorpay(brand: str) -> dict:
    prefix = "RAZORPAY" if brand == "gogully" else f"RAZORPAY_{brand.upper()}"
    key = env(f"{prefix}_KEY_ID")
    if key and not key.startswith(("rzp_test_", "rzp_live_")):
        raise ImproperlyConfigured(f"{prefix}_KEY_ID is not a Razorpay key ID.")
    if key.startswith("rzp_live_") and not flag("RAZORPAY_LIVE"):
        raise ImproperlyConfigured("Live Razorpay keys take real money. Set RAZORPAY_LIVE=yes.")
    return {
        "key": key,
        "secret": env(f"{prefix}_KEY_SECRET"),
        "webhook_secret": env(f"{prefix}_WEBHOOK_SECRET"),
    }


RAZORPAY = {b: razorpay(b) for b in BRAND_SLUGS}


def nimbus(brand: str) -> dict:
    prefix = "NIMBUS" if brand == "gogully" else f"NIMBUS_{brand.upper()}"
    key = env(f"{prefix}_API_KEY")
    if key and not key.startswith("npk_"):
        raise ImproperlyConfigured(f"{prefix}_API_KEY is not a NimbusPost API v2 key ID.")
    return {
        "key": key,
        "secret": env(f"{prefix}_API_SECRET"),
        "warehouse": env(f"{prefix}_WAREHOUSE"),
        "live": flag("NIMBUS_LIVE"),
    }


NIMBUS = {b: nimbus(b) for b in BRAND_SLUGS}

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "filters": {"context": {"()": "core.logging.ContextFilter"}},
    "formatters": {"json": {"()": "core.logging.JsonFormatter"}},
    "handlers": {
        "console": {"class": "logging.StreamHandler", "formatter": "json", "filters": ["context"]}
    },
    "root": {"handlers": ["console"], "level": env("LOG_LEVEL", "INFO")},
}
