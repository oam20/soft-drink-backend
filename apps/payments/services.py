import json
import secrets

from django.db import transaction

from apps.authorization.services import record_audit
from apps.cart.models import Cart
from apps.inventory.services import commit_order_reservations, release_order_reservations
from apps.notifications.services import queue_email
from apps.orders.consumers import broadcast_order_update
from apps.orders.models import Order, OrderEvent
from apps.orders.selectors import load_order_by_no, serialize_order
from apps.payments.gateway import (
    create_razorpay_refund,
    is_mock_razorpay,
    verify_checkout_signature,
    verify_webhook_signature,
)
from apps.payments.models import Payment, Refund, WebhookEvent
from shared.exceptions import DomainError
from shared.security import utc_now


def _clear_buyer_cart(order: Order) -> None:
    if order.user_id:
        cart = Cart.objects.filter(user_id=order.user_id).first()
        if cart:
            cart.items.all().delete()


def finalize_paid_order(
    *,
    order: Order,
    payment: Payment,
    provider_payment_id: str,
    method: str | None = None,
    raw_payload: dict | None = None,
) -> Order:
    if order.payment_status in {"captured", "partially_refunded", "refunded"} and order.status != Order.STATUS_PENDING:
        return order

    payment.provider_payment_id = provider_payment_id
    payment.status = "captured"
    if method:
        payment.method = method
    if raw_payload:
        payment.raw_payload = raw_payload
    payment.save()

    committed, conflict_reason = commit_order_reservations(
        order_id=order.id,
        order_no=order.order_no,
        order_items=list(order.items.all()),
    )
    _clear_buyer_cart(order)

    if not committed:
        order.payment_status = "captured"
        order.status = Order.STATUS_CANCELLED
        order.save(update_fields=["payment_status", "status", "updated_at"])

        OrderEvent.objects.create(
            order=order,
            status=Order.STATUS_CANCELLED,
            event_type="inventory.oversell_blocked",
            note=conflict_reason or "Stock unavailable after reservation expiry.",
        )

        # Attempt automatic full refund when stock could not be secured
        try:
            refund_id = create_razorpay_refund(
                provider_payment_id=provider_payment_id,
                amount_paise=order.total_paise,
                reason="Auto-refund: stock unavailable after hold expiry",
            )
            Refund.objects.create(
                order=order,
                payment=payment,
                provider_refund_id=refund_id,
                amount_paise=order.total_paise,
                reason="Auto-refund: stock unavailable after reservation expiry",
                status="processed",
            )
            order.payment_status = "refunded"
            order.status = Order.STATUS_REFUNDED
            order.save(update_fields=["payment_status", "status", "updated_at"])
            OrderEvent.objects.create(
                order=order,
                status=Order.STATUS_REFUNDED,
                event_type="order.refunded",
                note="Automatic full refund issued after expired-hold stock conflict.",
            )
        except DomainError as exc:
            OrderEvent.objects.create(
                order=order,
                status=Order.STATUS_CANCELLED,
                event_type="refund.manual_required",
                note=f"Auto-refund failed ({exc.message}); manual refund required.",
            )

        broadcast_order_update(
            order.order_no, status=order.status, payment_status=order.payment_status
        )
        return order

    order.payment_status = "captured"
    order.status = Order.STATUS_PAID
    order.save(update_fields=["payment_status", "status", "updated_at"])

    OrderEvent.objects.create(
        order=order,
        status=Order.STATUS_PAID,
        event_type="payment.captured",
        note=f"Payment captured ({provider_payment_id})",
    )
    if order.guest_email:
        queue_email(
            to_email=order.guest_email,
            template="order_confirmation",
            subject=f"ZUKO Order {order.order_no} Confirmed",
            payload={"order_no": order.order_no, "total_paise": order.total_paise},
        )
    broadcast_order_update(
        order.order_no, status=order.status, payment_status=order.payment_status
    )
    return order


def fail_order_payment(*, order: Order, payment: Payment, reason: str) -> Order:
    if order.payment_status == "captured":
        return order
    payment.status = "failed"
    payment.save(update_fields=["status", "updated_at"])

    order.payment_status = "failed"
    order.status = Order.STATUS_FAILED
    order.save(update_fields=["payment_status", "status", "updated_at"])

    release_order_reservations(order_id=order.id)
    OrderEvent.objects.create(
        order=order,
        status=Order.STATUS_FAILED,
        event_type="payment.failed",
        note=reason,
    )
    broadcast_order_update(
        order.order_no, status=order.status, payment_status=order.payment_status
    )
    return order


@transaction.atomic
def verify_payment_callback(
    *,
    razorpay_order_id: str,
    razorpay_payment_id: str,
    razorpay_signature: str,
) -> dict:
    payment = (
        Payment.objects.select_for_update()
        .filter(provider_order_id=razorpay_order_id)
        .first()
    )
    if not payment:
        raise DomainError(
            status_code=404,
            code="PAYMENT_NOT_FOUND",
            message="Payment record not found.",
        )

    order = Order.objects.select_for_update().get(id=payment.order_id)
    if not is_mock_razorpay() and not verify_checkout_signature(
        razorpay_order_id=razorpay_order_id,
        razorpay_payment_id=razorpay_payment_id,
        razorpay_signature=razorpay_signature,
    ):
        raise DomainError(
            status_code=400,
            code="INVALID_PAYMENT_SIGNATURE",
            message="Payment signature verification failed.",
        )

    finalize_paid_order(
        order=order,
        payment=payment,
        provider_payment_id=razorpay_payment_id,
        method="razorpay_checkout",
    )
    return {
        "order_no": order.order_no,
        "status": order.status,
        "payment_status": order.payment_status,
    }


@transaction.atomic
def simulate_test_payment(*, order_no: str, outcome: str) -> dict:
    if not is_mock_razorpay():
        raise DomainError(
            status_code=403,
            code="TEST_PAYMENT_DISABLED",
            message="Test payment simulation is disabled when live Razorpay keys are configured.",
        )

    order = Order.objects.select_for_update().filter(order_no=order_no).first()
    if not order:
        raise DomainError(status_code=404, code="NOT_FOUND", message="Order not found.")

    payment = Payment.objects.select_for_update().filter(order=order).first()
    if not payment:
        raise DomainError(status_code=404, code="NOT_FOUND", message="Payment record not found.")

    if outcome == "captured":
        finalize_paid_order(
            order=order,
            payment=payment,
            provider_payment_id=f"pay_mock_{secrets.token_hex(5)}",
            method="test_simulator",
        )
    else:
        fail_order_payment(order=order, payment=payment, reason="Simulated test payment failure")

    return serialize_order(load_order_by_no(order.order_no))


@transaction.atomic
def process_razorpay_webhook(
    *, raw_body: bytes, signature: str | None, event_id_header: str | None
) -> dict[str, str]:
    if not verify_webhook_signature(raw_body=raw_body, signature=signature):
        raise DomainError(
            status_code=400,
            code="INVALID_WEBHOOK_SIGNATURE",
            message="Razorpay webhook signature verification failed.",
        )

    try:
        payload = json.loads(raw_body.decode("utf-8"))
    except ValueError as exc:
        raise DomainError(status_code=400, code="INVALID_JSON", message="Invalid JSON body.") from exc

    event_type = payload.get("event", "unknown")
    payment_entity = payload.get("payload", {}).get("payment", {}).get("entity", {})
    provider_order_id = payment_entity.get("order_id")
    provider_payment_id = payment_entity.get("id")
    event_id = event_id_header or f"{event_type}:{provider_payment_id or provider_order_id or 'na'}"

    if WebhookEvent.objects.filter(event_id=event_id).exists():
        return {"status": "already_processed"}

    wh = WebhookEvent.objects.create(
        provider="razorpay",
        event_id=event_id,
        event_type=event_type,
        payload=payload,
    )

    if provider_order_id:
        payment = (
            Payment.objects.select_for_update()
            .filter(provider_order_id=provider_order_id)
            .first()
        )
        if payment:
            order = Order.objects.select_for_update().get(id=payment.order_id)
            if event_type in {"payment.captured", "order.paid"} and provider_payment_id:
                finalize_paid_order(
                    order=order,
                    payment=payment,
                    provider_payment_id=provider_payment_id,
                    method=payment_entity.get("method"),
                    raw_payload=payload,
                )
            elif event_type == "payment.failed":
                fail_order_payment(
                    order=order,
                    payment=payment,
                    reason=payment_entity.get("error_description") or "Razorpay payment failed",
                )

    wh.processed_at = utc_now()
    wh.save(update_fields=["processed_at"])
    return {"status": "processed"}


@transaction.atomic
def admin_issue_refund(
    *, order_no: str, amount_paise: int, reason: str, actor, ip: str | None = None
) -> dict:
    order = Order.objects.select_for_update().filter(order_no=order_no).first()
    if not order:
        raise DomainError(status_code=404, code="NOT_FOUND", message="Order not found.")
    if order.payment_status not in {"captured", "partially_refunded"}:
        raise DomainError(
            status_code=409,
            code="REFUND_NOT_ALLOWED",
            message="Only captured or partially refunded orders can be refunded.",
        )

    payment = Payment.objects.filter(order=order, status="captured").first()
    if not payment:
        raise DomainError(
            status_code=404,
            code="NOT_FOUND",
            message="Captured payment not found.",
        )

    already_refunded = sum(
        r.amount_paise
        for r in Refund.objects.filter(order=order, status="processed")
    )
    remaining_refundable = order.total_paise - already_refunded
    if remaining_refundable <= 0:
        raise DomainError(
            status_code=409,
            code="ALREADY_REFUNDED",
            message="This order has already been fully refunded.",
        )
    if amount_paise > remaining_refundable:
        raise DomainError(
            status_code=400,
            code="INVALID_REFUND_AMOUNT",
            message=f"Refund amount exceeds remaining refundable balance (₹{remaining_refundable / 100:.2f}).",
            fields={"amount_paise": ["Exceeds remaining refundable amount."]},
        )

    provider_refund_id = create_razorpay_refund(
        provider_payment_id=payment.provider_payment_id or payment.provider_order_id,
        amount_paise=amount_paise,
        reason=reason,
    )
    refund = Refund.objects.create(
        order=order,
        payment=payment,
        provider_refund_id=provider_refund_id,
        amount_paise=amount_paise,
        reason=reason.strip(),
        status="processed",
        created_by=actor.id,
    )

    cumulative_refunded = already_refunded + amount_paise
    is_full_refund = cumulative_refunded >= order.total_paise
    if is_full_refund:
        order.payment_status = "refunded"
        order.status = Order.STATUS_REFUNDED
    else:
        order.payment_status = "partially_refunded"
    order.save(update_fields=["payment_status", "status", "updated_at"])

    OrderEvent.objects.create(
        order=order,
        status=order.status,
        event_type="order.refunded" if is_full_refund else "order.partially_refunded",
        note=f"{'Full' if is_full_refund else 'Partial'} refund of ₹{amount_paise / 100:.2f} — {reason}",
        actor=actor,
    )
    record_audit(
        actor=actor,
        action="order.refund",
        entity_type="order",
        entity_id=order.order_no,
        before={"refunded_paise": already_refunded},
        after={
            "refund_id": str(refund.id),
            "amount_paise": amount_paise,
            "cumulative_refunded_paise": cumulative_refunded,
            "payment_status": order.payment_status,
        },
        ip=ip,
    )
    broadcast_order_update(
        order.order_no, status=order.status, payment_status=order.payment_status
    )
    return {
        "id": str(refund.id),
        "amount_paise": refund.amount_paise,
        "status": refund.status,
        "payment_status": order.payment_status,
        "order_status": order.status,
    }
