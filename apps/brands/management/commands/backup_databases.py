from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand
from django.utils import timezone

from core.postgres import run, target


class Command(BaseCommand):
    help = "Write one pg_dump archive for the control database and for each brand."

    def add_arguments(self, parser):
        parser.add_argument("folder", type=Path)
        parser.add_argument("--only", choices=["control", *settings.BRAND_SLUGS])

    def handle(self, *args, folder: Path, only, **options):
        folder.mkdir(parents=True, exist_ok=True)
        stamp = timezone.now().strftime("%Y%m%dT%H%M%SZ")
        for name in [only] if only else ["control", *settings.BRAND_SLUGS]:
            path = folder / f"{name}-{stamp}.dump"
            partial = path.with_suffix(".partial")
            run("pg_dump", target(name), "--format=custom", "--no-owner", "--no-privileges",
                f"--file={partial}")  # fmt: skip
            run("pg_restore", target(name), "--list", str(partial))  # Readable archive?
            partial.rename(path)
            self.stdout.write(f"{name}: {path} ({path.stat().st_size} bytes)")
