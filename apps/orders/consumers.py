from asgiref.sync import async_to_sync
from channels.generic.websocket import AsyncJsonWebsocketConsumer
from channels.layers import get_channel_layer


class OrderTrackingConsumer(AsyncJsonWebsocketConsumer):
    async def connect(self):
        self.order_no = self.scope["url_route"]["kwargs"]["order_no"]
        self.group_name = f"order_{self.order_no}"
        await self.channel_layer.group_add(self.group_name, self.channel_name)
        await self.accept()

    async def disconnect(self, close_code):
        await self.channel_layer.group_discard(self.group_name, self.channel_name)

    async def order_update(self, event):
        await self.send_json(event["payload"])


class AdminOrdersConsumer(AsyncJsonWebsocketConsumer):
    group_name = "admin_orders"

    async def connect(self):
        await self.channel_layer.group_add(self.group_name, self.channel_name)
        await self.accept()

    async def disconnect(self, close_code):
        await self.channel_layer.group_discard(self.group_name, self.channel_name)

    async def order_update(self, event):
        await self.send_json(event["payload"])


def broadcast_order_update(order_no: str, *, status: str, payment_status: str) -> None:
    layer = get_channel_layer()
    if not layer:
        return
    payload = {
        "order_no": order_no,
        "status": status,
        "payment_status": payment_status,
    }
    try:
        async_to_sync(layer.group_send)(
            f"order_{order_no}",
            {"type": "order_update", "payload": payload},
        )
        async_to_sync(layer.group_send)(
            "admin_orders",
            {"type": "order_update", "payload": payload},
        )
    except Exception:
        # Realtime broadcast must never break HTTP order state transitions
        return
