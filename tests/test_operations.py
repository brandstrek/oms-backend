"""Hosting addresses, security headers, the mobile app and push."""

import json

import pytest
from django.conf import settings

from apps.notifications import push
from core.errors import OmsError
from core.tenancy import use_brand

from .conftest import OWNER, ROOT

pytestmark = pytest.mark.django_db(databases="__all__")


def test_push_rules(sign_in, shop, monkeypatch, people):
    sent = []
    monkeypatch.setattr(push, "webpush", lambda sub, data, **k: sent.append(json.loads(data)))
    sub = {"endpoint": "https://fcm.googleapis.com/x", "keys": {"p256dh": "a", "auth": "b"}}
    with use_brand("gogully"):
        for bad in ("http://fcm.googleapis.com/x", "https://localhost/x", "https://10.0.0.1/"):
            with pytest.raises(OmsError):
                push.enable(OWNER, "t", {**sub, "endpoint": bad})
    c = sign_in("Returns")
    r = c.post(ROOT + "device/enable", json.dumps({"subscription": sub}), "application/json")
    assert r.status_code == 200
    with use_brand("gogully"):
        assert push.notify("verify") == 0
        assert push.notify("open_case") == 1
        people["Returns"].memberships.update(active=False)
        assert push.notify("open_case") == 0
    assert "GG" not in json.dumps(sent)


@pytest.mark.django_db(databases="__all__", transaction=True)
def test_headers_health_and_cron(client, sign_in, shop):
    r = sign_in("Owner").get(ROOT + "pages/overview")
    csp = r["Content-Security-Policy"]
    assert "script-src 'self'" in csp and "unsafe" not in csp
    assert r["Cache-Control"] == "private, no-store" and r["X-Frame-Options"] == "DENY"
    assert client.get("/healthz/").json()["databases"]["brand_gogully"] == "ok"
    assert client.get("/api/cron/daily").status_code == 404
    h = {"HTTP_AUTHORIZATION": f"Bearer {settings.CRON_SECRET}"}
    assert client.get("/api/cron/daily", **h).status_code == 204
    assert client.get("/api/cron/daily", **h).status_code == 204


def test_addresses(client):
    assert client.get("/").url == "/app/"
    assert client.get("/admin?tab=orders&q=GG1").url == "/app/orders?q=GG1"
    assert client.get("/staff?tab=https://evil.example").url == "/"


def test_mobile_app_files(client):
    """The offline page and the service worker name only files that exist."""
    import re

    from django.contrib.staticfiles import finders

    pages = [client.get(u) for u in ("/sw.js", "/offline/", "/manifest.webmanifest")]
    assert all(r.status_code == 200 for r in pages)
    named = {f for r in pages for f in re.findall(r"/static/([\w./-]+)", r.content.decode())}
    assert "pwa/offline.css" in named and all(finders.find(f) for f in named)
