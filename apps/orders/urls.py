from apps.orders.views import (
    GuestOrderTrackView,
    OrderCancelView,
    OrderDetailView,
    OrderInvoiceView,
    OrderListView,
    OrderReturnRequestView,
)
from shared.urls import flex_path

urlpatterns = [
    flex_path("", OrderListView.as_view(), name="orders-list"),
    flex_path("track", GuestOrderTrackView.as_view(), name="orders-track"),
    flex_path("<str:order_no>", OrderDetailView.as_view(), name="orders-detail"),
    flex_path("<str:order_no>/cancel", OrderCancelView.as_view(), name="orders-cancel"),
    flex_path("<str:order_no>/invoice", OrderInvoiceView.as_view(), name="orders-invoice"),
    flex_path(
        "<str:order_no>/return-request",
        OrderReturnRequestView.as_view(),
        name="orders-return-request",
    ),
]
