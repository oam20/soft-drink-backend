import secrets

from django.db import transaction

from apps.authorization.services import record_audit
from apps.inventory.models import StockMovement
from apps.inventory.services import release_order_reservations
from apps.notifications.services import queue_email
from apps.orders.consumers import broadcast_order_update
from apps.orders.models import Order, OrderEvent
from apps.orders.policies import require_order_owner_or_admin
from apps.orders.selectors import load_order_by_no, serialize_order
from shared.exceptions import DomainError
from shared.security import utc_now

ALLOWED_ORDER_TRANSITIONS: dict[str, set[str]] = {
    "pending_payment": {"paid", "payment_failed", "cancelled"},
    "payment_failed": {"pending_payment", "cancelled"},
    "paid": {"processing", "cancelled", "refunded"},
    "processing": {"shipped", "cancelled", "refunded"},
    "shipped": {"out_for_delivery", "delivered", "refunded"},
    "out_for_delivery": {"delivered"},
    "delivered": {"refunded"},
}


def generate_order_no() -> str:
    date_part = utc_now().strftime("%Y%m%d")
    suffix = secrets.token_hex(3).upper()
    return f"SOL-{date_part}-{suffix}"


@transaction.atomic
def cancel_user_order(*, user, order_no: str, ip: str | None = None) -> dict:
    order = Order.objects.select_for_update().filter(order_no=order_no).first()
    if not order:
        raise DomainError(status_code=404, code="NOT_FOUND", message="Order not found.")
    require_order_owner_or_admin(user, order)

    if order.status not in {Order.STATUS_PENDING, Order.STATUS_FAILED, Order.STATUS_PAID}:
        raise DomainError(
            status_code=409,
            code="CANCELLATION_DISALLOWED",
            message=f"Orders in status '{order.status}' cannot be self-cancelled.",
        )

    previous_status = order.status
    order.status = Order.STATUS_CANCELLED
    order.save(update_fields=["status", "updated_at"])

    if previous_status in {Order.STATUS_PENDING, Order.STATUS_FAILED}:
        release_order_reservations(order_id=order.id)
    elif previous_status == Order.STATUS_PAID:
        for oi in order.items.select_related("variant").all():
            v = oi.variant
            v.stock_on_hand += oi.qty
            v.save(update_fields=["stock_on_hand", "updated_at"])
            StockMovement.objects.create(
                variant=v,
                delta=oi.qty,
                balance_after=v.stock_on_hand,
                reason="return",
                reference_type="order_cancel",
                reference_id=order.order_no,
                note=f"Restocked on customer cancellation of {order.order_no}",
                actor=user,
            )

    OrderEvent.objects.create(
        order=order,
        status=Order.STATUS_CANCELLED,
        event_type="order.cancelled",
        note=f"Cancelled from {previous_status}",
        actor=user,
    )
    if order.guest_email:
        queue_email(
            to_email=order.guest_email,
            template="order_cancelled",
            subject=f"SOLARA Order {order.order_no} Cancelled",
            payload={"order_no": order.order_no},
        )
    record_audit(
        actor=user,
        action="order.cancel",
        entity_type="order",
        entity_id=order.order_no,
        before={"status": previous_status},
        after={"status": Order.STATUS_CANCELLED},
        ip=ip,
    )
    broadcast_order_update(
        order.order_no, status=order.status, payment_status=order.payment_status
    )
    return serialize_order(load_order_by_no(order.order_no))


@transaction.atomic
def admin_transition_status(
    *, order_no: str, to_status: str, note: str | None, actor, ip: str | None = None
) -> dict:
    order = Order.objects.select_for_update().filter(order_no=order_no).first()
    if not order:
        raise DomainError(status_code=404, code="NOT_FOUND", message="Order not found.")

    allowed = ALLOWED_ORDER_TRANSITIONS.get(order.status, set())
    if to_status not in allowed:
        raise DomainError(
            status_code=409,
            code="INVALID_TRANSITION",
            message=f"Cannot move order from '{order.status}' to '{to_status}'.",
        )

    before = order.status
    order.status = to_status
    order.save(update_fields=["status", "updated_at"])

    OrderEvent.objects.create(
        order=order,
        status=to_status,
        event_type="admin.status_changed",
        note=note or f"Status moved {before} -> {to_status}",
        actor=actor,
    )
    record_audit(
        actor=actor,
        action="order.status_transition",
        entity_type="order",
        entity_id=order.order_no,
        before={"status": before},
        after={"status": to_status},
        ip=ip,
    )
    broadcast_order_update(
        order.order_no, status=order.status, payment_status=order.payment_status
    )
    return serialize_order(load_order_by_no(order.order_no))
