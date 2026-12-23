import secrets

from django.db import transaction

from apps.authorization.services import record_audit
from apps.inventory.models import StockMovement
from apps.inventory.services import release_order_reservations
from apps.notifications.services import queue_email
from apps.orders.consumers import broadcast_order_update
from apps.orders.models import Order, OrderEvent, ReturnRequest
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
    return f"ZUK-{date_part}-{suffix}"


def _reverse_inventory_on_cancel(
    *, order: Order, previous_status: str, actor, restock: bool, note_prefix: str
) -> None:
    if previous_status in {Order.STATUS_PENDING, Order.STATUS_FAILED}:
        release_order_reservations(order_id=order.id)
    elif previous_status in {Order.STATUS_PAID, Order.STATUS_PROCESSING} and restock:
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
                note=f"{note_prefix} {order.order_no}",
                actor=actor,
            )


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

    _reverse_inventory_on_cancel(
        order=order,
        previous_status=previous_status,
        actor=user,
        restock=True,
        note_prefix="Restocked on customer cancellation of",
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
            subject=f"ZUKO Order {order.order_no} Cancelled",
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
def create_return_request(
    *,
    user,
    order_no: str,
    reason_code: str,
    reason_note: str | None,
    requested_amount_paise: int | None,
    ip: str | None = None,
) -> dict:
    order = Order.objects.select_for_update().filter(order_no=order_no).first()
    if not order:
        raise DomainError(status_code=404, code="NOT_FOUND", message="Order not found.")
    require_order_owner_or_admin(user, order)

    eligible_statuses = {
        Order.STATUS_PAID,
        Order.STATUS_PROCESSING,
        Order.STATUS_SHIPPED,
        Order.STATUS_OFD,
        Order.STATUS_DELIVERED,
    }
    if order.status not in eligible_statuses or order.payment_status not in {
        "captured",
        "partially_refunded",
    }:
        raise DomainError(
            status_code=409,
            code="RETURN_NOT_ELIGIBLE",
            message=f"Returns or refunds cannot be requested while order is '{order.status}'.",
        )

    existing_open = ReturnRequest.objects.filter(
        order=order, status=ReturnRequest.STATUS_REQUESTED
    ).exists()
    if existing_open:
        raise DomainError(
            status_code=409,
            code="RETURN_ALREADY_OPEN",
            message="A return or refund request is already open for this order.",
        )

    refunded_paise = sum(
        r.amount_paise for r in order.refunds.filter(status="processed")
    )
    remaining_paise = max(0, order.total_paise - refunded_paise)
    if remaining_paise <= 0:
        raise DomainError(
            status_code=409,
            code="ALREADY_REFUNDED",
            message="This order has already been fully refunded.",
        )

    target_amount = (
        requested_amount_paise if requested_amount_paise is not None else remaining_paise
    )
    if target_amount <= 0 or target_amount > remaining_paise:
        raise DomainError(
            status_code=422,
            code="INVALID_REFUND_AMOUNT",
            message="Requested refund amount exceeds the remaining refundable balance.",
        )

    rr = ReturnRequest.objects.create(
        order=order,
        user=user if getattr(user, "is_authenticated", False) else None,
        reason_code=reason_code,
        reason_note=reason_note.strip() if reason_note else None,
        requested_amount_paise=target_amount,
        status=ReturnRequest.STATUS_REQUESTED,
    )

    OrderEvent.objects.create(
        order=order,
        status=order.status,
        event_type="return.requested",
        note=f"Return/refund requested ({rr.get_reason_code_display()}) for Rs {target_amount / 100:.2f}",
        actor=user,
    )
    if order.guest_email:
        queue_email(
            to_email=order.guest_email,
            template="return_requested",
            subject=f"ZUKO Return Request Received for {order.order_no}",
            payload={
                "order_no": order.order_no,
                "reason": rr.get_reason_code_display(),
                "requested_amount_paise": target_amount,
            },
        )
    record_audit(
        actor=user,
        action="return.requested",
        entity_type="return_request",
        entity_id=str(rr.id),
        before=None,
        after={
            "order_no": order.order_no,
            "reason_code": reason_code,
            "requested_amount_paise": target_amount,
        },
        ip=ip,
    )
    broadcast_order_update(
        order.order_no, status=order.status, payment_status=order.payment_status
    )
    return serialize_order(load_order_by_no(order.order_no))


@transaction.atomic
def admin_resolve_return_request(
    *,
    request_id: str,
    action: str,
    resolution_note: str | None,
    restock: bool,
    amount_paise: int | None,
    actor,
    ip: str | None = None,
) -> dict:
    rr = (
        ReturnRequest.objects.select_for_update()
        .select_related("order")
        .filter(id=request_id)
        .first()
    )
    if not rr:
        raise DomainError(status_code=404, code="NOT_FOUND", message="Return request not found.")
    if rr.status != ReturnRequest.STATUS_REQUESTED:
        raise DomainError(
            status_code=409,
            code="ALREADY_RESOLVED",
            message=f"Return request is already '{rr.status}'.",
        )

    order = rr.order
    clean_note = resolution_note.strip() if resolution_note else None
    now = utc_now()

    if action == "reject":
        rr.status = ReturnRequest.STATUS_REJECTED
        rr.resolution_note = clean_note or "Rejected by operations team"
        rr.resolved_by = actor
        rr.resolved_at = now
        rr.save(
            update_fields=[
                "status",
                "resolution_note",
                "resolved_by",
                "resolved_at",
                "updated_at",
            ]
        )
        OrderEvent.objects.create(
            order=order,
            status=order.status,
            event_type="return.rejected",
            note=rr.resolution_note,
            actor=actor,
        )
        record_audit(
            actor=actor,
            action="return.rejected",
            entity_type="return_request",
            entity_id=str(rr.id),
            before={"status": ReturnRequest.STATUS_REQUESTED},
            after={"status": ReturnRequest.STATUS_REJECTED, "note": rr.resolution_note},
            ip=ip,
        )
        broadcast_order_update(
            order.order_no, status=order.status, payment_status=order.payment_status
        )
        return serialize_order(load_order_by_no(order.order_no))

    from apps.payments.services import admin_issue_refund

    refund_amount = amount_paise if amount_paise is not None else rr.requested_amount_paise
    refund_reason = clean_note or f"Return approved ({rr.get_reason_code_display()})"
    refund_res = admin_issue_refund(
        order_no=order.order_no,
        amount_paise=refund_amount,
        reason=refund_reason,
        actor=actor,
        ip=ip,
    )

    if restock:
        for oi in order.items.select_related("variant").all():
            v = oi.variant
            if v is not None:
                v.stock_on_hand += oi.qty
                v.save(update_fields=["stock_on_hand", "updated_at"])
                StockMovement.objects.create(
                    variant=v,
                    delta=oi.qty,
                    balance_after=v.stock_on_hand,
                    reason="return",
                    reference_type="return_request",
                    reference_id=str(rr.id),
                    note=f"Restocked on approved return for {order.order_no}",
                    actor=actor,
                )

    rr.status = ReturnRequest.STATUS_REFUNDED
    rr.refund_id = refund_res["id"]
    rr.restock = restock
    rr.resolution_note = refund_reason
    rr.resolved_by = actor
    rr.resolved_at = now
    rr.save(
        update_fields=[
            "status",
            "refund",
            "restock",
            "resolution_note",
            "resolved_by",
            "resolved_at",
            "updated_at",
        ]
    )
    record_audit(
        actor=actor,
        action="return.approved_and_refunded",
        entity_type="return_request",
        entity_id=str(rr.id),
        before={"status": ReturnRequest.STATUS_REQUESTED},
        after={
            "status": ReturnRequest.STATUS_REFUNDED,
            "refund_id": refund_res["id"],
            "amount_paise": refund_res["amount_paise"],
            "restock": restock,
        },
        ip=ip,
    )
    return serialize_order(load_order_by_no(order.order_no))


@transaction.atomic
def admin_transition_status(
    *,
    order_no: str,
    to_status: str,
    note: str | None,
    restock: bool = True,
    actor,
    ip: str | None = None,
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

    if to_status == Order.STATUS_CANCELLED:
        _reverse_inventory_on_cancel(
            order=order,
            previous_status=before,
            actor=actor,
            restock=restock,
            note_prefix="Restocked on admin cancellation of",
        )
    elif to_status == Order.STATUS_OFD:
        order.shipments.filter(status="shipped").update(status="out_for_delivery")
    elif to_status == Order.STATUS_DELIVERED:
        now = utc_now()
        order.shipments.exclude(status="delivered").update(
            status="delivered",
            delivered_at=now,
        )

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
        after={"status": to_status, "restocked": restock if to_status == Order.STATUS_CANCELLED else None},
        ip=ip,
    )
    broadcast_order_update(
        order.order_no, status=order.status, payment_status=order.payment_status
    )
    return serialize_order(load_order_by_no(order.order_no))


@transaction.atomic
def create_return_request(
    *,
    user,
    order_no: str,
    reason_code: str,
    reason_note: str | None,
    requested_amount_paise: int | None,
    ip: str | None = None,
) -> dict:
    order = Order.objects.select_for_update().filter(order_no=order_no).first()
    if not order:
        raise DomainError(status_code=404, code="NOT_FOUND", message="Order not found.")
    require_order_owner_or_admin(user, order)

    eligible_statuses = {
        Order.STATUS_PAID,
        Order.STATUS_PROCESSING,
        Order.STATUS_SHIPPED,
        Order.STATUS_OFD,
        Order.STATUS_DELIVERED,
    }
    if order.status not in eligible_statuses or order.payment_status not in {
        "captured",
        "partially_refunded",
    }:
        raise DomainError(
            status_code=409,
            code="RETURN_NOT_ELIGIBLE",
            message=f"Returns or refunds cannot be requested while order is '{order.status}'.",
        )

    existing_open = ReturnRequest.objects.filter(
        order=order, status=ReturnRequest.STATUS_REQUESTED
    ).exists()
    if existing_open:
        raise DomainError(
            status_code=409,
            code="RETURN_ALREADY_OPEN",
            message="A return or refund request is already open for this order.",
        )

    refunded_paise = sum(
        r.amount_paise for r in order.refunds.filter(status="processed")
    )
    remaining_paise = max(0, order.total_paise - refunded_paise)
    if remaining_paise <= 0:
        raise DomainError(
            status_code=409,
            code="ALREADY_REFUNDED",
            message="This order has already been fully refunded.",
        )

    target_amount = (
        requested_amount_paise if requested_amount_paise is not None else remaining_paise
    )
    if target_amount <= 0 or target_amount > remaining_paise:
        raise DomainError(
            status_code=422,
            code="INVALID_REFUND_AMOUNT",
            message="Requested refund amount exceeds the remaining refundable balance.",
        )

    rr = ReturnRequest.objects.create(
        order=order,
        user=user if getattr(user, "is_authenticated", False) else None,
        reason_code=reason_code,
        reason_note=reason_note.strip() if reason_note else None,
        requested_amount_paise=target_amount,
        status=ReturnRequest.STATUS_REQUESTED,
    )

    OrderEvent.objects.create(
        order=order,
        status=order.status,
        event_type="return.requested",
        note=f"Return/refund requested ({rr.get_reason_code_display()}) for Rs {target_amount / 100:.2f}",
        actor=user,
    )
    if order.guest_email:
        queue_email(
            to_email=order.guest_email,
            template="return_requested",
            subject=f"ZUKO Return Request Received for {order.order_no}",
            payload={
                "order_no": order.order_no,
                "reason": rr.get_reason_code_display(),
                "requested_amount_paise": target_amount,
            },
        )
    record_audit(
        actor=user,
        action="return.requested",
        entity_type="return_request",
        entity_id=str(rr.id),
        before=None,
        after={
            "order_no": order.order_no,
            "reason_code": reason_code,
            "requested_amount_paise": target_amount,
        },
        ip=ip,
    )
    broadcast_order_update(
        order.order_no, status=order.status, payment_status=order.payment_status
    )
    return serialize_order(load_order_by_no(order.order_no))


@transaction.atomic
def admin_resolve_return_request(
    *,
    request_id: str,
    action: str,
    resolution_note: str | None,
    restock: bool,
    amount_paise: int | None,
    actor,
    ip: str | None = None,
) -> dict:
    rr = (
        ReturnRequest.objects.select_for_update()
        .select_related("order")
        .filter(id=request_id)
        .first()
    )
    if not rr:
        raise DomainError(status_code=404, code="NOT_FOUND", message="Return request not found.")
    if rr.status != ReturnRequest.STATUS_REQUESTED:
        raise DomainError(
            status_code=409,
            code="ALREADY_RESOLVED",
            message=f"Return request is already '{rr.status}'.",
        )

    order = rr.order
    clean_note = resolution_note.strip() if resolution_note else None
    now = utc_now()

    if action == "reject":
        rr.status = ReturnRequest.STATUS_REJECTED
        rr.resolution_note = clean_note or "Rejected by operations team"
        rr.resolved_by = actor
        rr.resolved_at = now
        rr.save(
            update_fields=[
                "status",
                "resolution_note",
                "resolved_by",
                "resolved_at",
                "updated_at",
            ]
        )
        OrderEvent.objects.create(
            order=order,
            status=order.status,
            event_type="return.rejected",
            note=rr.resolution_note,
            actor=actor,
        )
        record_audit(
            actor=actor,
            action="return.rejected",
            entity_type="return_request",
            entity_id=str(rr.id),
            before={"status": ReturnRequest.STATUS_REQUESTED},
            after={"status": ReturnRequest.STATUS_REJECTED, "note": rr.resolution_note},
            ip=ip,
        )
        broadcast_order_update(
            order.order_no, status=order.status, payment_status=order.payment_status
        )
        return serialize_order(load_order_by_no(order.order_no))

    from apps.payments.services import admin_issue_refund

    refund_amount = amount_paise if amount_paise is not None else rr.requested_amount_paise
    refund_reason = clean_note or f"Return approved ({rr.get_reason_code_display()})"
    refund_res = admin_issue_refund(
        order_no=order.order_no,
        amount_paise=refund_amount,
        reason=refund_reason,
        actor=actor,
        ip=ip,
    )

    if restock:
        for oi in order.items.select_related("variant").all():
            v = oi.variant
            if v is not None:
                v.stock_on_hand += oi.qty
                v.save(update_fields=["stock_on_hand", "updated_at"])
                StockMovement.objects.create(
                    variant=v,
                    delta=oi.qty,
                    balance_after=v.stock_on_hand,
                    reason="return",
                    reference_type="return_request",
                    reference_id=str(rr.id),
                    note=f"Restocked on approved return for {order.order_no}",
                    actor=actor,
                )

    rr.status = ReturnRequest.STATUS_REFUNDED
    rr.refund_id = refund_res["id"]
    rr.restock = restock
    rr.resolution_note = refund_reason
    rr.resolved_by = actor
    rr.resolved_at = now
    rr.save(
        update_fields=[
            "status",
            "refund",
            "restock",
            "resolution_note",
            "resolved_by",
            "resolved_at",
            "updated_at",
        ]
    )
    record_audit(
        actor=actor,
        action="return.approved_and_refunded",
        entity_type="return_request",
        entity_id=str(rr.id),
        before={"status": ReturnRequest.STATUS_REQUESTED},
        after={
            "status": ReturnRequest.STATUS_REFUNDED,
            "refund_id": refund_res["id"],
            "amount_paise": refund_res["amount_paise"],
            "restock": restock,
        },
        ip=ip,
    )
    return serialize_order(load_order_by_no(order.order_no))
