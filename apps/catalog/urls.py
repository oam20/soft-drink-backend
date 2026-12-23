from apps.catalog.views import (
    PincodeLookupView,
    PublicProductDetailView,
    PublicProductListView,
)
from shared.urls import flex_path

urlpatterns = [
    flex_path("products", PublicProductListView.as_view(), name="catalog-products"),
    flex_path(
        "products/<str:slug>",
        PublicProductDetailView.as_view(),
        name="catalog-product-detail",
    ),
    flex_path(
        "pincodes/<str:pincode>",
        PincodeLookupView.as_view(),
        name="catalog-pincode-lookup",
    ),
]
