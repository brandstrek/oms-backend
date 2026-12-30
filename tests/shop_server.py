"""An OMS for the website's own tests: this project with a stand-in for Razorpay.

Run: python -m tests.shop_server 8000. It resets the stock, so use a test database only.
Create that database with the commands in README.md, up to `load_catalogue`.
"""

import os
import sys

import django
from django.core.management import execute_from_command_line

from apps.integrations import payments

from .fakes import FakeGateway

# The website's specs need these bags in stock and all others sold out.
STOCK = {"messenger": 90, "mini": 90, "tote": 90, "messenger-brown": 1}


def set_stock() -> None:
    from apps.inventory.models import StockItem
    from apps.inventory.services import correct
    from core.actors import SYSTEM
    from core.tenancy import use_brand

    with use_brand("gogully"):
        for item in StockItem.objects.select_related("product"):
            slug, left = item.product.slug, item.available
            delta = STOCK.get(slug, 0) - left
            if delta:
                correct(SYSTEM, slug=slug, delta=delta, previous=left, memo="Website tests")


def main() -> None:
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.development")
    # Replace the function before Django loads the modules that import it.
    payments.payment_gateway = FakeGateway
    django.setup()
    set_stock()
    port = sys.argv[1] if len(sys.argv) > 1 else "8000"
    execute_from_command_line(["manage.py", "runserver", port, "--noreload"])


if __name__ == "__main__":
    main()
