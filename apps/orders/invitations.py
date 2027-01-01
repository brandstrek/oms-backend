"""Private order links. An invited customer orders one item and pays in full on delivery."""

import hashlib
import re
from datetime import timedelta

from django.conf import settings
from django.db.models import Q
from django.utils import timezone

from apps.catalog.models import Product
from apps.inventory.services import lock_stock
from core.actors import STOREFRONT, Actor
from core.crypto import keyed_digest
from core.errors import OmsError, check
from core.money import whole
from core.ratelimit import limit
from core.tenancy import brand_atomic, require_brand

from .models import Invitation, Order
from .services import Quote, QuotedLine, _create, _release

VALID = timedelta(hours=48)
INVALID = "This invitation is invalid or expired. Contact GoGully."


def token(invitation: Invitation) -> str:
    """The secret part of the link. It is computed again when needed and never stored."""
    return keyed_digest("invitation", str(invitation.pk))[:48]


def _digest(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


def link(invitation: Invitation) -> str:
    """The secret follows #, so browsers never send it to a server or in a referrer."""
    return f"{settings.STOREFRONT_URL.rstrip('/')}/private-order#{token(invitation)}"


def invite(actor: Actor, *, slug: str, phone: str) -> str:
    check(actor.owner, "Owner access required.")
    product = Product.objects.filter(slug=slug, archived=False).select_related("stock").first()
    if product is None:
        raise OmsError("Unknown product.")
    check(product.stock.available > 0, "This product is sold out.")
    now = timezone.now()
    found = Invitation(
        product=product, price=product.price, phone=phone, created_by=actor.name,
        created_at=now, expires_at=now + VALID,
    )  # fmt: skip
    found.digest = _digest(token(found))
    found.save()
    return "Private link created. Copy it from the list."


def revoke(actor: Actor, *, invitation_id: str) -> str:
    check(actor.owner, "Owner access required.")
    changed = Invitation.objects.filter(pk=invitation_id, order=None, revoked_at=None).update(
        revoked_at=timezone.now()
    )
    check(changed, "This link was already used or withdrawn.")
    return "Private link withdrawn."


def _find(secret: str) -> Invitation:
    check(re.fullmatch(r"[a-f0-9]{48}", secret), INVALID)
    limit(f"{require_brand()}:invitation:{_digest(secret)}", 60, 600)
    usable = Q(revoked_at=None) & (Q(expires_at__gt=timezone.now()) | Q(order__isnull=False))
    found = Invitation.objects.filter(usable, digest=_digest(secret)).first()
    if found is None:
        raise OmsError(INVALID)
    return found


def _view(invitation: Invitation) -> dict:
    p, order = invitation.product, invitation.order
    data = {
        "offer": {"title": str(p), "slug": p.slug, "price": whole(invitation.price),
                  "image": p.images[0]},
        "ref": order.reference if order else "", "placed": order is not None,
    }  # fmt: skip
    return data | ({"id": order.id} if order else {})


def view(secret: str) -> dict:
    return _view(_find(secret))


def place(secret: str, *, address: dict, price: int) -> dict:
    """Place the order once. A repeated request returns the same order."""
    found = _find(secret)
    with brand_atomic():
        found = Invitation.objects.select_for_update().get(pk=found.pk)
        if found.order_id:
            return _view(found)
        check(found.revoked_at is None and found.expires_at > timezone.now(), INVALID)
        check(address["phone"] == found.phone,
              "Enter the mobile number that received this invitation.")  # fmt: skip
        check(price == found.price, "Review your full cash on delivery total.")
        stock = lock_stock([found.product_id])
        check(stock[found.product_id].available > 0,
              "This bag is sold out now. Please contact GoGully.")  # fmt: skip
        line = QuotedLine(found.product, 1, found.price, str(found.product))
        order = _create(STOREFRONT, Quote([line], "", 0, found.price, 0), address, stock,
                        request=f"invitation-{found.pk}")  # fmt: skip
        _release(order, Order.Payment.COD, STOREFRONT)
        found.order = order
        found.save(update_fields=["order"])
    return _view(found)
