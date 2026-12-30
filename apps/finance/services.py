from datetime import date

from django.utils import timezone

from core.actors import Actor
from core.errors import check
from core.ids import document_id

from .models import Capital, Expense, InvoiceSeries, Policy


def policy() -> Policy:
    return Policy.objects.filter(pk=1).first() or Policy()


def tax_snapshot() -> dict:
    p = policy()
    return {
        "rate": str(p.tax_rate),
        "state": p.tax_state,
        "hsn": p.tax_hsn,
        "registration": p.tax_registration,
        "seller": p.legal_name,
        "address": p.address,
    }


def save_tax(
    actor: Actor, *, rate, state: str, hsn: str, registration: str, legal_name: str, address: str
) -> str:
    p = policy()
    p.tax_rate, p.tax_state, p.tax_hsn = rate, state, hsn
    p.tax_registration, p.legal_name, p.address = registration.upper(), legal_name, address
    p.save()
    return "Tax settings saved for future orders"


def next_invoice() -> str:
    """The next number of the financial year. Call it inside the order transaction.

    The locked row keeps numbers unique and without gaps, as GST rules require.
    """
    today = timezone.localdate()
    first = today.year - (today.month < 4)
    year = f"{first % 100:02d}{(first + 1) % 100:02d}"
    InvoiceSeries.objects.get_or_create(pk=year)
    series = InvoiceSeries.objects.select_for_update().get(pk=year)
    series.last += 1
    series.save()
    return f"INV-{year}-{series.last:05d}"


def save_rules(actor: Actor, *, days: int, lead: int, buffer: int, high: int) -> str:
    p = policy()
    p.forecast_days, p.lead_days, p.buffer_days, p.high_cod = days, lead, buffer, high
    p.save()
    return "Forecast and COD rules saved"


def add_expense(actor: Actor, *, spent: date, category: str, memo: str, amount: int) -> str:
    check(spent <= timezone.localdate(), "Use today or an earlier date.")
    Expense.objects.create(
        id=document_id("EXP"), spent=spent, category=category, memo=memo, amount=amount,
        created_at=timezone.now(),
    )  # fmt: skip
    return f"Recorded {category} · ₹{amount // 100}"


def add_capital(actor: Actor, *, day: date, direction: str, amount: int, memo: str) -> str:
    """Record owner money. It is neither a sale nor a cost."""
    check(day <= timezone.localdate(), "Use today or an earlier date.")
    Capital.objects.create(
        id=document_id("CAP"), day=day, amount=amount if direction == "in" else -amount,
        memo=memo, created_at=timezone.now(),
    )  # fmt: skip
    return f"Recorded ₹{amount // 100} {'put in' if direction == 'in' else 'taken out'}"


def void_capital(actor: Actor, *, capital_id: str) -> str:
    check(
        Capital.objects.filter(pk=capital_id, voided=False).update(voided=True), "Already voided."
    )
    return f"Voided {capital_id}"


def void_expense(actor: Actor, *, expense_id: str) -> str:
    check(
        Expense.objects.filter(pk=expense_id, voided=False).update(voided=True), "Already voided."
    )
    return f"Voided {expense_id}"


def set_order_cost(actor: Actor, *, order_id: str, amount: int) -> str:
    from apps.orders.models import Order

    check(Order.objects.filter(pk=order_id).update(other_cost=amount), "Unknown order.")
    return f"Saved other order costs ₹{amount // 100}"
