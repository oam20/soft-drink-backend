from django.conf import settings
from django.urls import include, path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView

from apps.catalog.views import (
    AdminContactDetailView,
    AdminContactListView,
    AdminStoresListView,
    ContactSubmitView,
    PincodeLookupView,
    PublicProductDetailView,
    PublicProductListView,
    StoreDetailView,
    StoresListCreateView,
)
from apps.payments.views import RazorpayWebhookView
from shared.urls import flex_path
from shared.views import HealthzView, ReadyzView

PREFIX = settings.API_PREFIX

api_v1_patterns = [
    flex_path("healthz", HealthzView.as_view(), name="healthz"),
    flex_path("readyz", ReadyzView.as_view(), name="readyz"),
    # OpenAPI schema & Swagger UI
    flex_path("schema", SpectacularAPIView.as_view(), name="openapi-schema"),
    flex_path("docs", SpectacularSwaggerView.as_view(url_name="openapi-schema"), name="swagger-ui"),
    # Modular domain endpoints
    path("auth/", include("apps.customauth.urls")),
    path("authz/", include("apps.authorization.urls")),
    path("account/", include("apps.customers.urls")),
    path("catalog/", include("apps.catalog.urls")),
    path("cart/", include("apps.cart.urls")),
    path("checkout/", include("apps.checkout.urls")),
    path("payments/", include("apps.payments.urls")),
    path("orders/", include("apps.orders.urls")),
    path("fulfillment/", include("apps.fulfillment.urls")),
    path("admin/", include("config.admin_urls")),
    # Compatibility routes matching existing frontend endpoints
    path("me/", include("apps.customers.urls")),
    flex_path("products", PublicProductListView.as_view(), name="compat-products"),
    flex_path("products/<str:slug>", PublicProductDetailView.as_view(), name="compat-product-detail"),
    flex_path("pincodes/<str:pincode>", PincodeLookupView.as_view(), name="compat-pincode"),
    flex_path("stores", StoresListCreateView.as_view(), name="stores-list-create"),
    flex_path("stores/admin/all", AdminStoresListView.as_view(), name="stores-admin-all"),
    flex_path("stores/<uuid:store_id>", StoreDetailView.as_view(), name="stores-detail"),
    flex_path("contact", ContactSubmitView.as_view(), name="contact-submit"),
    flex_path("contact/admin/messages", AdminContactListView.as_view(), name="contact-admin-list"),
    flex_path(
        "contact/admin/messages/<uuid:message_id>",
        AdminContactDetailView.as_view(),
        name="contact-admin-detail",
    ),
    flex_path("webhooks/razorpay", RazorpayWebhookView.as_view(), name="razorpay-webhook"),
]

# Handle bare /api/v1/cart, /api/v1/checkout, /api/v1/orders, /api/v1/me, /api/v1/account without trailing slash
from apps.cart.views import CartView  # noqa: E402
from apps.checkout.views import CheckoutView  # noqa: E402
from apps.customers.views import MeView  # noqa: E402
from apps.orders.views import OrderListView  # noqa: E402

api_v1_patterns.extend(
    [
        flex_path("me", MeView.as_view(), name="compat-me-bare"),
        flex_path("account", MeView.as_view(), name="compat-account-bare"),
        flex_path("cart", CartView.as_view(), name="compat-cart-bare"),
        flex_path("checkout", CheckoutView.as_view(), name="compat-checkout-bare"),
        flex_path("orders", OrderListView.as_view(), name="compat-orders-bare"),
    ]
)

urlpatterns = [
    path(f"{PREFIX}/", include(api_v1_patterns)),
]
