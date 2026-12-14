from datetime import timedelta
from uuid import UUID
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload
from app.core.config import Settings
from app.core.problems import ProblemException
from app.core.security import generate_opaque_token, hash_token, utc_now
from app.models import Cart, CartItem, ProductVariant, StockReservation, User
from app.services.pricing_service import compute_line_tax_inclusive, compute_shipping_paise


def _available_qty(db: Session, variant: ProductVariant) -> int:
    now = utc_now()
    reserved = int(
        db.scalar(
            select(func.coalesce(func.sum(StockReservation.qty), 0)).where(
                StockReservation.variant_id == variant.id,
                StockReservation.status == "active",
                StockReservation.expires_at > now,
            )
        )
        or 0
    )
    return max(0, variant.stock_on_hand - reserved)


def resolve_cart(
    db: Session,
    *,
    user: User | None,
    raw_cart_token: str | None,
    create_if_missing: bool,
) -> tuple[Cart | None, str | None]:
    """Resolve user or guest cart. Returns (cart, newly_minted_raw_cart_token)."""
    now = utc_now()
    if user:
        cart = db.scalar(
            select(Cart)
            .options(
                selectinload(Cart.items)
                .selectinload(CartItem.variant)
                .selectinload(ProductVariant.product)
            )
            .where(Cart.user_id == user.id)
        )
        if not cart and create_if_missing:
            cart = Cart(user_id=user.id, expires_at=now + timedelta(days=30))
            db.add(cart)
            db.commit()
            db.refresh(cart)
        return cart, None

    if raw_cart_token:
        digest = hash_token(raw_cart_token)
        cart = db.scalar(
            select(Cart)
            .options(
                selectinload(Cart.items)
                .selectinload(CartItem.variant)
                .selectinload(ProductVariant.product)
            )
            .where(Cart.session_token_hash == digest)
        )
        if cart:
            return cart, None

    if not create_if_missing:
        return None, None

    new_token = generate_opaque_token(24)
    cart = Cart(
        session_token_hash=hash_token(new_token),
        expires_at=now + timedelta(days=30),
    )
    db.add(cart)
    db.commit()
    db.refresh(cart)
    return cart, new_token


def merge_guest_cart_to_user(
    db: Session, *, user: User, raw_cart_token: str | None
) -> None:
    if not raw_cart_token:
        return
    digest = hash_token(raw_cart_token)
    guest_cart = db.scalar(
        select(Cart)
        .options(selectinload(Cart.items))
        .where(Cart.session_token_hash == digest, Cart.user_id.is_(None))
    )
    if not guest_cart or not guest_cart.items:
        return

    user_cart = db.scalar(
        select(Cart).options(selectinload(Cart.items)).where(Cart.user_id == user.id)
    )
    if not user_cart:
        guest_cart.user_id = user.id
        guest_cart.session_token_hash = None
        db.commit()
        return

    by_variant = {item.variant_id: item for item in user_cart.items}
    for g_item in guest_cart.items:
        if g_item.variant_id in by_variant:
            by_variant[g_item.variant_id].qty = min(
                999, by_variant[g_item.variant_id].qty + g_item.qty
            )
        else:
            db.add(
                CartItem(
                    cart_id=user_cart.id,
                    variant_id=g_item.variant_id,
                    qty=g_item.qty,
                )
            )
    db.delete(guest_cart)
    db.commit()


def serialize_cart(
    db: Session, *, cart: Cart | None, settings: Settings
) -> dict:
    if not cart or not cart.items:
        shipping, remaining = compute_shipping_paise(
            subtotal_paise=0, settings=settings
        )
        return {
            "id": cart.id if cart else None,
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

    # Reload items cleanly with variant + product + media
    items = list(
        db.scalars(
            select(CartItem)
            .options(
                selectinload(CartItem.variant).selectinload(ProductVariant.product)
            )
            .where(CartItem.cart_id == cart.id)
            .order_by(CartItem.added_at.asc())
        )
    )

    for item in items:
        v = item.variant
        p = v.product
        avail = _available_qty(db, v)
        if not v.is_active or p.status != "active" or avail == 0:
            warnings.append(f"{p.name} ({v.label}) is currently unavailable.")
            max_q = 0
            effective_qty = 0
        else:
            max_q = avail
            effective_qty = item.qty
            if effective_qty > avail:
                effective_qty = avail
                item.qty = avail
                db.commit()
                warnings.append(
                    f"Adjusted {p.name} ({v.label}) quantity to {avail} available."
                )

        if effective_qty <= 0:
            continue

        line_gross = v.price_paise * effective_qty
        tax_split = compute_line_tax_inclusive(
            line_gross_paise=line_gross,
            gst_rate_bps=p.gst_rate_bps,
            place_of_supply_state=settings.SELLER_STATE_CODE,
            seller_state_code=settings.SELLER_STATE_CODE,
        )
        subtotal += line_gross
        tax_included += tax_split.tax_paise

        image_url = p.media[0].url if p.media else None
        lines.append(
            {
                "id": item.id,
                "variant_id": v.id,
                "sku": v.sku,
                "product_slug": p.slug,
                "product_name": p.name,
                "variant_label": v.label,
                "image_url": image_url,
                "qty": effective_qty,
                "unit_price_paise": v.price_paise,
                "line_total_paise": line_gross,
                "max_qty": max_q,
            }
        )

    shipping, remaining = compute_shipping_paise(
        subtotal_paise=subtotal, settings=settings
    )
    return {
        "id": cart.id,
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


def add_item(
    db: Session,
    *,
    cart: Cart,
    variant_id: UUID | None,
    sku: str | None,
    qty: int,
    settings: Settings,
) -> dict:
    if variant_id:
        variant = db.scalar(
            select(ProductVariant)
            .options(selectinload(ProductVariant.product))
            .where(ProductVariant.id == variant_id)
        )
    elif sku:
        variant = db.scalar(
            select(ProductVariant)
            .options(selectinload(ProductVariant.product))
            .where(ProductVariant.sku == sku)
        )
    else:
        raise ProblemException(
            status_code=422,
            code="validation_failed",
            title="Variant identifier required",
            detail="Provide variant_id or sku when adding to cart.",
        )

    if not variant or not variant.is_active or variant.product.status != "active":
        raise ProblemException(
            status_code=404,
            code="not_found",
            title="Product variant not found",
            detail="Requested drink variant is not available.",
        )

    avail = _available_qty(db, variant)
    existing = db.scalar(
        select(CartItem).where(
            CartItem.cart_id == cart.id, CartItem.variant_id == variant.id
        )
    )
    desired = qty + (existing.qty if existing else 0)
    if avail == 0 or desired > avail:
        raise ProblemException(
            status_code=409,
            code="out_of_stock",
            title="Insufficient stock",
            detail=f"Only {avail} unit(s) available for {variant.label}.",
        )

    if existing:
        existing.qty = desired
    else:
        db.add(CartItem(cart_id=cart.id, variant_id=variant.id, qty=desired))
    db.commit()
    return serialize_cart(db, cart=cart, settings=settings)


def update_item_qty(
    db: Session,
    *,
    cart: Cart,
    item_id: UUID,
    qty: int,
    settings: Settings,
) -> dict:
    item = db.scalar(
        select(CartItem)
        .options(selectinload(CartItem.variant))
        .where(CartItem.id == item_id, CartItem.cart_id == cart.id)
    )
    if not item:
        raise ProblemException(status_code=404, code="not_found", title="Cart item not found")

    avail = _available_qty(db, item.variant)
    if avail == 0 or qty > avail:
        raise ProblemException(
            status_code=409,
            code="out_of_stock",
            title="Insufficient stock",
            detail=f"Only {avail} unit(s) currently available.",
        )

    item.qty = qty
    db.commit()
    return serialize_cart(db, cart=cart, settings=settings)


def remove_item(
    db: Session, *, cart: Cart, item_id: UUID, settings: Settings
) -> dict:
    item = db.scalar(
        select(CartItem).where(CartItem.id == item_id, CartItem.cart_id == cart.id)
    )
    if not item:
        raise ProblemException(status_code=404, code="not_found", title="Cart item not found")
    db.delete(item)
    db.commit()
    return serialize_cart(db, cart=cart, settings=settings)
