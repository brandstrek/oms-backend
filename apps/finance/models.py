from django.db import models


class Expense(models.Model):
    class Category(models.TextChoices):
        ADVERTISING = "Advertising"
        PAYROLL = "Payroll"
        RENT = "Rent"
        PACKAGING = "Packaging"
        UTILITIES = "Utilities"
        SOFTWARE = "Software"
        TRANSPORT = "Transport"
        LEGAL = "Legal and registration"
        DEPOSIT = "Deposits"
        WALLET = "Courier wallet"
        OTHER = "Other"

    id = models.CharField(primary_key=True, max_length=64)
    spent = models.DateField(db_index=True)
    category = models.CharField(max_length=24, choices=Category)
    memo = models.CharField(max_length=200)
    amount = models.BigIntegerField(help_text="Paise")
    voided = models.BooleanField(default=False)
    created_at = models.DateTimeField()

    class Meta:
        ordering = ["-spent", "-created_at"]


# Money that leaves the bank but is not a cost: a deposit comes back, and wallet money is
# counted as the courier fee of each order.
NOT_COSTS = [Expense.Category.DEPOSIT, Expense.Category.WALLET]


class Capital(models.Model):
    """Owner money put into the business, or taken out as a negative amount."""

    id = models.CharField(primary_key=True, max_length=64)
    day = models.DateField(db_index=True)
    amount = models.BigIntegerField(help_text="Paise")
    memo = models.CharField(max_length=200)
    voided = models.BooleanField(default=False)
    created_at = models.DateTimeField()

    class Meta:
        ordering = ["-day", "-created_at"]


class InvoiceSeries(models.Model):
    """The last invoice number of each Indian financial year."""

    year = models.CharField(primary_key=True, max_length=4)  # "2627" for April 2026 to March 2027
    last = models.PositiveIntegerField(default=0)


class Policy(models.Model):
    """Tax, forecast and COD review rules. One row per brand database."""

    id = models.PositiveSmallIntegerField(primary_key=True, default=1)
    tax_rate = models.DecimalField(max_digits=5, decimal_places=2, default=18)
    tax_state = models.CharField(max_length=24, default="Kerala")
    tax_hsn = models.CharField(max_length=24, blank=True)
    # Without a GSTIN the business may not charge GST, so invoices show no tax.
    tax_registration = models.CharField(max_length=24, blank=True)
    legal_name = models.CharField(max_length=120, blank=True)
    address = models.CharField(max_length=300, blank=True)
    forecast_days = models.PositiveSmallIntegerField(default=30)
    lead_days = models.PositiveSmallIntegerField(default=7)
    buffer_days = models.PositiveSmallIntegerField(default=5)
    high_cod = models.BigIntegerField(default=250000, help_text="Paise")


class DailyReport(models.Model):
    date = models.DateField(primary_key=True)
    closed = models.BooleanField(default=False)
    data = models.JSONField()
    created_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-date"]
