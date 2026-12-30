from django.urls import path
from drf_spectacular.views import SpectacularAPIView

from . import views

urlpatterns = [
    path("store", views.store),
    path("channel", views.channel),
    path("webhooks/razorpay/<slug:brand>", views.razorpay),
    path("v1/products", views.ProductsV1.as_view()),
    path("v1/quotes", views.QuotesV1.as_view()),
    path("v1/orders", views.OrdersV1.as_view()),
    path("v1/orders/<str:order_id>", views.OrderV1.as_view()),
    path("v1/schema", SpectacularAPIView.as_view(), name="schema"),
]
