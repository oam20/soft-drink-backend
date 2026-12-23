from datetime import timedelta

from django.db import transaction

from apps.authorization.services import record_audit
from apps.catalog.models import ProductVariant
from apps.customers.settings_store import get_runtime_store_config
from apps.inventory.models import StockMovement, StockReservation
from apps.inventory.selectors import get_available_qty
from shared.exceptions import DomainError
from shared.security import utc_now


@transaction.atomic
def adjust_stock(
    *,
    variant_id,
    delta: int,
    reason: str,
    note: str | None,
    actor,
    ip: str | None = None,
) -> dict:
    if delta == 0:
        raise DomainError(
            status_code=400,
            code="INVALID_DELTA",
            message="Adjustment delta must be non-zero.",
        )

    variant = ProductVariant.objects.select_for_update().filter(id=variant_id).first()
    if not variant:
        raise DomainError(status_code=404, code="NOT_FOUND", message="Variant not found.")

    before_stock = variant.stock_on_hand
    new_balance = before_stock + delta
    if new_balance < 0:
        raise DomainError(
            status_code=409,
            code="INSUFFICIENT_STOCK",
            message=f"Adjustment would result in negative stock ({new_balance}).",
        )

    variant.stock_on_hand = new_balance
    variant.save(update_fields=["stock_on_hand", "updated_at"])

    movement = StockMovement.objects.create(
        variant=variant,
        delta=delta,
        balance_after=new_balance,
        reason=reason,
        note=note,
        actor=actor,
    )
    record_audit(
        actor=actor,
        action="stock.adjust",
        entity_type="product_variant",
        entity_id=str(variant.id),
        before={"stock_on_hand": before_stock},
        after={"stock_on_hand": new_balance, "delta": delta, "reason": reason},
        ip=ip,
    )
    return {
        "variant_id": str(variant.id),
        "sku": variant.sku,
        "stock_on_hand": new_balance,
        "movement_id": movement.id,
    }


def reserve_stock_for_order(*, order_id, cart_items) -> timedelta:
    ttl_minutes = get_runtime_store_config()["reservation_ttl_minutes"]
    expires_at = utc_now() + timedelta(minutes=ttl_minutes)
    for item in cart_items:
        variant = ProductVariant.objects.select_for_update().get(id=item.variant_id)
        available = get_available_qty(variant)
        if item.qty > available:
            raise DomainError(
                status_code=409,
                code="OUT_OF_STOCK",
                message=f"Only {available} unit(s) available for {variant.product.name} ({variant.label}).",
                fields={"quantity": [f"Only {available} items are available."]},
            )
        StockReservation.objects.create(
            order_id=order_id,
            variant=variant,
            qty=item.qty,
            status=StockReservation.STATUS_ACTIVE,
            expires_at=expires_at,
        )
    return timedelta(minutes=ttl_minutes)


def commit_order_reservations(*, order_id, order_no: str, order_items=None) -> tuple[bool, str | None]:
    """Commit active stock holds, or safely re-claim stock if reservations expired before late payment."""
    reservations = list(
        StockReservation.objects.select_for_update().filter(order_id=order_id)
    )
    active = [r for r in reservations if r.status == StockReservation.STATUS_ACTIVE]

    if active:
        for res in active:
            variant = ProductVariant.objects.select_for_update().get(id=res.variant_id)
            variant.stock_on_hand = max(0, variant.stock_on_hand - res.qty)
            variant.save(update_fields=["stock_on_hand", "updated_at"])

            StockMovement.objects.create(
                variant=variant,
                delta=-res.qty,
                balance_after=variant.stock_on_hand,
                reason="sale",
                reference_type="order",
                reference_id=order_no,
                note=f"Committed sale for order {order_no}",
            )
            res.status = StockReservation.STATUS_COMMITTED
            res.save(update_fields=["status"])
        return True, None

    if not order_items:
        return True, None

    # Late payment after reservation expiry: verify live stock across all items before committing
    locked_variants: list[tuple[object, ProductVariant]] = []
    for oi in order_items:
        variant = ProductVariant.objects.select_for_update().get(id=oi.variant_id)
        available = get_available_qty(variant)
        if oi.qty > available:
            return (
                False,
                f"Insufficient stock for {oi.sku} after hold expiry (needed {oi.qty}, available {available}).",
            )
        locked_variants.append((oi, variant))

    res_by_variant = {r.variant_id: r for r in reservations}
    now = utc_now()
    for oi, variant in locked_variants:
        variant.stock_on_hand = max(0, variant.stock_on_hand - oi.qty)
        variant.save(update_fields=["stock_on_hand", "updated_at"])

        StockMovement.objects.create(
            variant=variant,
            delta=-oi.qty,
            balance_after=variant.stock_on_hand,
            reason="sale",
            reference_type="order",
            reference_id=order_no,
            note=f"Committed late-payment sale for order {order_no}",
        )
        existing_res = res_by_variant.get(variant.id)
        if existing_res:
            existing_res.status = StockReservation.STATUS_COMMITTED
            existing_res.save(update_fields=["status"])
        else:
            StockReservation.objects.create(
                order_id=order_id,
                variant=variant,
                qty=oi.qty,
                status=StockReservation.STATUS_COMMITTED,
                expires_at=now,
            )

    return True, None


def release_order_reservations(*, order_id) -> None:
    StockReservation.objects.filter(
        order_id=order_id, status=StockReservation.STATUS_ACTIVE
    ).update(status=StockReservation.STATUS_RELEASED)


def expire_stale_reservations() -> int:
    return StockReservation.objects.filter(
        status=StockReservation.STATUS_ACTIVE,
        expires_at__lte=utc_now(),
    ).update(status=StockReservation.STATUS_EXPIRED)
