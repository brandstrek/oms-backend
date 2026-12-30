import os
from pathlib import Path

# Private values for this computer, one NAME=value on each line. Git ignores the file.
_private = Path(__file__).resolve().parents[2] / ".env.local"
if _private.exists():
    for _line in _private.read_text(encoding="utf-8-sig").splitlines():
        _name, _equals, _value = _line.partition("=")
        if _equals and not _name.lstrip().startswith("#"):
            os.environ.setdefault(_name.strip(), _value.strip().strip("\"'"))

# These servers use a new thread per request. Kept connections would pile up.
os.environ.setdefault("DB_CONN_MAX_AGE", "0")
os.environ.setdefault("SECRET_KEY", "development-only-not-a-secret")
# The website in ../gogully uses the same key in its .env.local file.
os.environ.setdefault("OMS_CHANNEL_KEY", "development-only-channel-key-not-a-secret")
os.environ.setdefault("STOREFRONT_URL", "http://localhost:3000")
_base = os.environ.get("DEV_POSTGRES", "postgresql://oms:oms@127.0.0.1:5432")
os.environ.setdefault("CONTROL_DATABASE_URL", f"{_base}/oms_control")
for _b in os.environ.get("BRANDS", "gogully").split(","):
    os.environ.setdefault(f"BRAND_{_b.upper()}_DATABASE_URL", f"{_base}/oms_{_b}")

from .base import *

DEBUG = True
ALLOWED_HOSTS = ["localhost", "127.0.0.1", "[::1]"]
