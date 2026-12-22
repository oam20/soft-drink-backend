import json
import secrets
from datetime import timedelta
from uuid import UUID
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session, selectinload
from app.core.config import Settings
from app.core.problems import ProblemException
from app.core.security import utc_now
from app.models import (
    AuditLog,
    Cart,
    CartItem,
    EmailLog,
    Order,
    OrderEvent,
    OrderItem,
    Payment,
    Pincode,
    ProductVariant,
    Refund,
    Shipment,
    StockMovement,
    StockReservation,
    User,
    WebhookEvent,
)
from app.schemas.phase4 import (
    AdminOrderStatusUpdate,
    AdminRefundRequest,
    CheckoutRequest,
    ShipmentInput,
)
from app.services.payment_service import (
    create_razorpay_order,
    is_mock_razorpay,
    verify_checkout_signature,
    verify_webhook_signature,
)
from app.services.pricing_service import (
    compute_line_tax_inclusive,
    compute_shipping_paise,
)

ALLOWED_ORDER_TRANSITIONS: dict[str, set[str]] = {
    "pending_payment": {"paid", "payment_failed", "cancelled"},
    "payment_failed": {"pending_payment", "cancelled"},
    "paid": {"processing", "cancelled", "refunded"},
    "processing": {"shipped", "cancelled", "refunded"},
    "shipped": {"out_for_delivery", "delivered", "refunded"},
    "out_for_delivery": {"delivered"},
    "delivered": {"refunded"},
}


def build_checkout_quote(
    db: Session,
    *,
    cart: Cart | None,
    shipping_address,
    settings: Settings,
) -> dict:
    if not cart:
        raise ProblemException(status_code=422, code="empty_cart", title="Cart is empty")

    items = list(db.scalars(
        select(CartItem)
        .options(selectinload(CartItem.variant).selectinload(ProductVariant.product))
        .where(CartItem.cart_id == cart.id)
        .order_by(CartItem.variant_id.asc())
    ))
    if not items:
        raise ProblemException(status_code=422, code="empty_cart", title="Cart is empty")

    pin = db.get(Pincode, shipping_address.pincode)
    if not pin or not pin.is_serviceable:
        raise ProblemException(
            status_code=409,
            code="pincode_not_serviceable",
            title="Delivery unavailable for pincode",
            detail=f"PIN {shipping_address.pincode} is not currently serviceable.",
        )

    now = utc_now()
    subtotal = 0
    tax_total = 0
    for item in items:
        variant = item.variant
        product = variant.product if variant else None
        if not variant or not product or not variant.is_active or product.status != "active":
            raise ProblemException(status_code=409, code="item_unavailable", title="Item unavailable")
        reserved = int(db.scalar(select(func.coalesce(func.sum(StockReservation.qty), 0)).where(
            StockReservation.variant_id == variant.id,
            StockReservation.status == "active",
            StockReservation.expires_at > now,
        )) or 0)
        available = max(0, variant.stock_on_hand - reserved)
        if item.qty > available:
            raise ProblemException(
                status_code=409,
                code="out_of_stock",
                title="Out of stock",
                detail=f"Only {available} unit(s) available for {product.name} ({variant.label}).",
            )
        line_gross = variant.price_paise * item.qty
        tax_total += compute_line_tax_inclusive(
            line_gross_paise=line_gross,
            gst_rate_bps=product.gst_rate_bps,
            place_of_supply_state=shipping_address.state_code,
            seller_state_code=settings.SELLER_STATE_CODE,
        ).tax_paise
        subtotal += line_gross

    shipping, _ = compute_shipping_paise(subtotal_paise=subtotal, settings=settings)
    return {
        "subtotal_paise": subtotal,
        "discount_paise": 0,
        "shipping_paise": shipping,
        "tax_included_paise": tax_total,
        "total_paise": subtotal + shipping,
        "currency": "INR",
        "quote_expires_at": now + timedelta(minutes=5),
    }


def _generate_order_no(db: Session) -> str:
    if db.bind and db.bind.dialect.name == "postgresql":
        return str(db.scalar(text("SELECT generate_order_no('SD')")))
    now = utc_now()
    suffix = secrets.randbelow(900000) + 100000
    return f"SD-{now.strftime('%Y%m%d')}-{suffix}"


def _serialize_order(order: Order, settings: Settings) -> dict:
    item_count = sum(item.qty for item in order.items)
    shipping, free_rem = compute_shipping_paise(
        subtotal_paise=order.subtotal_paise, settings=settings
    )
    return {
        "order_no": order.order_no,
        "status": order.status,
        "payment_status": order.payment_status,
        "total_paise": order.total_paise,
        "item_count": item_count,
        "placed_at": order.placed_at,
        "contact_email": order.contact_email,
        "contact_phone": order.contact_phone,
        "shipping_address": order.shipping_address,
        "place_of_supply_state": order.place_of_supply_state,
        "seller_state_code": settings.SELLER_STATE_CODE,
        "seller_gstin": settings.SELLER_GSTIN,
        "seller_fssai": settings.SELLER_FSSAI,
        "summary": {
            "subtotal_paise": order.subtotal_paise,
            "discount_paise": order.discount_paise,
            "shipping_paise": order.shipping_paise,
            "tax_included_paise": order.tax_paise,
            "total_paise": order.total_paise,
            "free_shipping_remaining_paise": 0 if order.shipping_paise == 0 else free_rem,
        },
        "items": [
            {
                "sku": it.sku,
                "product_name": it.product_name,
                "variant_label": it.variant_label,
                "hsn_code": it.hsn_code,
                "qty": it.qty,
                "unit_price_paise": it.unit_price_paise,
                "line_gross_paise": it.line_gross_paise,
                "gst_rate_bps": it.gst_rate_bps,
                "taxable_value_paise": it.taxable_value_paise,
                "cgst_paise": it.cgst_paise,
                "sgst_paise": it.sgst_paise,
                "igst_paise": it.igst_paise,
            }
            for it in order.items
        ],
        "timeline": [
            {
                "status": ev.to_status,
                "event_type": ev.event_type,
                "note": ev.note,
                "at": ev.created_at,
            }
            for ev in order.events
        ],
        "shipments": [
            {
                "id": sh.id,
                "carrier": sh.carrier,
                "awb": sh.awb,
                "tracking_url": sh.tracking_url,
                "status": sh.status,
                "shipped_at": sh.shipped_at,
                "delivered_at": sh.delivered_at,
            }
            for sh in order.shipments
        ],
        "invoice_no": order.invoice_no,
        "invoice_available": order.payment_status in ("paid", "refunded", "partially_refunded"),
    }


def _load_order(db: Session, order_no: str) -> Order | None:
    return db.scalar(
        select(Order)
        .options(
            selectinload(Order.items),
            selectinload(Order.events),
            selectinload(Order.shipments),
            selectinload(Order.payments),
        )
        .where(Order.order_no == order_no)
    )


def create_checkout(
    db: Session,
    *,
    cart: Cart | None,
    user: User | None,
    payload: CheckoutRequest,
    idempotency_key: str | None,
    settings: Settings,
) -> dict:
    # 1. Idempotency replay guard
    if idempotency_key:
        existing_order = db.scalar(
            select(Order).where(Order.idempotency_key == idempotency_key)
        )
        if existing_order:
            active_res = db.scalar(
                select(StockReservation)
                .where(StockReservation.order_id == existing_order.id)
                .limit(1)
            )
            return {
                "order_no": existing_order.order_no,
                "razorpay_order_id": existing_order.razorpay_order_id,
                "razorpay_key_id": settings.RAZORPAY_KEY_ID,
                "amount_paise": existing_order.total_paise,
                "currency": "INR",
                "reservation_expires_at": (
                    active_res.expires_at if active_res else existing_order.placed_at
                ),
                "is_mock_mode": is_mock_razorpay(settings),
                "prefill": {
                    "name": existing_order.shipping_address.get("full_name", "Customer"),
                    "email": existing_order.contact_email,
                    "contact": existing_order.contact_phone,
                },
            }

    if not cart:
        raise ProblemException(
            status_code=422,
            code="empty_cart",
            title="Cart is empty",
            detail="Add items to your bag before checking out.",
        )

    cart_items = list(
        db.scalars(
            select(CartItem)
            .options(
                selectinload(CartItem.variant).selectinload(ProductVariant.product)
            )
            .where(CartItem.cart_id == cart.id)
            .order_by(CartItem.variant_id.asc())
        )
    )
    if not cart_items:
        raise ProblemException(
            status_code=422,
            code="empty_cart",
            title="Cart is empty",
            detail="Add items to your bag before checking out.",
        )

    # 2. Validate shipping pincode serviceability
    pin_row = db.get(Pincode, payload.shipping_address.pincode)
    if not pin_row or not pin_row.is_serviceable:
        raise ProblemException(
            status_code=409,
            code="pincode_not_serviceable",
            title="Delivery unavailable for pincode",
            detail=f"PIN {payload.shipping_address.pincode} is not currently serviceable.",
        )

    # 3. Lock variant rows in deterministic ID order to prevent stock races
    variant_ids = [ci.variant_id for ci in cart_items]
    stmt = select(ProductVariant).where(ProductVariant.id.in_(variant_ids)).order_by(ProductVariant.id)
    if db.bind and db.bind.dialect.name == "postgresql":
        stmt = stmt.with_for_update()
    locked_variants = {v.id: v for v in db.scalars(stmt)}

    now = utc_now()
    place_of_supply = payload.shipping_address.state_code
    subtotal = 0
    tax_total = 0
    order_items_to_insert: list[OrderItem] = []

    for ci in cart_items:
        v = locked_variants.get(ci.variant_id)
        p = v.product if v else None
        if not v or not p or not v.is_active or p.status != "active":
            raise ProblemException(
                status_code=409,
                code="out_of_stock",
                title="Item unavailable",
                detail="One of the items in your bag is no longer active.",
            )

        reserved = int(
            db.scalar(
                select(func.coalesce(func.sum(StockReservation.qty), 0)).where(
                    StockReservation.variant_id == v.id,
                    StockReservation.status == "active",
                    StockReservation.expires_at > now,
                )
            )
            or 0
        )
        available = max(0, v.stock_on_hand - reserved)
        if ci.qty > available:
            raise ProblemException(
                status_code=409,
                code="out_of_stock",
                title="Out of stock",
                detail=f"Only {available} unit(s) available for {p.name} ({v.label}).",
            )

        line_gross = v.price_paise * ci.qty
        tax_split = compute_line_tax_inclusive(
            line_gross_paise=line_gross,
            gst_rate_bps=p.gst_rate_bps,
            place_of_supply_state=place_of_supply,
            seller_state_code=settings.SELLER_STATE_CODE,
        )
        subtotal += line_gross
        tax_total += tax_split.tax_paise
        order_items_to_insert.append(
            OrderItem(
                variant_id=v.id,
                sku=v.sku,
                product_name=p.name,
                variant_label=v.label,
                hsn_code=p.hsn_code,
                qty=ci.qty,
                unit_price_paise=v.price_paise,
                line_gross_paise=line_gross,
                gst_rate_bps=p.gst_rate_bps,
                taxable_value_paise=tax_split.taxable_value_paise,
                cgst_paise=tax_split.cgst_paise,
                sgst_paise=tax_split.sgst_paise,
                igst_paise=tax_split.igst_paise,
                cess_paise=tax_split.cess_paise,
            )
        )

    shipping, _ = compute_shipping_paise(subtotal_paise=subtotal, settings=settings)
    total = subtotal + shipping

    if payload.expected_total_paise is not None and payload.expected_total_paise != total:
        raise ProblemException(
            status_code=409,
            code="price_changed",
            title="Order total changed",
            detail=f"Current server total is ₹{total / 100:.2f}. Please review your bag and retry.",
        )

    order_no = _generate_order_no(db)
    rzp_order_id = create_razorpay_order(
        amount_paise=total, receipt=order_no, settings=settings
    )
    expires_at = now + timedelta(minutes=settings.RESERVATION_TTL_MINUTES)

    order = Order(
        order_no=order_no,
        user_id=user.id if user else None,
        contact_email=payload.contact.email.strip().lower(),
        contact_phone=payload.contact.phone,
        status="pending_payment",
        payment_status="unpaid",
        currency="INR",
        subtotal_paise=subtotal,
        discount_paise=0,
        shipping_paise=shipping,
        tax_paise=tax_total,
        total_paise=total,
        shipping_address=payload.shipping_address.model_dump(),
        billing_address=payload.billing_address.model_dump() if payload.billing_address else None,
        place_of_supply_state=place_of_supply,
        razorpay_order_id=rzp_order_id,
        coupon_code=payload.coupon_code,
        idempotency_key=idempotency_key,
        customer_note=payload.customer_note,
    )
    db.add(order)
    db.flush()

    for oi in order_items_to_insert:
        oi.order_id = order.id
        db.add(oi)

    for ci in cart_items:
        db.add(
            StockReservation(
                order_id=order.id,
                variant_id=ci.variant_id,
                qty=ci.qty,
                status="active",
                expires_at=expires_at,
            )
        )

    db.add(
        Payment(
            order_id=order.id,
            provider="razorpay",
            razorpay_order_id=rzp_order_id,
            status="created",
            amount_paise=total,
        )
    )
    db.add(
        OrderEvent(
            order_id=order.id,
            from_status=None,
            to_status="pending_payment",
            event_type="status_change",
            note="Order placed; stock reserved for 15 minutes awaiting payment.",
            actor_type="customer",
            actor_id=user.id if user else None,
        )
    )

    # Clear cart items now that stock is held in order reservations
    for ci in cart_items:
        db.delete(ci)

    db.commit()
    return {
        "order_no": order.order_no,
        "razorpay_order_id": rzp_order_id,
        "razorpay_key_id": settings.RAZORPAY_KEY_ID,
        "amount_paise": total,
        "currency": "INR",
        "reservation_expires_at": expires_at,
        "is_mock_mode": is_mock_razorpay(settings),
        "prefill": {
            "name": payload.shipping_address.full_name,
            "email": order.contact_email,
            "contact": order.contact_phone,
        },
    }


def verify_payment_callback(
    db: Session,
    *,
    razorpay_order_id: str,
    razorpay_payment_id: str,
    razorpay_signature: str,
    settings: Settings,
) -> dict:
    order = db.scalar(
        select(Order).where(Order.razorpay_order_id == razorpay_order_id)
    )
    if not order:
        raise ProblemException(
            status_code=404, code="not_found", title="Order not found"
        )

    if not verify_checkout_signature(
        razorpay_order_id=razorpay_order_id,
        razorpay_payment_id=razorpay_payment_id,
        razorpay_signature=razorpay_signature,
        settings=settings,
    ):
        raise ProblemException(
            status_code=400,
            code="invalid_signature",
            title="Invalid payment signature",
            detail="Payment signature verification failed.",
        )

    if order.payment_status == "unpaid":
        order.payment_status = "pending"
        db.add(
            OrderEvent(
                order_id=order.id,
                from_status=order.status,
                to_status=order.status,
                event_type="payment",
                note="Client payment signature verified; awaiting Razorpay webhook confirmation.",
                actor_type="customer",
            )
        )
        db.commit()

    return {
        "order_no": order.order_no,
        "status": order.status,
        "payment_status": order.payment_status,
    }


def _finalize_paid_order(
    db: Session,
    *,
    order: Order,
    razorpay_payment_id: str,
    amount_paise: int,
    method: str | None,
    raw_payload: dict,
    actor_type: str,
) -> None:
    if order.status in ("paid", "processing", "shipped", "out_for_delivery", "delivered"):
        return

    if amount_paise != order.total_paise:
        previous_status = order.status
        order.status = "payment_failed"
        order.payment_status = "failed"
        db.add(
            OrderEvent(
                order_id=order.id,
                from_status=previous_status,
                to_status="payment_failed",
                event_type="payment",
                note=f"Amount mismatch: charged {amount_paise}, expected {order.total_paise}",
                actor_type=actor_type,
            )
        )
        db.commit()
        return

    now = utc_now()
    # Upsert payment row
    pay = db.scalar(
        select(Payment).where(Payment.razorpay_order_id == order.razorpay_order_id)
    )
    if pay:
        pay.razorpay_payment_id = razorpay_payment_id
        pay.status = "captured"
        pay.method = method
        pay.raw = raw_payload
    else:
        db.add(
            Payment(
                order_id=order.id,
                provider="razorpay",
                razorpay_order_id=order.razorpay_order_id or "",
                razorpay_payment_id=razorpay_payment_id,
                status="captured",
                amount_paise=amount_paise,
                method=method,
                raw=raw_payload,
            )
        )

    # Commit reservations & decrement physical stock
    reservations = list(
        db.scalars(
            select(StockReservation).where(
                StockReservation.order_id == order.id,
                StockReservation.status == "active",
            )
        )
    )
    for res in reservations:
        res.status = "committed"
        variant = db.get(ProductVariant, res.variant_id)
        if variant:
            new_bal = max(0, variant.stock_on_hand - res.qty)
            variant.stock_on_hand = new_bal
            db.add(
                StockMovement(
                    variant_id=variant.id,
                    delta=-res.qty,
                    balance_after=new_bal,
                    reason="sale",
                    order_id=order.id,
                    note=f"Committed order {order.order_no}",
                )
            )

    prev_status = order.status
    order.status = "paid"
    order.payment_status = "paid"
    order.paid_at = now
    if not order.invoice_no:
        order.invoice_no = f"INV-{order.order_no}"

    db.add(
        OrderEvent(
            order_id=order.id,
            from_status=prev_status,
            to_status="paid",
            event_type="payment",
            note=f"Payment captured ({razorpay_payment_id}). GST Invoice {order.invoice_no} generated.",
            actor_type=actor_type,
        )
    )
    db.add(
        EmailLog(
            to_email=order.contact_email,
            template="order_confirmation",
            subject=f"Order Confirmed: {order.order_no}",
            status="sent",
            related_order_id=order.id,
            sent_at=now,
        )
    )


def _fail_order_payment(
    db: Session, *, order: Order, reason: str, actor_type: str
) -> None:
    if order.status != "pending_payment":
        return
    reservations = list(
        db.scalars(
            select(StockReservation).where(
                StockReservation.order_id == order.id,
                StockReservation.status == "active",
            )
        )
    )
    for res in reservations:
        res.status = "released"

    order.status = "payment_failed"
    order.payment_status = "failed"
    db.add(
        OrderEvent(
            order_id=order.id,
            from_status="pending_payment",
            to_status="payment_failed",
            event_type="payment",
            note=reason,
            actor_type=actor_type,
        )
    )


def process_razorpay_webhook(
    db: Session,
    *,
    raw_body: bytes,
    signature: str | None,
    event_id_header: str | None,
    settings: Settings,
) -> dict:
    if not verify_webhook_signature(
        raw_body=raw_body,
        signature=signature,
        webhook_secret=settings.RAZORPAY_WEBHOOK_SECRET,
    ):
        raise ProblemException(
            status_code=400,
            code="invalid_signature",
            title="Invalid webhook signature",
            detail="Webhook HMAC verification failed.",
        )

    payload = json.loads(raw_body.decode("utf-8"))
    event_type = payload.get("event", "unknown")
    payment_entity = payload.get("payload", {}).get("payment", {}).get("entity", {})
    event_id = event_id_header or f"{event_type}:{payment_entity.get('id', 'no_id')}"

    existing = db.scalar(
        select(WebhookEvent).where(
            WebhookEvent.provider == "razorpay", WebhookEvent.event_id == event_id
        )
    )
    if existing and existing.status == "processed":
        return {"status": "already_processed"}

    ev_row = existing or WebhookEvent(
        provider="razorpay",
        event_id=event_id,
        event_type=event_type,
        payload=payload,
        status="received",
    )
    if not existing:
        db.add(ev_row)
        db.flush()

    rzp_order_id = payment_entity.get("order_id")
    order = (
        db.scalar(select(Order).where(Order.razorpay_order_id == rzp_order_id))
        if rzp_order_id
        else None
    )

    if order and event_type in ("payment.captured", "order.paid"):
        _finalize_paid_order(
            db,
            order=order,
            razorpay_payment_id=payment_entity.get("id", f"pay_{order.order_no}"),
            amount_paise=int(payment_entity.get("amount", order.total_paise)),
            method=payment_entity.get("method"),
            raw_payload=payload,
            actor_type="webhook",
        )
        ev_row.status = "processed"
    elif order and event_type == "payment.failed":
        _fail_order_payment(
            db,
            order=order,
            reason=payment_entity.get("error_description") or "Payment failed at gateway.",
            actor_type="webhook",
        )
        ev_row.status = "processed"
    else:
        ev_row.status = "ignored"

    ev_row.processed_at = utc_now()
    db.commit()
    return {"status": ev_row.status}


def simulate_test_payment(
    db: Session, *, order_no: str, outcome: str, settings: Settings
) -> dict:
    if not is_mock_razorpay(settings) or settings.APP_ENV == "production":
        raise ProblemException(
            status_code=403,
            code="forbidden",
            title="Test simulator disabled",
            detail="Test payment simulation is only available in non-production placeholder mode.",
        )

    order = _load_order(db, order_no)
    if not order:
        raise ProblemException(status_code=404, code="not_found", title="Order not found")

    if outcome == "captured":
        _finalize_paid_order(
            db,
            order=order,
            razorpay_payment_id=f"pay_mock_{order.order_no.replace('-', '_')}",
            amount_paise=order.total_paise,
            method="upi",
            raw_payload={"simulated": True, "outcome": "captured"},
            actor_type="webhook",
        )
    else:
        _fail_order_payment(
            db,
            order=order,
            reason="Simulated payment failure by user.",
            actor_type="webhook",
        )
    db.commit()
    return _serialize_order(_load_order(db, order_no), settings)


def list_user_orders(
    db: Session, *, user: User, page: int, page_size: int
) -> tuple[list[dict], int]:
    total = int(
        db.scalar(select(func.count(Order.id)).where(Order.user_id == user.id)) or 0
    )
    rows = list(
        db.scalars(
            select(Order)
            .options(selectinload(Order.items))
            .where(Order.user_id == user.id)
            .order_by(Order.placed_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    )
    return [
        {
            "order_no": o.order_no,
            "status": o.status,
            "payment_status": o.payment_status,
            "total_paise": o.total_paise,
            "item_count": sum(i.qty for i in o.items),
            "placed_at": o.placed_at,
        }
        for o in rows
    ], total


def get_user_order(
    db: Session, *, user: User, order_no: str, settings: Settings
) -> dict:
    order = _load_order(db, order_no)
    if not order or (order.user_id != user.id and user.role != "admin"):
        raise ProblemException(status_code=404, code="not_found", title="Order not found")
    return _serialize_order(order, settings)


def cancel_user_order(
    db: Session, *, user: User, order_no: str, settings: Settings
) -> dict:
    order = _load_order(db, order_no)
    if not order or (order.user_id != user.id and user.role != "admin"):
        raise ProblemException(status_code=404, code="not_found", title="Order not found")

    if order.status not in ("pending_payment", "payment_failed", "paid"):
        raise ProblemException(
            status_code=409,
            code="invalid_transition",
            title="Cannot cancel order",
            detail=f"Order is already '{order.status}' and can no longer be cancelled online.",
        )

    now = utc_now()
    prev = order.status
    # Release any active reservations
    for res in db.scalars(
        select(StockReservation).where(
            StockReservation.order_id == order.id, StockReservation.status == "active"
        )
    ):
        res.status = "released"

    # Restock items if already paid/committed, and record refund
    if prev == "paid":
        for oi in order.items:
            v = db.get(ProductVariant, oi.variant_id)
            if v:
                v.stock_on_hand += oi.qty
                db.add(
                    StockMovement(
                        variant_id=v.id,
                        delta=oi.qty,
                        balance_after=v.stock_on_hand,
                        reason="return",
                        order_id=order.id,
                        note=f"Cancelled order {order.order_no}",
                        actor_id=user.id,
                    )
                )
        pay = db.scalar(select(Payment).where(Payment.order_id == order.id))
        if pay:
            db.add(
                Refund(
                    payment_id=pay.id,
                    order_id=order.id,
                    amount_paise=order.total_paise,
                    reason="Customer requested cancellation",
                    status="processed",
                    created_by=user.id,
                )
            )
            order.payment_status = "refunded"

    order.status = "cancelled"
    order.cancelled_at = now
    db.add(
        OrderEvent(
            order_id=order.id,
            from_status=prev,
            to_status="cancelled",
            event_type="status_change",
            note="Cancelled by customer before processing.",
            actor_type="customer",
            actor_id=user.id,
        )
    )
    db.commit()
    return _serialize_order(_load_order(db, order_no), settings)


def track_guest_order(
    db: Session, *, order_no: str, contact: str, settings: Settings
) -> dict:
    clean_order = order_no.strip().upper()
    clean_contact = contact.strip().lower()
    order = _load_order(db, clean_order)
    if not order or (
        order.contact_email.lower() != clean_contact
        and order.contact_phone != contact.strip()
    ):
        raise ProblemException(
            status_code=404,
            code="not_found",
            title="Order not found",
            detail="No order matched that order number and email/phone.",
        )
    return _serialize_order(order, settings)


def build_invoice_data(
    db: Session, *, user: User, order_no: str, settings: Settings
) -> dict:
    order = _load_order(db, order_no)
    if not order or (order.user_id != user.id and user.role != "admin"):
        raise ProblemException(status_code=404, code="not_found", title="Order not found")
    if order.payment_status not in ("paid", "refunded", "partially_refunded"):
        raise ProblemException(
            status_code=409,
            code="invoice_unavailable",
            title="Invoice unavailable",
            detail="Tax invoices are generated once payment is confirmed.",
        )

    serialized = _serialize_order(order, settings)
    return {
        "invoice_no": order.invoice_no or f"INV-{order.order_no}",
        "order_no": order.order_no,
        "issued_at": order.paid_at or order.placed_at,
        "seller_name": f"{settings.BRAND_NAME} Beverages India Pvt. Ltd.",
        "seller_gstin": settings.SELLER_GSTIN,
        "seller_fssai": settings.SELLER_FSSAI,
        "seller_state_code": settings.SELLER_STATE_CODE,
        "buyer_name": order.shipping_address.get("full_name", "Customer"),
        "buyer_email": order.contact_email,
        "buyer_phone": order.contact_phone,
        "place_of_supply_state": order.place_of_supply_state,
        "shipping_address": order.shipping_address,
        "items": serialized["items"],
        "summary": serialized["summary"],
    }


def admin_list_orders(
    db: Session,
    *,
    page: int,
    page_size: int,
    status: str | None = None,
    q: str | None = None,
) -> tuple[list[dict], int]:
    stmt = (
        select(Order)
        .options(selectinload(Order.items))
        .order_by(Order.placed_at.desc())
    )
    count_stmt = select(func.count(Order.id))

    if status:
        stmt = stmt.where(Order.status == status)
        count_stmt = count_stmt.where(Order.status == status)
    if q and q.strip():
        like = f"%{q.strip()}%"
        cond = (
            Order.order_no.ilike(like)
            | Order.contact_email.ilike(like)
            | Order.contact_phone.ilike(like)
        )
        stmt = stmt.where(cond)
        count_stmt = count_stmt.where(cond)

    total = int(db.scalar(count_stmt) or 0)
    rows = list(
        db.scalars(stmt.offset((page - 1) * page_size).limit(page_size)).unique()
    )
    return [
        {
            "order_no": o.order_no,
            "status": o.status,
            "payment_status": o.payment_status,
            "total_paise": o.total_paise,
            "item_count": sum(i.qty for i in o.items),
            "placed_at": o.placed_at,
        }
        for o in rows
    ], total


def admin_transition_status(
    db: Session,
    *,
    order_no: str,
    payload: AdminOrderStatusUpdate,
    admin: User,
    ip: str | None,
    settings: Settings,
) -> dict:
    order = _load_order(db, order_no)
    if not order:
        raise ProblemException(status_code=404, code="not_found", title="Order not found")

    allowed = ALLOWED_ORDER_TRANSITIONS.get(order.status, set())
    if payload.to_status not in allowed:
        raise ProblemException(
            status_code=409,
            code="invalid_transition",
            title="Invalid status transition",
            detail=f"Cannot move order from '{order.status}' to '{payload.to_status}'.",
        )

    prev = order.status
    order.status = payload.to_status
    db.add(
        OrderEvent(
            order_id=order.id,
            from_status=prev,
            to_status=payload.to_status,
            event_type="status_change",
            note=payload.note or f"Status updated by admin to {payload.to_status}",
            actor_type="admin",
            actor_id=admin.id,
        )
    )
    db.add(
        AuditLog(
            actor_id=admin.id,
            action="order.status",
            entity_type="order",
            entity_id=order.order_no,
            before={"status": prev},
            after={"status": payload.to_status},
            ip=ip,
        )
    )
    db.commit()
    return _serialize_order(_load_order(db, order_no), settings)


def admin_create_shipment(
    db: Session,
    *,
    order_no: str,
    payload: ShipmentInput,
    admin: User,
    ip: str | None,
) -> Shipment:
    order = _load_order(db, order_no)
    if not order:
        raise ProblemException(status_code=404, code="not_found", title="Order not found")
    if order.status not in ("paid", "processing"):
        raise ProblemException(
            status_code=409,
            code="invalid_transition",
            title="Order not ready for shipment",
            detail=f"Cannot create shipment when order status is '{order.status}'.",
        )

    now = utc_now()
    shipment = Shipment(
        order_id=order.id,
        carrier=payload.carrier.strip(),
        awb=payload.awb.strip() if payload.awb else None,
        tracking_url=payload.tracking_url.strip() if payload.tracking_url else None,
        status="in_transit",
        shipped_at=now,
    )
    db.add(shipment)

    prev = order.status
    order.status = "shipped"
    db.add(
        OrderEvent(
            order_id=order.id,
            from_status=prev,
            to_status="shipped",
            event_type="shipment",
            note=f"Shipped via {shipment.carrier}" + (f" (AWB: {shipment.awb})" if shipment.awb else ""),
            actor_type="admin",
            actor_id=admin.id,
        )
    )
    db.add(
        EmailLog(
            to_email=order.contact_email,
            template="order_shipped",
            subject=f"Order Shipped: {order.order_no}",
            status="sent",
            related_order_id=order.id,
            sent_at=now,
        )
    )
    db.add(
        AuditLog(
            actor_id=admin.id,
            action="order.ship",
            entity_type="order",
            entity_id=order.order_no,
            before={"status": prev},
            after={"status": "shipped", "carrier": shipment.carrier, "awb": shipment.awb},
            ip=ip,
        )
    )
    db.commit()
    db.refresh(shipment)
    return shipment


def admin_issue_refund(
    db: Session,
    *,
    order_no: str,
    payload: AdminRefundRequest,
    admin: User,
    ip: str | None,
) -> Refund:
    order = _load_order(db, order_no)
    if not order:
        raise ProblemException(status_code=404, code="not_found", title="Order not found")
    pay = db.scalar(
        select(Payment).where(Payment.order_id == order.id, Payment.status == "captured")
    )
    if not pay or payload.amount_paise > order.total_paise:
        raise ProblemException(
            status_code=409,
            code="invalid_refund",
            title="Cannot process refund",
            detail="Order has no captured payment or refund amount exceeds order total.",
        )

    now = utc_now()
    refund = Refund(
        payment_id=pay.id,
        order_id=order.id,
        razorpay_refund_id=f"rfnd_mock_{secrets.token_hex(6)}",
        amount_paise=payload.amount_paise,
        reason=payload.reason.strip(),
        status="processed",
        created_by=admin.id,
    )
    db.add(refund)

    prev = order.status
    order.payment_status = (
        "refunded" if payload.amount_paise == order.total_paise else "partially_refunded"
    )
    if payload.amount_paise == order.total_paise:
        order.status = "refunded"
        pay.status = "refunded"

    db.add(
        OrderEvent(
            order_id=order.id,
            from_status=prev,
            to_status=order.status,
            event_type="payment",
            note=f"Refund of ₹{payload.amount_paise / 100:.2f} processed: {payload.reason}",
            actor_type="admin",
            actor_id=admin.id,
        )
    )
    db.add(
        EmailLog(
            to_email=order.contact_email,
            template="order_refunded",
            subject=f"Refund Processed: {order.order_no}",
            status="sent",
            related_order_id=order.id,
            sent_at=now,
        )
    )
    db.add(
        AuditLog(
            actor_id=admin.id,
            action="order.refund",
            entity_type="order",
            entity_id=order.order_no,
            before={"status": prev},
            after={"status": order.status, "amount_paise": payload.amount_paise},
            ip=ip,
        )
    )
    db.commit()
    db.refresh(refund)
    return refund
