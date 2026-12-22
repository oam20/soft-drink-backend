from django.db.models import Sum

from apps.catalog.models import ProductVariant
from apps.inventory.models import StockReservation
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
