import psycopg
from django.conf import settings
from django.core.management.base import BaseCommand
from psycopg import sql


class Command(BaseCommand):
    help = "Create missing databases on the configured servers. Existing ones are not changed."

    def handle(self, *args, **options):
        for alias, db in settings.DATABASES.items():
            with psycopg.connect(
                host=db["HOST"], port=db["PORT"], user=db["USER"],
                password=db["PASSWORD"] or None, dbname="postgres", autocommit=True,
            ) as c:  # fmt: skip
                if c.execute("SELECT 1 FROM pg_database WHERE datname=%s", [db["NAME"]]).fetchone():
                    self.stdout.write(f"{alias}: exists")
                    continue
                c.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(db["NAME"])))
                self.stdout.write(f"{alias}: created")
