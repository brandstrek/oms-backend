import os
import shutil

import psycopg
import pytest
from django.conf import settings
from django.core.management import call_command
from django.core.management.base import CommandError

from apps.catalog.models import Product
from core.tenancy import use_brand

from .conftest import product


@pytest.mark.django_db(databases="__all__", transaction=True)
@pytest.mark.skipif(
    not shutil.which("pg_dump", path=os.environ.get("PG_BIN")), reason="Needs pg_dump. Set PG_BIN."
)
def test_backup_restores_one_brand_into_a_new_database(tmp_path):
    with use_brand("third"):
        product("oat")
    with use_brand("gogully"):
        product("bag")
    call_command("backup_databases", str(tmp_path), only="third", verbosity=0)
    [archive] = tmp_path.glob("third-*.dump")
    db = settings.DATABASES["brand_third"]
    login = {"host": db["HOST"], "port": db["PORT"], "user": db["USER"]}
    login["password"] = db["PASSWORD"]
    new = db["NAME"] + "_restored"
    try:
        call_command("restore_database", "third", str(archive), new)
        with psycopg.connect(**login, dbname=new) as c:
            assert c.execute("select slug from catalog_product").fetchall() == [("oat",)]
        with pytest.raises(CommandError, match="already exists"):
            call_command("restore_database", "third", str(archive), new)
    finally:
        with psycopg.connect(**login, dbname="postgres", autocommit=True) as c:
            c.execute(f'drop database if exists "{new}"')
    with use_brand("third"):
        assert Product.objects.count() == 1
