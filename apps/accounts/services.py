import re
import secrets
import time

import pyotp
from django.conf import settings
from django.contrib.auth import authenticate
from django.db import transaction
from django.db.models import F

from apps.brands.models import Brand, Membership
from core.actors import Actor
from core.crypto import keyed_digest, seal, unseal
from core.errors import OmsError, check
from core.ratelimit import limit

from .models import SecondFactor, SecurityEvent, User


def actor_of(user: User, role: str) -> Actor:
    return Actor(str(user.pk), user.display_name or user.username, role)


def membership_for(user, brand: str) -> Actor | None:
    m = Membership.objects.filter(
        user=user, brand_id=brand, active=True, brand__active=True, user__is_active=True
    ).first()
    return actor_of(user, m.role) if m else None


def brands_for(user) -> list[Brand]:
    return list(
        Brand.objects.filter(pk__in=settings.BRAND_SLUGS, active=True, memberships__user=user,
                             memberships__active=True)
        .order_by("pk").distinct()
    )  # fmt: skip


def has_factor(user) -> bool:
    return SecondFactor.objects.filter(user=user).exists()


def sign_in(request, username: str, password: str, address: str) -> User:
    """Check the password. Limits apply to the account and to the network address."""
    limit(f"login:user:{username.lower()}", 10, 300)
    limit(f"login:address:{address}", 40, 300)
    user = authenticate(request, username=username, password=password)
    if not isinstance(user, User):
        known = User.objects.filter(username=username).first()
        SecurityEvent.objects.create(user=known, event="Failed sign-in")
        raise OmsError("Check your username and password.")
    return user


def _step(secret: str, code: str, last: int) -> int:
    totp, now = pyotp.TOTP(secret), int(time.time()) // 30
    for step in (now, now - 1, now + 1):
        if step > last and secrets.compare_digest(totp.generate_otp(step), code):
            return step
    raise OmsError("Invalid or previously used code. Wait for the next code and retry.")


def verify_factor(user: User, code: str) -> None:
    """Accept a TOTP code once, or consume one recovery code."""
    limit(f"factor:{user.pk}", 10, 300)
    code = code.strip().upper().replace(" ", "")
    with transaction.atomic():
        factor = SecondFactor.objects.select_for_update().get(user=user)
        if re.fullmatch(r"[0-9]{6}", code):
            factor.last_step = _step(unseal("totp", factor.secret), code, factor.last_step)
        else:
            digest = keyed_digest("recovery", f"{user.pk}:{code}")
            check(digest in factor.recovery, "Use a valid authenticator or recovery code.")
            factor.recovery.remove(digest)
        factor.save()


def new_secret() -> str:
    return pyotp.random_base32()


def provisioning_uri(user: User, secret: str) -> str:
    return pyotp.TOTP(secret).provisioning_uri(user.username, issuer_name="GoGully OMS")


def enable_factor(user: User, password: str, secret: str, code: str) -> list[str]:
    limit(f"factor:{user.pk}", 10, 300)
    check(user.check_password(password), "Check your current password.")
    check(not has_factor(user), "Already enabled.")
    step = _step(secret, code.strip(), -1)
    codes = [secrets.token_hex(8).upper() for _ in range(8)]
    with transaction.atomic():
        SecondFactor.objects.create(
            user=user, secret=seal("totp", secret), last_step=step,
            recovery=[keyed_digest("recovery", f"{user.pk}:{c}") for c in codes],
        )  # fmt: skip
        end_sessions(user)
        SecurityEvent.objects.create(user=user, event="Two-factor enabled")
    return codes


def disable_factor(user: User, password: str, code: str) -> None:
    check(user.check_password(password), "Check your current password.")
    check(has_factor(user), "Already disabled.")
    verify_factor(user, code)
    with transaction.atomic():
        SecondFactor.objects.filter(user=user).delete()
        end_sessions(user)
        SecurityEvent.objects.create(user=user, event="Two-factor disabled")


def end_sessions(user: User) -> None:
    User.objects.filter(pk=user.pk).update(session_version=F("session_version") + 1)
    user.refresh_from_db()


def create_staff(actor: Actor, *, brand: str, name: str, username: str, role: str) -> str:
    """Create a staff account and return its temporary password. It is shown once."""
    check(actor.owner, "Owner access required.")
    check(role in Membership.Role.values and role != Membership.Role.OWNER, "Choose a staff role.")
    check(not User.objects.filter(username__iexact=username).exists(), "Username is taken.")
    password = secrets.token_urlsafe(18)
    with transaction.atomic():
        user = User.objects.create_user(
            username=username, password=password, display_name=name, must_change_password=True
        )
        Membership.objects.create(user=user, brand_id=brand, role=role)
    return password


def revoke_staff(actor: Actor, *, brand: str, membership_id: int) -> str:
    check(actor.owner, "Owner access required.")
    with transaction.atomic():
        m = (
            Membership.objects.select_for_update()
            .filter(pk=membership_id, brand_id=brand, active=True)
            .exclude(role=Membership.Role.OWNER)
            .select_related("user")
            .first()
        )
        if m is None:
            raise OmsError("Access already revoked.")
        m.active = False
        m.save(update_fields=["active"])
        end_sessions(m.user)
    return f"Access revoked · {m.user.display_name}"
