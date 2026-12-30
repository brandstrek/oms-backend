import getpass
import os

from django.conf import settings
from django.contrib.auth.password_validation import validate_password
from django.core.management.base import BaseCommand
from django.db import transaction

from apps.accounts.models import User
from apps.brands.models import Brand, Membership

NAMES = {"gogully": "GoGully"}


class Command(BaseCommand):
    help = "Register the configured brands and create an owner. Reads OWNER_PASSWORD or asks."

    def add_arguments(self, parser):
        parser.add_argument("username")
        parser.add_argument("--name", default="Owner")

    @transaction.atomic
    def handle(self, *args, username, name, **options):
        for slug in settings.BRAND_SLUGS:
            label = NAMES.get(slug, slug.replace("_", " ").title())
            Brand.objects.get_or_create(slug=slug, defaults={"name": label})
        user = User.objects.filter(username=username).first()
        if user is None:
            password = os.environ.get("OWNER_PASSWORD") or getpass.getpass("Owner password: ")
            user = User(username=username, display_name=name)
            validate_password(password, user)
            user.set_password(password)
            user.save()
        for slug in settings.BRAND_SLUGS:
            Membership.objects.get_or_create(user=user, brand_id=slug, defaults={"role": "Owner"})
        self.stdout.write(f"Owner {username} can manage: {', '.join(settings.BRAND_SLUGS)}")
