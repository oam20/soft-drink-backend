from django.db import transaction

from apps.authorization.services import record_audit
from apps.fulfillment.models import Shipment
from apps.notifications.services import queue_email
from apps.orders.consumers import broadcast_order_update
from apps.orders.models import Order, OrderEvent
from shared.exceptions import DomainError
from shared.security import utc_now


@transaction.atomic
def admin_create_shipment(
    *, order_no: str, data: dict, actor, ip: str | None = None
) -> dict:
    order = Order.objects.select_for_update().filter(order_no=order_no).first()
    if not order:
        raise DomainError(status_code=404, code="NOT_FOUND", message="Order not found.")

    now = utc_now()
    shipment = Shipment.objects.create(
        order=order,
        carrier=data["carrier"].strip(),
        awb=(data.get("awb") or "").strip() or None,
        tracking_url=(data.get("tracking_url") or "").strip() or None,
        status="shipped",
        shipped_at=now,
    )
    if order.status in {Order.STATUS_PAID, Order.STATUS_PROCESSING}:
        order.status = Order.STATUS_SHIPPED
        order.save(update_fields=["status", "updated_at"])

    OrderEvent.objects.create(
        order=order,
        status=order.status,
        event_type="shipment.dispatched",
        note=f"Dispatched via {shipment.carrier} (AWB: {shipment.awb or 'N/A'})",
        actor=actor,
    )
    if order.guest_email:
        queue_email(
            to_email=order.guest_email,
            template="order_shipped",
            subject=f"SOLARA Order {order.order_no} Dispatched",
            payload={"order_no": order.order_no, "carrier": shipment.carrier, "awb": shipment.awb},
        )
    record_audit(
        actor=actor,
        action="shipment.create",
        entity_type="order",
        entity_id=order.order_no,
        before=None,
        after={"carrier": shipment.carrier, "awb": shipment.awb},
        ip=ip,
    )
    broadcast_order_update(
        order.order_no, status=order.status, payment_status=order.payment_status
    )
    return {
        "id": str(shipment.id),
        "carrier": shipment.carrier,
        "awb": shipment.awb,
        "tracking_url": shipment.tracking_url,
        "status": shipment.status,
        "shipped_at": shipment.shipped_at.isoformat() if shipment.shipped_at else None,
        "delivered_at": shipment.delivered_at.isoformat() if shipment.delivered_at else None,
    }
