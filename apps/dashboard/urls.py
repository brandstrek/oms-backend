from django.urls import include, path, re_path

from . import api, views

# JSON for the React dashboard in frontend/.
data = [
    path("session", api.session),
    path("login", api.login),
    path("logout", api.logout),
    path("brand", api.choose_brand),
    path("password", api.password),
    path("factor", api.factor),
    path("factor/setup", api.factor_setup),
    path("pages/<slug:name>", api.page),
    path("portfolio", api.portfolio),
    path("orders/<slug:order_id>", api.order),
    path("orders/<slug:order_id>/rates", api.rates),
    path("actions/<slug:name>", api.act),
    path("views", api.save_view),
    path("staff", api.create_staff),
    path("upload", api.upload),
    path("device/<slug:mode>", api.device),
]
urlpatterns = [
    path("api/dashboard/", include(data)),
    path("", views.home, name="home"),
    # Every address under /app/ belongs to the React router.
    re_path(r"^app/(?P<path>.*)$", views.app, name="app"),
    path("admin", views.old_bookmark),
    path("staff", views.old_bookmark),
    path("media/<slug:asset_id>", views.media, name="media"),
    path("document/<slug:kind>/<str:key>/", views.document, name="document"),
    path("export/<slug:name>.<slug:kind>", views.download, name="export"),
    path("sw.js", views.service_worker, name="sw"),
    path("manifest.webmanifest", views.manifest, name="manifest"),
    path("offline/", views.offline, name="offline"),
]
