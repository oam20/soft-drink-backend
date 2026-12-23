from django.urls import re_path

from apps.orders.consumers import AdminOrdersConsumer, OrderTrackingConsumer

websocket_urlpatterns = [
    re_path(r"^ws/orders/(?P<order_no>[A-Za-z0-9_-]+)/?$", OrderTrackingConsumer.as_asgi()),
    re_path(r"^ws/admin/orders/?$", AdminOrdersConsumer.as_asgi()),
]
