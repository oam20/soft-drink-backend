from apps.cart.views import CartItemDetailView, CartItemsView, CartView
from shared.urls import flex_path

urlpatterns = [
    flex_path("", CartView.as_view(), name="cart-detail"),
    flex_path("items", CartItemsView.as_view(), name="cart-items"),
    flex_path("items/<uuid:item_id>", CartItemDetailView.as_view(), name="cart-item-detail"),
]
