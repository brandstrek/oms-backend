from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Migrate the control database, then each brand database. Every brand runs separately."

    def add_arguments(self, parser):
        parser.add_argument("--brand", choices=settings.BRAND_SLUGS, help="Migrate one brand only")

    def handle(self, *args, brand=None, verbosity=1, **options):
        targets = [f"brand_{b}" for b in ([brand] if brand else settings.BRAND_SLUGS)]
        for alias in targets if brand else ["default", *targets]:
            self.stdout.write(f"Migrating {alias}")
            call_command("migrate", database=alias, interactive=False, verbosity=verbosity)
