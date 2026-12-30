from core.tenancy import require_brand

from .models import Brand


def brand_name() -> str:
    found = Brand.objects.filter(pk=require_brand()).first()
    return found.name if found else require_brand().title()
