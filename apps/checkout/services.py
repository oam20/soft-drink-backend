from datetime import timedelta

from django.conf import settings
from django.db import transaction

from apps.catalog.models import Pincode, Product, ProductVariant
from apps.customers.settings_store import get_runtime_store_config
from apps.inventory.selectors import get_available_qty
from apps.inventory.services import reserve_stock_for_order
from apps.orders.models import Order, OrderEvent, OrderItem
from apps.orders.services import generate_order_no
from apps.payments.gateway import create_razorpay_order, is_mock_razorpay
from apps.payments.models import Payment
from apps.pricing.services import compute_line_tax_inclusive, compute_shipping_paise
from shared.exceptions import DomainError
from shared.security import utc_now


def _validate_cart_and_pincode(*, cart, shipping_address: dict):
    if not cart:
        raise DomainError(status_code=422, code="EMPTY_CART", message="Your cart is empty.")
    items = list(cart.items.select_related("variant__product").order_by("variant_id"))
    if not items:
        raise DomainError(status_code=422, code="EMPTY_CART", message="Your cart is empty.")

    pin = Pincode.objects.filter(pincode=shipping_address["pincode"]).first()
    if not pin or not pin.is_serviceable:
        raise DomainError(
            status_code=409,
            code="PINCODE_NOT_SERVICEABLE",
            message=f"PIN {shipping_address['pincode']} is not currently serviceable.",
            fields={"pincode": [f"PIN {shipping_address['pincode']} is not currently serviceable."]},
        )
    return items


def build_checkout_quote(*, cart, shipping_address: dict) -> dict:
    items = _validate_cart_and_pincode(cart=cart, shipping_address=shipping_address)
    subtotal = 0
    tax_total = 0
    place_of_supply = shipping_address["state_code"]

    for item in items:
        variant = item.variant
        product = variant.product if variant else None
        if not variant or not product or not variant.is_active or product.status != Product.STATUS_ACTIVE:
            raise DomainError(
                status_code=409,
                code="ITEM_UNAVAILABLE",
                message="An item in your cart is unavailable.",
            )
        available = get_available_qty(variant)
        if item.qty > available:
            raise DomainError(
                status_code=409,
                code="OUT_OF_STOCK",
                message=f"Only {available} unit(s) available for {product.name} ({variant.label}).",
                fields={"quantity": [f"Only {available} items are available."]},
            )
        line_gross = variant.price_paise * item.qty
        tax_total += compute_line_tax_inclusive(
            line_gross_paise=line_gross,
            gst_rate_bps=product.gst_rate_bps,
            place_of_supply_state=place_of_supply,
        ).tax_paise
        subtotal += line_gross

    shipping, _ = compute_shipping_paise(subtotal_paise=subtotal)
    return {
        "subtotal_paise": subtotal,
        "discount_paise": 0,
        "shipping_paise": shipping,
        "tax_included_paise": tax_total,
        "total_paise": subtotal + shipping,
        "currency": "INR",
        "quote_expires_at": (utc_now() + timedelta(minutes=15)).isoformat(),
    }


@transaction.atomic
def create_checkout(*, cart, user, data: dict, idempotency_key: str | None) -> dict:
    if not user or not getattr(user, "is_authenticated", False):
        raise DomainError(
            status_code=401,
            code="AUTH_REQUIRED",
            message="Please sign in before placing an order.",
        )

    if idempotency_key:
        existing_order = (
            Order.objects.prefetch_related("payments")
            .filter(idempotency_key=idempotency_key)
            .first()
        )
        if existing_order:
            existing_payment = existing_order.payments.first()
            ttl_min = get_runtime_store_config()["reservation_ttl_minutes"]
            return {
                "order_no": existing_order.order_no,
                "razorpay_order_id": existing_payment.provider_order_id if existing_payment else "",
                "razorpay_key_id": settings.RAZORPAY_KEY_ID,
                "amount_paise": existing_order.total_paise,
                "currency": "INR",
                "reservation_expires_at": (
                    utc_now() + timedelta(minutes=ttl_min)
                ).isoformat(),
                "is_mock_mode": is_mock_razorpay(),
                "prefill": {
                    "name": existing_order.shipping_address.get("full_name", "Customer"),
                    "email": existing_order.guest_email or "",
                    "contact": existing_order.guest_phone or "",
                },
            }

    shipping_address = data["shipping_address"]
    contact = data["contact"]
    items = _validate_cart_and_pincode(cart=cart, shipping_address=shipping_address)
    place_of_supply = shipping_address["state_code"]

    subtotal = 0
    tax_total = 0
    snapshot_lines: list[dict] = []

    for item in items:
        variant = ProductVariant.objects.select_for_update().select_related("product").get(id=item.variant_id)
        product = variant.product
        if not variant.is_active or product.status != Product.STATUS_ACTIVE:
            raise DomainError(
                status_code=409,
                code="ITEM_UNAVAILABLE",
                message=f"{product.name} ({variant.label}) is no longer available.",
            )
        available = get_available_qty(variant)
        if item.qty > available:
            raise DomainError(
                status_code=409,
                code="OUT_OF_STOCK",
                message=f"Only {available} unit(s) available for {product.name} ({variant.label}).",
                fields={"quantity": [f"Only {available} items are available."]},
            )
        line_gross = variant.price_paise * item.qty
        tax_split = compute_line_tax_inclusive(
            line_gross_paise=line_gross,
            gst_rate_bps=product.gst_rate_bps,
            place_of_supply_state=place_of_supply,
        )
        subtotal += line_gross
        tax_total += tax_split.tax_paise
        snapshot_lines.append(
            {
                "variant": variant,
                "sku": variant.sku,
                "product_name": product.name,
                "variant_label": variant.label,
                "hsn_code": product.hsn_code,
                "qty": item.qty,
                "unit_price_paise": variant.price_paise,
                "line_gross_paise": line_gross,
                "gst_rate_bps": product.gst_rate_bps,
                "taxable_value_paise": tax_split.taxable_value_paise,
                "cgst_paise": tax_split.cgst_paise,
                "sgst_paise": tax_split.sgst_paise,
                "igst_paise": tax_split.igst_paise,
            }
        )

    shipping, _ = compute_shipping_paise(subtotal_paise=subtotal)
    total = subtotal + shipping

    expected_total = data.get("expected_total_paise")
    if expected_total is not None and expected_total != total:
        raise DomainError(
            status_code=409,
            code="PRICE_CHANGED",
            message=f"Cart total changed on server (now ₹{total / 100:.2f}). Please review and retry.",
        )

    cfg = get_runtime_store_config()
    order = Order.objects.create(
        order_no=generate_order_no(),
        user=user if (user and getattr(user, "is_authenticated", False)) else None,
        guest_email=contact["email"].strip().lower(),
        guest_phone=contact["phone"],
        status=Order.STATUS_PENDING,
        payment_status="pending",
        currency="INR",
        subtotal_paise=subtotal,
        discount_paise=0,
        shipping_paise=shipping,
        tax_total_paise=tax_total,
        total_paise=total,
        shipping_address=shipping_address,
        place_of_supply_state=place_of_supply,
        seller_state_code=cfg["seller_state_code"],
        seller_gstin=cfg["seller_gstin"],
        seller_fssai=cfg["seller_fssai"],
        customer_note=data.get("customer_note"),
        idempotency_key=idempotency_key,
    )

    for line in snapshot_lines:
        OrderItem.objects.create(order=order, **line)

    ttl = reserve_stock_for_order(order_id=order.id, cart_items=items)
    reservation_expires_at = utc_now() + ttl

    rzp_order_id = create_razorpay_order(amount_paise=total, receipt=order.order_no)
    Payment.objects.create(
        order=order,
        provider="razorpay",
        provider_order_id=rzp_order_id,
        amount_paise=total,
        currency="INR",
        status="created",
    )
    OrderEvent.objects.create(
        order=order,
        status=Order.STATUS_PENDING,
        event_type="order.placed",
        note=f"Order created awaiting payment ({rzp_order_id})",
        actor=user if (user and getattr(user, "is_authenticated", False)) else None,
    )

    # Remove ordered products from the cart immediately once the order is placed
    ordered_variant_ids = [line["variant"].id for line in snapshot_lines]
    cart.items.filter(variant_id__in=ordered_variant_ids).delete()

    return {
        "order_no": order.order_no,
        "razorpay_order_id": rzp_order_id,
        "razorpay_key_id": settings.RAZORPAY_KEY_ID,
        "amount_paise": total,
        "currency": "INR",
        "reservation_expires_at": reservation_expires_at.isoformat(),
        "is_mock_mode": is_mock_razorpay(),
        "prefill": {
            "name": shipping_address["full_name"],
            "email": contact["email"].strip().lower(),
            "contact": contact["phone"],
        },
    }
