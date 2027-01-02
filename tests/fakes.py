"""Stand-ins for Razorpay, NimbusPost and the SMS service. Only tests may use them."""

from apps.integrations.couriers import Booking, Consignment, Parcel, Rate, Scan
from core.errors import OmsError
from core.money import rupees

# name, base fee, days, fee for each extra 500 g, heaviest parcel
SERVICES = [
    ("Delhivery", 50, 3, 18, 30000),
    ("Xpressbees", 43, 4, 20, 15000),
    ("Blue Dart", 80, 2, 30, 10000),
    ("DTDC", 59, 3, 14, 30000),
]


class FakeGateway:
    name, mode, key = "Razorpay", "test", "rzp_test_key"

    def start(self, order_id: str, amount: int) -> str:
        return "order_" + order_id[:14]

    def confirm(self, provider_order: str, payload: dict) -> str:
        if payload.get("razorpay_signature") != "good" + provider_order:
            raise OmsError("The payment could not be verified.")
        return payload["razorpay_payment_id"]

    def paid(self, provider_order: str) -> str | None:
        return None

    def event(self, body: bytes, signature: str) -> tuple[str, str] | None:
        raise NotImplementedError


class FakeCourier:
    name, live = "nimbuspost", True

    def __init__(self) -> None:
        self.booked: dict[str, Booking] = {}
        self.scans: list[Scan] = []
        self.told: list[tuple] = []

    def describe(self) -> str:
        return "4 couriers."

    def rates(self, parcel: Parcel, pin: str, cod: bool, value: int) -> list[Rate]:
        slabs = -(-parcel.chargeable // 500) - 1
        near = pin[:2] in {"67", "68", "69"}
        return [
            Rate(name, rupees(base + slabs * extra + 15 * cod + 22 * (not near)),
                 days + 2 * (not near))
            for name, base, days, extra, heaviest in SERVICES
            if parcel.chargeable <= heaviest
        ]  # fmt: skip

    def find(self, reference: str) -> Booking | None:
        return self.booked.get(reference)

    def book(self, c: Consignment, rate: Rate) -> Booking:
        assert c.reference not in self.booked, "Booked twice"
        done = Booking("NP" + c.reference, rate.name, "ORD-" + c.reference, rate.fee)
        self.booked[c.reference] = done
        return done

    def cancel(self, awb: str) -> None:
        del self.booked[awb.removeprefix("NP")]

    def pickup(self, order: str, day) -> None:
        self.told.append(("pickup", order, day))

    def labels(self, orders: list[str]) -> str:
        return "https://files.example/" + ",".join(orders)

    def after_failure(self, awb: str, action: str, note: str) -> None:
        self.told.append((action, awb, note))

    def track(self, awbs: list[str]) -> list[Scan]:
        return self.scans


class FakeSms:
    def __init__(self) -> None:
        self.sent: list[tuple[str, str]] = []
        self.broken = False

    def send(self, phone: str, text: str) -> None:
        if self.broken:
            raise OSError("The service is down.")
        self.sent.append((phone, text))
