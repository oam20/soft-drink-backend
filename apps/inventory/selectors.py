from django.db.models import Sum

from apps.catalog.models import ProductVariant
from apps.inventory.models import StockReservation
from shared.security import utc_now


def get_active_reserved_qty(variant_id) -> int:
    total = (
        StockReservation.objects.filter(
            variant_id=variant_id,
            status=StockReservation.STATUS_ACTIVE,
            expires_at__gt=utc_now(),
        ).aggregate(total=Sum("qty"))["total"]
        or 0
    )
    return int(total)


def get_available_qty(variant: ProductVariant) -> int:
    return max(0, variant.stock_on_hand - get_active_reserved_qty(variant.id))
