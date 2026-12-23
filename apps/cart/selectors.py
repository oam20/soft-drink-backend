from apps.cart.models import Cart
from apps.catalog.models import Product
from apps.inventory.selectors import get_available_qty, get_reserved_qty_map
from apps.pricing.services import compute_line_tax_inclusive, compute_shipping_paise


def serialize_cart(*, cart: Cart | None) -> dict:
    if not cart:
        shipping, remaining = compute_shipping_paise(subtotal_paise=0)
        return {
            "id": None,
            "items": [],
            "summary": {
                "subtotal_paise": 0,
                "discount_paise": 0,
                "shipping_paise": shipping,
                "tax_included_paise": 0,
                "total_paise": 0,
                "free_shipping_remaining_paise": remaining,
            },
            "warnings": [],
        }

    cart_items = list(
        cart.items.select_related("variant__product")
        .prefetch_related("variant__product__media")
        .all()
    )
    if not cart_items:
        shipping, remaining = compute_shipping_paise(subtotal_paise=0)
        return {
            "id": str(cart.id),
            "items": [],
            "summary": {
                "subtotal_paise": 0,
                "discount_paise": 0,
                "shipping_paise": shipping,
                "tax_included_paise": 0,
                "total_paise": 0,
                "free_shipping_remaining_paise": remaining,
            },
            "warnings": [],
        }

    lines = []
    warnings = []
    subtotal = 0
    tax_included = 0
    reserved_map = get_reserved_qty_map([item.variant_id for item in cart_items])

    for item in cart_items:
        v = item.variant
        p = v.product
        avail = get_available_qty(v, reserved_qty=reserved_map.get(v.id, 0))
        if not v.is_active or p.status != Product.STATUS_ACTIVE or avail == 0:
            warnings.append(f"{p.name} ({v.label}) is currently unavailable.")
            continue

        effective_qty = item.qty
        if effective_qty > avail:
            effective_qty = avail
            item.qty = avail
            item.save(update_fields=["qty"])
            warnings.append(f"Adjusted {p.name} ({v.label}) quantity to {avail} available.")

        if effective_qty <= 0:
            continue

        line_gross = v.price_paise * effective_qty
        tax_split = compute_line_tax_inclusive(
            line_gross_paise=line_gross,
            gst_rate_bps=p.gst_rate_bps,
            place_of_supply_state="",
        )
        subtotal += line_gross
        tax_included += tax_split.tax_paise

        media_qs = p.media.all()
        image_url = media_qs[0].url if media_qs else None
        lines.append(
            {
                "id": str(item.id),
                "variant_id": str(v.id),
                "sku": v.sku,
                "product_slug": p.slug,
                "product_name": p.name,
                "variant_label": v.label,
                "image_url": image_url,
                "qty": effective_qty,
                "unit_price_paise": v.price_paise,
                "line_total_paise": line_gross,
                "max_qty": avail,
            }
        )

    shipping, remaining = compute_shipping_paise(subtotal_paise=subtotal)
    return {
        "id": str(cart.id),
        "items": lines,
        "summary": {
            "subtotal_paise": subtotal,
            "discount_paise": 0,
            "shipping_paise": shipping,
            "tax_included_paise": tax_included,
            "total_paise": subtotal + shipping,
            "free_shipping_remaining_paise": remaining,
        },
        "warnings": warnings,
    }
