from django.urls import include, path

from core import views

urlpatterns = [
    path("healthz/", views.healthz, name="healthz"),
    path("api/cron/daily", views.cron_close),
    path("", include("apps.dashboard.urls")),
    path("api/", include("apps.storefront_api.urls")),
]
