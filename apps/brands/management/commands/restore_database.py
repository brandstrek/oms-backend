import re
from pathlib import Path

import psycopg
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from psycopg import sql

from core.postgres import run, target


class Command(BaseCommand):
    help = "Restore an archive into a NEW database on the same server. Live data is not touched."

    def add_arguments(self, parser):
        parser.add_argument("name", choices=["control", *settings.BRAND_SLUGS])
        parser.add_argument("archive", type=Path)
        parser.add_argument("new_database", help="A database name that does not exist yet")

    def handle(self, *args, name, archive: Path, new_database, **options):
        if not archive.is_file():
            raise CommandError("The archive does not exist.")
        if not re.fullmatch(r"[a-z][a-z0-9_]{2,62}", new_database):
            raise CommandError("Use lowercase letters, digits and underscores.")
        db = settings.DATABASES[target(name)]
        with psycopg.connect(
            host=db["HOST"], port=db["PORT"], user=db["USER"], password=db["PASSWORD"],
            dbname=db["NAME"], autocommit=True, **db["OPTIONS"],
        ) as c:  # fmt: skip
            if c.execute("select 1 from pg_database where datname=%s", [new_database]).fetchone():
                raise CommandError(f"{new_database} already exists. Choose a new name.")
            c.execute(sql.SQL("create database {}").format(sql.Identifier(new_database)))
        run("pg_restore", target(name), "--exit-on-error", "--single-transaction", "--no-owner",
            "--no-privileges", f"--dbname={new_database}", str(archive))  # fmt: skip
        self.stdout.write(
            f"Restored into {new_database}. Check it, then point the database URL to it."
        )
