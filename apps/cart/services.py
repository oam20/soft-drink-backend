from django.db import transaction

from apps.cart.models import Cart, CartItem
from apps.cart.selectors import serialize_cart
from apps.catalog.models import Product, ProductVariant
from apps.inventory.selectors import get_available_qty, get_reserved_qty_map
from shared.exceptions import DomainError
from shared.security import generate_opaque_token, hash_token


def resolve_cart(*, user, raw_cart_token: str | None, create_if_missing: bool) -> tuple[Cart | None, str | None]:
    if user and getattr(user, "is_authenticated", False):
        cart = Cart.objects.filter(user=user).first()
        if not cart and create_if_missing:
            cart = Cart.objects.create(user=user)
        return cart, None

    if raw_cart_token:
        cart = Cart.objects.filter(cookie_token_hash=hash_token(raw_cart_token)).first()
        if cart:
            return cart, None

    if not create_if_missing:
        return None, None

    new_raw = generate_opaque_token(24)
    cart = Cart.objects.create(cookie_token_hash=hash_token(new_raw))
    return cart, new_raw


@transaction.atomic
def merge_guest_cart_to_user(*, user, raw_cart_token: str | None) -> None:
    if not raw_cart_token:
        return
    guest_cart = Cart.objects.filter(cookie_token_hash=hash_token(raw_cart_token)).first()
    if not guest_cart:
        return

    guest_items = list(guest_cart.items.all())
    if not guest_items:
        guest_cart.delete()
        return

    user_cart, _ = Cart.objects.get_or_create(user=user)
    existing_by_variant = {ci.variant_id: ci for ci in user_cart.items.all()}
    for g_item in guest_items:
        if g_item.variant_id in existing_by_variant:
            target = existing_by_variant[g_item.variant_id]
            target.qty = min(999, target.qty + g_item.qty)
            target.save(update_fields=["qty"])
        else:
            CartItem.objects.create(cart=user_cart, variant_id=g_item.variant_id, qty=g_item.qty)

    guest_cart.delete()


def _resolve_variant(*, variant_id, sku: str | None) -> ProductVariant:
    variant = None
    if variant_id:
        variant = ProductVariant.objects.select_related("product").filter(id=variant_id).first()
    elif sku:
        variant = ProductVariant.objects.select_related("product").filter(sku=sku.strip()).first()

    if not variant or not variant.is_active or variant.product.status != Product.STATUS_ACTIVE:
        raise DomainError(
            status_code=404,
            code="VARIANT_NOT_FOUND",
            message="The requested beverage format is not available.",
        )
    return variant


@transaction.atomic
def add_items(*, cart: Cart, entries: list[dict]) -> dict:
    variant_ids = [e["variant_id"] for e in entries if e.get("variant_id")]
    skus = [e["sku"].strip() for e in entries if e.get("sku") and e["sku"].strip()]

    by_id: dict = {}
    by_sku: dict[str, ProductVariant] = {}
    if variant_ids:
        for v in ProductVariant.objects.select_related("product").filter(id__in=variant_ids):
            by_id[v.id] = v
            by_sku[v.sku] = v
    if skus:
        for v in ProductVariant.objects.select_related("product").filter(sku__in=skus):
            by_id[v.id] = v
            by_sku[v.sku] = v

    resolved_variants: list[tuple[ProductVariant, int]] = []
    for entry in entries:
        vid = entry.get("variant_id")
        raw_sku = (entry.get("sku") or "").strip()
        variant = by_id.get(vid) if vid else by_sku.get(raw_sku)
        if not variant or not variant.is_active or variant.product.status != Product.STATUS_ACTIVE:
            raise DomainError(
                status_code=404,
                code="VARIANT_NOT_FOUND",
                message="The requested beverage format is not available.",
            )
        resolved_variants.append((variant, int(entry.get("qty", 1))))

    # Aggregate requested qty per variant in case a batch lists the same SKU twice
    qty_by_variant_id: dict = {}
    variant_obj_map: dict[object, ProductVariant] = {}
    for variant, add_qty in resolved_variants:
        variant_obj_map[variant.id] = variant
        qty_by_variant_id[variant.id] = qty_by_variant_id.get(variant.id, 0) + add_qty

    reserved_map = get_reserved_qty_map(list(variant_obj_map.keys()))
    existing_items = {
        ci.variant_id: ci
        for ci in CartItem.objects.filter(cart=cart, variant_id__in=variant_obj_map.keys())
    }

    for vid, add_qty in qty_by_variant_id.items():
        variant = variant_obj_map[vid]
        avail = get_available_qty(variant, reserved_qty=reserved_map.get(vid, 0))
        if avail <= 0:
            raise DomainError(
                status_code=409,
                code="OUT_OF_STOCK",
                message=f"{variant.product.name} ({variant.label}) is currently out of stock.",
                fields={"quantity": ["Out of stock."]},
            )
        existing = existing_items.get(vid)
        desired = (existing.qty if existing else 0) + add_qty
        if desired > avail:
            raise DomainError(
                status_code=409,
                code="INSUFFICIENT_STOCK",
                message=f"Only {avail} unit(s) available for {variant.product.name} ({variant.label}).",
                fields={"quantity": [f"Only {avail} items are available."]},
            )
        if existing:
            existing.qty = desired
            existing.save(update_fields=["qty"])
        else:
            CartItem.objects.create(cart=cart, variant=variant, qty=desired)

    return serialize_cart(cart=cart)


@transaction.atomic
def add_item(*, cart: Cart, variant_id, sku: str | None, qty: int) -> dict:
    return add_items(cart=cart, entries=[{"variant_id": variant_id, "sku": sku, "qty": qty}])


@transaction.atomic
def update_item_qty(*, cart: Cart, item_id, qty: int) -> dict:
    item = CartItem.objects.select_related("variant__product").filter(id=item_id, cart=cart).first()
    if not item:
        raise DomainError(status_code=404, code="NOT_FOUND", message="Cart item not found.")

    if qty <= 0:
        item.delete()
        return serialize_cart(cart=cart)

    if qty > item.qty:
        avail = get_available_qty(item.variant)
        if qty > avail:
            raise DomainError(
                status_code=409,
                code="INSUFFICIENT_STOCK",
                message=f"Only {avail} unit(s) available.",
                fields={"quantity": [f"Only {avail} items are available."]},
            )

    item.qty = qty
    item.save(update_fields=["qty"])
    return serialize_cart(cart=cart)


@transaction.atomic
def remove_item(*, cart: Cart, item_id) -> dict:
    item = CartItem.objects.filter(id=item_id, cart=cart).first()
    if not item:
        raise DomainError(status_code=404, code="NOT_FOUND", message="Cart item not found.")
    item.delete()
    return serialize_cart(cart=cart)
