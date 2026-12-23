from apps.authorization.views import AdminAuditListView, AdminDashboardSummaryView
from apps.catalog.views import (
    AdminProductDetailView,
    AdminProductListCreateView,
    AdminProductMediaDeleteView,
    AdminProductMediaUploadView,
    AdminVariantCreateView,
    AdminVariantUpdateView,
)
from apps.customauth.admin_views import (
    AdminUserDetailView,
    AdminUserListCreateView,
    AdminUserRevokeSessionsView,
)
from apps.fulfillment.views import AdminShipmentCreateView
from apps.inventory.views import AdminInventoryMovementsView, AdminStockAdjustView
from apps.orders.views import (
    AdminOrderDetailView,
    AdminOrderListView,
    AdminOrderStatusView,
)
from apps.payments.views import AdminRefundView
from shared.urls import flex_path

urlpatterns = [
    flex_path("dashboard/summary", AdminDashboardSummaryView.as_view(), name="admin-dashboard-summary"),
    flex_path("products", AdminProductListCreateView.as_view(), name="admin-products"),
    flex_path("products/<uuid:product_id>", AdminProductDetailView.as_view(), name="admin-product-detail"),
    flex_path(
        "products/<uuid:product_id>/media/upload",
        AdminProductMediaUploadView.as_view(),
        name="admin-product-media-upload",
    ),
    flex_path(
        "products/<uuid:product_id>/media/<uuid:media_id>",
        AdminProductMediaDeleteView.as_view(),
        name="admin-product-media-delete",
    ),
    flex_path(
        "products/<uuid:product_id>/variants",
        AdminVariantCreateView.as_view(),
        name="admin-variant-create",
    ),
    flex_path(
        "variants/<uuid:variant_id>",
        AdminVariantUpdateView.as_view(),
        name="admin-variant-update",
    ),
    flex_path(
        "variants/<uuid:variant_id>/stock",
        AdminStockAdjustView.as_view(),
        name="admin-stock-adjust",
    ),
    flex_path(
        "inventory/movements",
        AdminInventoryMovementsView.as_view(),
        name="admin-inventory-movements",
    ),
    flex_path("users", AdminUserListCreateView.as_view(), name="admin-users"),
    flex_path("users/<uuid:user_id>", AdminUserDetailView.as_view(), name="admin-user-detail"),
    flex_path(
        "users/<uuid:user_id>/revoke-sessions",
        AdminUserRevokeSessionsView.as_view(),
        name="admin-user-revoke-sessions",
    ),
    flex_path("audit", AdminAuditListView.as_view(), name="admin-audit"),
    flex_path("orders", AdminOrderListView.as_view(), name="admin-orders"),
    flex_path("orders/<str:order_no>", AdminOrderDetailView.as_view(), name="admin-order-detail"),
    flex_path(
        "orders/<str:order_no>/status",
        AdminOrderStatusView.as_view(),
        name="admin-order-status",
    ),
    flex_path(
        "orders/<str:order_no>/shipments",
        AdminShipmentCreateView.as_view(),
        name="admin-order-shipments",
    ),
    flex_path(
        "orders/<str:order_no>/refund",
        AdminRefundView.as_view(),
        name="admin-order-refund",
    ),
]
