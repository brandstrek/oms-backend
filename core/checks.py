from django.conf import settings
from django.core.checks import Error, register


@register()
def channel_keys(app_configs, **kwargs):
    keys = [k for k in settings.CHANNEL_KEYS.values() if k]
    if any(len(k) < 32 for k in keys) or len(set(keys)) != len(keys):
        return [Error("Channel keys must be distinct and have 32 or more characters.",
                      id="oms.E001")]  # fmt: skip
    return []
