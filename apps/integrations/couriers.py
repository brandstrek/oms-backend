"""Courier booking. Without NimbusPost keys, staff enter each booking by hand."""

from dataclasses import dataclass
from datetime import date, datetime
from typing import Protocol

from django.conf import settings

from core.errors import check
from core.tenancy import require_brand

PARTNERS = ["Delhivery", "Xpressbees", "Blue Dart", "DTDC", "Ekart", "Shadowfax", "Amazon"]
SERVICE_NAMES = [*PARTNERS, "Other"]
# Couriers that staff may choose when they enter a booking themselves.
COURIERS = [*PARTNERS, "Ecom Express", "India Post", "Other"]
RULES = ["Balanced", "Cheapest", "Fastest", "Delivery success", "Lowest RTO", *PARTNERS]


def partner(service: str) -> str:
    """The company behind a service: "Delhivery Surface 2 KG" belongs to Delhivery."""
    plain = service.lower().replace(" ", "")
    return next((p for p in PARTNERS if p.lower().replace(" ", "") in plain), "Other")


@dataclass(frozen=True)
class Parcel:
    grams: int
    length: int
    width: int
    height: int

    @property
    def volumetric(self) -> int:
        return -(-self.length * self.width * self.height // 5)

    @property
    def chargeable(self) -> int:
        return max(self.grams, self.volumetric)


@dataclass(frozen=True)
class Rate:
    name: str
    fee: int  # paise
    days: int | None
    code: str = ""  # The provider's ID of the service


@dataclass(frozen=True)
class Consignment:
    """What the courier must know about an order. Amounts are in paise."""

    reference: str
    address: dict
    items: list[tuple[str, str, int, int]]  # title, SKU, quantity, price
    total: int
    balance: int
    parcel: Parcel


@dataclass(frozen=True)
class Booking:
    awb: str
    courier: str
    order: str  # The provider's ID of the order
    fee: int | None
    link: str = ""
    pickup: date | None = None


@dataclass(frozen=True)
class Scan:
    awb: str
    status: str
    reason: str = ""
    failed_at: datetime | None = None


class CourierProvider(Protocol):
    name: str
    live: bool  # Whether the owner allows real bookings.

    def describe(self) -> str: ...
    def rates(self, parcel: Parcel, pin: str, cod: bool, value: int) -> list[Rate]: ...
    def find(self, reference: str) -> Booking | None:
        """The active booking of an order. It answers what a lost reply left open."""
        ...

    def book(self, c: Consignment, rate: Rate) -> Booking: ...
    def cancel(self, awb: str) -> None: ...
    def pickup(self, order: str, day: date) -> None: ...
    def labels(self, orders: list[str]) -> str:
        """The address of one PDF with the labels."""
        ...

    def after_failure(self, awb: str, action: str, note: str) -> None:
        """Answer a failed delivery. The action is reattempt or rto."""
        ...

    def track(self, awbs: list[str]) -> list[Scan]: ...


def courier_provider() -> CourierProvider | None:
    """The connected service. None means that staff book on the courier's own site."""
    from .nimbuspost import NimbusPost

    keys = settings.NIMBUS[require_brand()]
    return NimbusPost(**keys) if keys["key"] and keys["secret"] else None


def refuse_if_booked(reference: str) -> None:
    """A lost reply can hide a paid booking. Look before the order goes another way."""
    provider = courier_provider()
    if provider and provider.live:
        check(
            provider.find(reference) is None,
            "NimbusPost already booked this order. Press Book to save that booking first.",
        )
