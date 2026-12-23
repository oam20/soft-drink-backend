from apps.fulfillment.views import AdminShipmentCreateView
from shared.urls import flex_path

urlpatterns = [
    flex_path(
        "orders/<str:order_no>/shipments",
        AdminShipmentCreateView.as_view(),
        name="fulfillment-shipments",
    ),
]
