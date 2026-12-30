import pytest
from django.db import connections

from apps.accounts.models import User
from apps.catalog.models import Product
from apps.orders.models import Order
from core.tasks import brand_job, fan_out
from core.tenancy import BrandContextError, brand_atomic, brand_db, current_brand, use_brand

from .conftest import place, product

pytestmark = pytest.mark.django_db(databases="__all__")


def test_no_brand_means_no_data():
    with pytest.raises(BrandContextError):
        Product.objects.count()
    with pytest.raises(BrandContextError):
        brand_db()
    with pytest.raises(BrandContextError), use_brand("other"):
        pass


def test_brands_never_share_rows():
    for b in ("gogully", "second"):
        with use_brand(b):
            product("bag", stock=5 if b == "gogully" else 7)
    with use_brand("gogully"):
        place()
    with use_brand("second"):
        assert Order.objects.count() == 0
        assert Product.objects.get().stock.available == 7
    with use_brand("third"):
        assert not Product.objects.exists()
    assert current_brand() is None


def test_record_from_another_brand_is_rejected():
    with use_brand("gogully"):
        p = product("bag")
    with use_brand("second"), pytest.raises(BrandContextError):
        p.save()
    with use_brand("second"), pytest.raises(BrandContextError):
        list(p.movements.all())


@pytest.mark.django_db(transaction=True, databases="__all__")
def test_brand_cannot_change_inside_a_transaction():
    with (
        use_brand("gogully"),
        brand_atomic(),
        pytest.raises(BrandContextError),
        use_brand("second"),
    ):
        pass


def test_tables_exist_only_where_they_belong():
    control = set(connections["default"].introspection.table_names())
    brand = set(connections["brand_gogully"].introspection.table_names())
    assert "accounts_user" in control and "orders_order" not in control
    assert "orders_order" in brand and "accounts_user" not in brand
    assert control & brand == {"django_migrations"}


def test_control_data_needs_no_brand():
    assert User.objects.count() == 0


def test_jobs_run_for_every_brand_and_only_once():
    from apps.finance.models import DailyReport

    fan_out("daily_close")
    brand_job("second", "daily_close")
    for b in ("gogully", "second", "third"):
        with use_brand(b):
            assert DailyReport.objects.get().closed
