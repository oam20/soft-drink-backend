from django.conf import settings
from django.db.models import Q

from apps.orders.models import Order, ReturnRequest
from apps.orders.policies import require_order_view_access
from apps.pricing.services import compute_shipping_paise
from shared.exceptions import DomainError


def load_order_by_no(order_no: str) -> Order | None:
    return (
        Order.objects.prefetch_related(
            "items", "events", "shipments", "payments", "refunds", "return_requests"
        )
        .filter(order_no=order_no)
        .first()
    )


def serialize_order(order: Order) -> dict:
    _, free_rem = compute_shipping_paise(subtotal_paise=order.subtotal_paise)
    items = list(order.items.all())
    events = list(order.events.all())
    shipments = list(order.shipments.all())
    payments = list(order.payments.all())
    refunds = list(order.refunds.all())
    return_requests = list(order.return_requests.all())
    refunded_paise = sum(r.amount_paise for r in refunds if r.status == "processed")
    has_captured_invoice = order.payment_status in {
        "captured",
        "partially_refunded",
        "refunded",
    }

    captured_payment = next(
        (
            p
            for p in reversed(payments)
            if p.status in {"captured", "refunded", "partially_refunded"}
        ),
        payments[-1] if payments else None,
    )
    if captured_payment:
        provider_label = (
            "Razorpay"
            if captured_payment.provider == "razorpay"
            else captured_payment.provider.title()
        )
        if captured_payment.method:
            m = captured_payment.method.strip()
            m_fmt = m.upper() if len(m) <= 4 else m.title()
            payment_method = f"{provider_label} · {m_fmt}"
        else:
            payment_method = provider_label
    else:
        payment_method = "Pending Payment"

    delivered_dates = [s.delivered_at for s in shipments if s.delivered_at is not None]
    delivered_at = max(delivered_dates).isoformat() if delivered_dates else None

    remaining_refundable = max(0, order.total_paise - refunded_paise)
    has_open_return = any(rr.status == ReturnRequest.STATUS_REQUESTED for rr in return_requests)
    can_request_return = (
        order.status
        in {
            Order.STATUS_PAID,
            Order.STATUS_PROCESSING,
            Order.STATUS_SHIPPED,
            Order.STATUS_OFD,
            Order.STATUS_DELIVERED,
        }
        and order.payment_status in {"captured", "partially_refunded"}
        and remaining_refundable > 0
        and not has_open_return
    )

    return {
        "order_no": order.order_no,
        "status": order.status,
        "payment_status": order.payment_status,
        "payment_method": payment_method,
        "total_paise": order.total_paise,
        "item_count": sum(i.qty for i in items),
        "placed_at": order.placed_at.isoformat(),
        "delivered_at": delivered_at,
        "contact_email": order.guest_email or (order.user.email if order.user else ""),
        "contact_phone": order.guest_phone or "",
        "shipping_address": order.shipping_address,
        "place_of_supply_state": order.place_of_supply_state,
        "seller_state_code": order.seller_state_code,
        "seller_gstin": order.seller_gstin,
        "seller_fssai": order.seller_fssai,
        "summary": {
            "subtotal_paise": order.subtotal_paise,
            "discount_paise": order.discount_paise,
            "shipping_paise": order.shipping_paise,
            "tax_included_paise": order.tax_total_paise,
            "total_paise": order.total_paise,
            "free_shipping_remaining_paise": 0 if order.shipping_paise == 0 else free_rem,
        },
        "items": [
            {
                "sku": i.sku,
                "product_name": i.product_name,
                "variant_label": i.variant_label,
                "hsn_code": i.hsn_code,
                "qty": i.qty,
                "unit_price_paise": i.unit_price_paise,
                "line_gross_paise": i.line_gross_paise,
                "gst_rate_bps": i.gst_rate_bps,
                "taxable_value_paise": i.taxable_value_paise,
                "cgst_paise": i.cgst_paise,
                "sgst_paise": i.sgst_paise,
                "igst_paise": i.igst_paise,
            }
            for i in items
        ],
        "timeline": [
            {
                "status": ev.status,
                "event_type": ev.event_type,
                "note": ev.note,
                "at": ev.created_at.isoformat(),
            }
            for ev in events
        ],
        "shipments": [
            {
                "id": str(s.id),
                "carrier": s.carrier,
                "awb": s.awb,
                "tracking_url": s.tracking_url,
                "status": s.status,
                "shipped_at": s.shipped_at.isoformat() if s.shipped_at else None,
                "delivered_at": s.delivered_at.isoformat() if s.delivered_at else None,
            }
            for s in shipments
        ],
        "refunded_paise": refunded_paise,
        "refunds": [
            {
                "id": str(r.id),
                "amount_paise": r.amount_paise,
                "reason": r.reason,
                "status": r.status,
                "provider_refund_id": r.provider_refund_id,
                "created_at": r.created_at.isoformat(),
            }
            for r in refunds
        ],
        "invoice_no": f"INV-{order.order_no}" if has_captured_invoice else None,
        "invoice_available": has_captured_invoice,
        "can_request_return": can_request_return,
        "return_requests": [
            {
                "id": str(rr.id),
                "reason_code": rr.reason_code,
                "reason_label": rr.get_reason_code_display(),
                "reason_note": rr.reason_note,
                "requested_amount_paise": rr.requested_amount_paise,
                "status": rr.status,
                "resolution_note": rr.resolution_note,
                "restock": rr.restock,
                "refund_id": str(rr.refund_id) if rr.refund_id else None,
                "resolved_at": rr.resolved_at.isoformat() if rr.resolved_at else None,
                "created_at": rr.created_at.isoformat(),
            }
            for rr in return_requests
        ],
    }


def list_user_orders(*, user, page: int = 1, page_size: int = 20) -> tuple[list[dict], int]:
    qs = Order.objects.prefetch_related("items").filter(user=user)
    total = qs.count()
    offset = (page - 1) * page_size
    rows = list(qs[offset : offset + page_size])
    summaries = [
        {
            "order_no": o.order_no,
            "status": o.status,
            "payment_status": o.payment_status,
            "total_paise": o.total_paise,
            "item_count": sum(i.qty for i in o.items.all()),
            "placed_at": o.placed_at.isoformat(),
        }
        for o in rows
    ]
    return summaries, total


def admin_list_return_requests(
    *, page: int = 1, page_size: int = 50, status: str | None = None
) -> tuple[list[dict], int]:
    qs = ReturnRequest.objects.select_related("order", "order__user").all()
    if status:
        qs = qs.filter(status=status)
    total = qs.count()
    offset = (page - 1) * page_size
    rows = list(qs[offset : offset + page_size])
    items = [
        {
            "id": str(rr.id),
            "order_no": rr.order.order_no,
            "order_status": rr.order.status,
            "order_total_paise": rr.order.total_paise,
            "customer_email": rr.order.guest_email or (rr.order.user.email if rr.order.user else ""),
            "reason_code": rr.reason_code,
            "reason_label": rr.get_reason_code_display(),
            "reason_note": rr.reason_note,
            "requested_amount_paise": rr.requested_amount_paise,
            "status": rr.status,
            "resolution_note": rr.resolution_note,
            "restock": rr.restock,
            "refund_id": str(rr.refund_id) if rr.refund_id else None,
            "resolved_at": rr.resolved_at.isoformat() if rr.resolved_at else None,
            "created_at": rr.created_at.isoformat(),
        }
        for rr in rows
    ]
    return items, total


def get_user_order(*, user, order_no: str) -> dict:
    order = load_order_by_no(order_no)
    if not order:
        raise DomainError(status_code=404, code="NOT_FOUND", message="Order not found.")
    require_order_view_access(user, order)
    return serialize_order(order)


def track_guest_order(*, order_no: str, contact: str) -> dict:
    order = load_order_by_no(order_no.strip().upper())
    if not order:
        raise DomainError(
            status_code=404,
            code="ORDER_NOT_FOUND",
            message="No matching order found for those details.",
        )

    clean = contact.strip().lower()
    email_match = (order.guest_email or "").lower() == clean or (
        order.user and order.user.email.lower() == clean
    )
    digits = "".join(ch for ch in contact if ch.isdigit())[-10:]
    phone_match = bool(digits) and (order.guest_phone or "").endswith(digits)

    if not (email_match or phone_match):
        raise DomainError(
            status_code=404,
            code="ORDER_NOT_FOUND",
            message="No matching order found for those details.",
        )
    return serialize_order(order)


def build_invoice_data(*, user, order_no: str) -> dict:
    order = load_order_by_no(order_no)
    if not order:
        raise DomainError(status_code=404, code="NOT_FOUND", message="Order not found.")
    require_order_view_access(user, order)
    if order.payment_status not in {"captured", "partially_refunded", "refunded"}:
        raise DomainError(
            status_code=409,
            code="INVOICE_UNAVAILABLE",
            message="Invoice is generated once payment is captured.",
        )

    serialized = serialize_order(order)
    return {
        "invoice_no": f"INV-{order.order_no}",
        "order_no": order.order_no,
        "issued_at": order.placed_at.isoformat(),
        "seller_name": settings.BRAND_NAME,
        "seller_gstin": order.seller_gstin,
        "seller_fssai": order.seller_fssai,
        "seller_state_code": order.seller_state_code,
        "place_of_supply_state": order.place_of_supply_state,
        "buyer_name": order.shipping_address.get("full_name", "Customer"),
        "buyer_email": serialized["contact_email"],
        "buyer_phone": serialized["contact_phone"],
        "shipping_address": order.shipping_address,
        "items": serialized["items"],
        "summary": serialized["summary"],
    }


def admin_list_orders(
    *, page: int = 1, page_size: int = 20, status: str | None = None, q: str | None = None
) -> tuple[list[dict], int]:
    qs = Order.objects.prefetch_related("items").all()
    if status:
        qs = qs.filter(status=status)
    if q and q.strip():
        needle = q.strip()
        qs = qs.filter(
            Q(order_no__icontains=needle)
            | Q(guest_email__icontains=needle)
            | Q(guest_phone__icontains=needle)
        )

    total = qs.count()
    offset = (page - 1) * page_size
    rows = list(qs[offset : offset + page_size])
    summaries = [
        {
            "order_no": o.order_no,
            "status": o.status,
            "payment_status": o.payment_status,
            "total_paise": o.total_paise,
            "item_count": sum(i.qty for i in o.items.all()),
            "placed_at": o.placed_at.isoformat(),
        }
        for o in rows
    ]
    return summaries, total


def admin_list_return_requests(
    *, page: int = 1, page_size: int = 50, status: str | None = None
) -> tuple[list[dict], int]:
    qs = ReturnRequest.objects.select_related("order", "order__user").all()
    if status:
        qs = qs.filter(status=status)
    total = qs.count()
    offset = (page - 1) * page_size
    rows = list(qs[offset : offset + page_size])
    items = [
        {
            "id": str(rr.id),
            "order_no": rr.order.order_no,
            "order_status": rr.order.status,
            "order_total_paise": rr.order.total_paise,
            "customer_email": rr.order.guest_email or (rr.order.user.email if rr.order.user else ""),
            "reason_code": rr.reason_code,
            "reason_label": rr.get_reason_code_display(),
            "reason_note": rr.reason_note,
            "requested_amount_paise": rr.requested_amount_paise,
            "status": rr.status,
            "resolution_note": rr.resolution_note,
            "restock": rr.restock,
            "refund_id": str(rr.refund_id) if rr.refund_id else None,
            "resolved_at": rr.resolved_at.isoformat() if rr.resolved_at else None,
            "created_at": rr.created_at.isoformat(),
        }
        for rr in rows
    ]
    return items, total
