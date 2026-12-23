from django.db.models import Q, Sum

from apps.catalog.models import ProductVariant
from apps.inventory.models import StockMovement, StockReservation
from shared.security import utc_now


def get_reserved_qty_map(variant_ids: list) -> dict:
    """Batch active reservation lookup across multiple variants in one query."""
    if not variant_ids:
        return {}
    rows = (
        StockReservation.objects.filter(
            variant_id__in=variant_ids,
            status=StockReservation.STATUS_ACTIVE,
            expires_at__gt=utc_now(),
        )
        .values("variant_id")
        .annotate(total=Sum("qty"))
    )
    return {row["variant_id"]: int(row["total"] or 0) for row in rows}


def get_active_reserved_qty(variant_id) -> int:
    return get_reserved_qty_map([variant_id]).get(variant_id, 0)


def get_available_qty(variant: ProductVariant, *, reserved_qty: int | None = None) -> int:
    reserved = reserved_qty if reserved_qty is not None else get_active_reserved_qty(variant.id)
    return max(0, variant.stock_on_hand - reserved)


def list_stock_movements(*, q: str | None = None, limit: int = 50) -> list[dict]:
    qs = StockMovement.objects.select_related("variant__product", "actor").all()
    if q and q.strip():
        needle = q.strip()
        qs = qs.filter(
            Q(variant__sku__icontains=needle)
            | Q(variant__product__name__icontains=needle)
            | Q(note__icontains=needle)
        )
    return [
        {
            "id": m.id,
            "variant_id": str(m.variant_id),
            "sku": m.variant.sku,
            "product_name": m.variant.product.name,
            "variant_label": m.variant.label,
            "delta": m.delta,
            "balance_after": m.balance_after,
            "reason": m.reason,
            "note": m.note,
            "actor_email": m.actor.email if m.actor else None,
            "created_at": m.created_at.isoformat(),
        }
        for m in qs[:limit]
    ]


def list_active_reservations(*, limit: int = 50) -> list[dict]:
    rows = (
        StockReservation.objects.select_related("variant__product")
        .filter(status=StockReservation.STATUS_ACTIVE, expires_at__gt=utc_now())
        .order_by("expires_at")[:limit]
    )
    return [
        {
            "id": str(r.id),
            "order_id": str(r.order_id),
            "variant_id": str(r.variant_id),
            "sku": r.variant.sku,
            "product_name": r.variant.product.name,
            "qty": r.qty,
            "expires_at": r.expires_at.isoformat(),
        }
        for r in rows
    ]
