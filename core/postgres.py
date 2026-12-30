"""Run the PostgreSQL client programs against one configured database."""

import os
import shutil
import subprocess

from django.conf import settings
from django.core.management.base import CommandError


def target(name: str) -> str:
    return "default" if name == "control" else f"brand_{name}"


def run(program: str, alias: str, *args: str, database: str = "") -> str:
    """The password travels in the environment. It never appears in the process list."""
    folder = os.environ.get("PG_BIN")
    found = shutil.which(program, path=folder) if folder else shutil.which(program)
    if not found:
        raise CommandError(f"{program} was not found. Install it or set PG_BIN to its folder.")
    db = settings.DATABASES[alias]
    env = os.environ | {
        "PGHOST": db["HOST"], "PGPORT": db["PORT"], "PGUSER": db["USER"],
        "PGPASSWORD": db["PASSWORD"], "PGDATABASE": database or db["NAME"],
    }  # fmt: skip
    if mode := db["OPTIONS"].get("sslmode"):
        env["PGSSLMODE"] = mode
    done = subprocess.run(  # noqa: S603 - fixed programs, no shell
        [found, *args], env=env, capture_output=True, text=True, check=False
    )
    if done.returncode:
        raise CommandError(f"{program} failed: {done.stderr.strip()[-800:]}")
    return done.stdout
