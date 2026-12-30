"""Brand isolation. Brand data is unreachable unless a brand was selected explicitly."""

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

from django.conf import settings
from django.db import transaction


class BrandContextError(RuntimeError):
    """Brand data was used without a brand, or with two brands at once."""


_current: ContextVar[str | None] = ContextVar("brand", default=None)


def current_brand() -> str | None:
    return _current.get()


def require_brand() -> str:
    brand = _current.get()
    if brand is None:
        raise BrandContextError("No brand selected. Refusing to choose one.")
    return brand


def brand_db() -> str:
    return f"brand_{require_brand()}"


def valid_brand(slug: object) -> bool:
    return isinstance(slug, str) and slug in settings.BRAND_SLUGS


@contextmanager
def use_brand(slug: str) -> Iterator[str]:
    if not valid_brand(slug):
        raise BrandContextError("Unknown brand.")
    active = _current.get()
    if active not in (None, slug) and transaction.get_connection(f"brand_{active}").in_atomic_block:
        raise BrandContextError("Cannot change brand inside a transaction.")
    token = _current.set(slug)
    try:
        yield slug
    finally:
        _current.reset(token)


def brand_atomic():
    """A transaction on the current brand database only."""
    return transaction.atomic(using=brand_db())


class BrandRouter:
    def _route(self, model, hints) -> str:
        if model._meta.app_label not in settings.BRAND_APPS:
            return "default"
        alias = brand_db()
        instance = hints.get("instance")
        owner = instance._state.db if instance is not None else None
        if owner and owner != alias:
            raise BrandContextError(f"Record from {owner} used while {alias} is active.")
        return alias

    def db_for_read(self, model, **hints):
        return self._route(model, hints)

    def db_for_write(self, model, **hints):
        return self._route(model, hints)

    def allow_relation(self, a, b, **hints):
        return a._state.db == b._state.db

    def allow_migrate(self, db, app_label, **hints):
        return (app_label in settings.BRAND_APPS) == db.startswith("brand_")
