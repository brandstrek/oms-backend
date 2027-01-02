"""NimbusPost Partner API v2. https://api-v2.nimbuspost.com/docs/reference/v2"""

import json
import logging
import re
from contextlib import contextmanager
from datetime import date, datetime
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener

from django.core.cache import cache

from core.errors import OmsError, check
from core.tenancy import require_brand

from .couriers import Booking, Consignment, Parcel, Rate, Scan

log = logging.getLogger(__name__)
API = "https://api-v2.nimbuspost.com/v2/"
SECONDS = 15
NOT_BOOKED = {"", "draft", "created", "cancelled", "cancellation_requested"}


class _NoRedirect(HTTPRedirectHandler):
    """A redirect would send the secret to another address."""

    def redirect_request(self, *args, **kwargs):
        return None


urlopen = build_opener(_NoRedirect).open


def _paise(value) -> int | None:
    return None if value is None else round(float(value) * 100)


def _day(value) -> date | None:
    try:
        return date.fromisoformat(value or "")
    except ValueError:
        return None


def _moment(value) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


def _remembered(name: str):
    """The cache only saves a call. Work goes on when its server is down."""
    try:
        return cache.get(name)
    except Exception:
        log.exception("The cache did not answer. Check REDIS_URL.")
        return None


def _remember(name: str, value) -> None:
    try:
        cache.set(name, value, 3600)
    except Exception:
        log.exception("The cache did not answer. Check REDIS_URL.")


@contextmanager
def _reading(what: str):
    """Explain an answer of an unknown shape, and log where it broke."""
    try:
        yield
    except (KeyError, TypeError, ValueError, AttributeError):
        log.exception("NimbusPost sent an unknown answer to %s", what)
        raise OmsError(f"NimbusPost sent an unknown answer about {what}.") from None


def _refusal(status: int, detail: str) -> str:
    if status == 401:
        return "NimbusPost refused the key. Check the key, secret, expiry and allowed IP addresses."
    if status == 403:
        return "This NimbusPost key may not do that. Use a B2C key with the admin role."
    if status == 429:
        return "NimbusPost allows 60 requests a minute. Wait a minute, then try again."
    if status >= 500 or not detail:
        return "NimbusPost has a problem now. Try again later."
    return f"NimbusPost refused: {detail[:200]}"


class NimbusPost:
    name = "nimbuspost"

    def __init__(self, key: str, secret: str, warehouse: str = "", live: bool = False) -> None:
        self._headers = {"x-api-key": key, "x-api-secret": secret, "Accept": "application/json"}
        self._warehouse, self.live = warehouse, live

    def _call(self, path: str, body: dict | None = None):
        headers = self._headers | ({"Content-Type": "application/json"} if body else {})
        request = Request(  # noqa: S310 - the address is always https.
            API + path, data=json.dumps(body).encode() if body else None, headers=headers
        )
        what = path.split("?")[0].split("/")[0]
        try:
            with urlopen(request, timeout=SECONDS) as response:
                answer = json.load(response)
            check(answer["success"] is True, "NimbusPost sent an unknown answer.")
            return answer["data"]
        except HTTPError as e:
            try:
                error = json.loads(e.read())["error"]
            except (ValueError, KeyError, TypeError, OSError):
                error = {}
            log.error("NimbusPost refused %s: %s %s", what, e.code, error.get("code", ""))
            raise OmsError(_refusal(e.code, str(error.get("detail") or ""))) from None
        except (URLError, OSError, ValueError, KeyError, TypeError) as e:
            log.error("NimbusPost did not answer %s: %s", what, type(e).__name__)
        raise OmsError("NimbusPost did not answer. Try again. A repeated try never books twice.")

    def _pickup_place(self) -> tuple[str, str]:
        """ID and PIN code of the pickup warehouse: the chosen one, or the primary one."""
        name = f"nimbus-warehouse:{require_brand()}:{self._warehouse}"
        found = _remembered(name)
        if found is None:
            warehouses = self._call("warehouses?limit=100")
            with _reading("warehouses"):
                for w in warehouses:
                    if self._warehouse in {"", w["warehouse_id"], w.get("warehouse_code")}:
                        check(w.get("status", "active") == "active",
                              "The NimbusPost pickup warehouse is not active.")  # fmt: skip
                        found = (w["warehouse_id"], str(w["address"]["pincode"]))
                        break
            check(found, "NimbusPost has no such pickup warehouse. Check NIMBUS_WAREHOUSE.")
            _remember(name, found)
        return found

    def describe(self) -> str:
        """Prove that the key works, without changing anything."""
        couriers = self._call("couriers")
        rows = couriers if isinstance(couriers, list) else couriers.get("couriers", [])
        warehouse, pin = self._pickup_place()
        return f"{len(rows)} couriers. Pickup from {warehouse}, PIN {pin}."

    def rates(self, parcel: Parcel, pin: str, cod: bool, value: int) -> list[Rate]:
        found = self._call("serviceability", {
            "pickupPincode": self._pickup_place()[1], "deliveryPincode": pin,
            "paymentMode": "cod" if cod else "prepaid", "orderValuePaise": value,
            "packages": [{"weight": parcel.grams, "length": parcel.length,
                          "width": parcel.width, "height": parcel.height}],
        })  # fmt: skip
        best: dict[str, Rate] = {}
        with _reading("courier prices"):
            for c in found.get("available") or []:
                fee = (c.get("result") or {}).get("totalPaise")
                if fee is None:  # A courier without a price cannot be compared or booked.
                    continue
                name = (c.get("courierDisplayName") or c["courierName"])[:60]
                rate = Rate(name, fee, c.get("tatDays"), c["courierId"])
                if name not in best or rate.fee < best[name].fee:
                    best[name] = rate
        return list(best.values())

    def find(self, reference: str) -> Booking | None:
        for o in self._call("orders?" + urlencode({"order_number": reference, "limit": 5})):
            s = o.get("shipment") or {}
            if s.get("awb") and o.get("order_status", "") not in NOT_BOOKED:
                return Booking(s["awb"], s.get("courier_name") or "Other", o["order_id"],
                               _paise(s.get("amount")), o.get("trackingUrl") or "")  # fmt: skip
        return None

    def book(self, c: Consignment, rate: Rate) -> Booking:
        """Create the order, then book it. An order that is not booked yet is only updated."""
        a = c.address
        body: dict = {
            "order_number": c.reference, "order_type": "b2c",
            "payment_mode": "cod" if c.balance else "prepaid",
            "order_amount": c.total / 100, "warehouse_id": self._pickup_place()[0],
            "shipping_address": {
                "name": a["name"], "phone": int(a["phone"]), "address": a["street"],
                "city": a["city"], "state": a["state"], "pincode": int(a["pin"]),
                "country": "India",
            },
            "items": [{"name": title, "sku": sku, "qty": n, "price": price / 100}
                      for title, sku, n, price in c.items],
            "package": {"weight": c.parcel.grams / 1000, "length": c.parcel.length,
                        "width": c.parcel.width, "height": c.parcel.height},
        }  # fmt: skip
        if c.balance:
            body["order_collectable_amount"] = c.balance / 100
        if a.get("email"):
            body["shipping_address"]["email"] = a["email"]
        order = self._call("orders", body)["order_id"]
        done = self._call("shipments/book", {"order_id": order, "courier_id": rate.code})
        check(done.get("awb"), "NimbusPost gave no AWB. Try again.")
        fee = _paise((done.get("price") or {}).get("total"))
        return Booking(done["awb"], rate.name, order, rate.fee if fee is None else fee,
                       done.get("tracking_url") or "", _day(done.get("pickup_date")))  # fmt: skip

    def cancel(self, awb: str) -> None:
        self._call("shipments/cancel", {"awb": awb, "reason": "Cancelled by the seller"})

    def pickup(self, order: str, day: date) -> None:
        done = self._call("shipments/pickup", {"order_id": order, "pickup_date": day.isoformat()})
        check(done.get("courier_scheduled"), "The courier declined this pickup. Try another date.")

    def labels(self, orders: list[str]) -> str:
        url = self._call("shipments/labels", {"order_ids": orders})["url"]
        check(re.match(r"https://", url), "NimbusPost sent no label.")
        return url

    def after_failure(self, awb: str, action: str, note: str) -> None:
        self._call(f"ndr/{quote(awb, safe='')}/action", {"action": action, "remarks": note[:500]})

    def track(self, awbs: list[str]) -> list[Scan]:
        scans = []
        for start in range(0, len(awbs), 100):
            found = self._call("tracking/bulk", {"awbs": awbs[start : start + 100]})["found"]
            for row in found:
                m = row.get("milestones") or {}
                scans.append(Scan(row["shipment"]["awb"], row["orderStatus"],
                                  m.get("latestNdrReason") or "",
                                  _moment(m.get("latestNdrAt"))))  # fmt: skip
        return scans
