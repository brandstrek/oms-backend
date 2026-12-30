import json
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from apps.catalog.models import Product
from apps.inventory.models import StockItem
from core.money import rupees
from core.tenancy import brand_atomic, use_brand

SEED = Path(__file__).parents[2] / "seed"


class Command(BaseCommand):
    help = "Create the products of a new business. Stock starts at zero."

    def add_arguments(self, parser):
        parser.add_argument("--brand", choices=settings.BRAND_SLUGS, default="gogully")

    def handle(self, *args, brand, **options):
        folder = SEED / brand
        if not folder.is_dir():
            raise CommandError(f"There is no catalogue in {folder}.")
        products = json.loads((folder / "products.json").read_text(encoding="utf-8"))
        details = json.loads((folder / "details.json").read_text(encoding="utf-8"))
        with use_brand(brand), brand_atomic():
            if Product.objects.exists():
                self.stdout.write(f"{brand}: already has products. Nothing changed.")
                return
            for p in products:
                product = Product.objects.create(
                    slug=p["slug"], legacy_slug=p["old"], family=p["name"], name=p["name"],
                    color=p["color"], price=rupees(p["price"]),
                    original_price=rupees(p["originalPrice"]), description=p["description"],
                    features=details.get(p["slug"], p["color"]), images=p["images"],
                )  # fmt: skip
                StockItem.objects.create(product=product, available=0)
        self.stdout.write(f"{brand}: {len(products)} products. Enter their stock in the dashboard.")
