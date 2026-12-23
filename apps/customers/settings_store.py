from django.conf import settings
from django.core.cache import cache
from django.db import transaction

from apps.authorization.services import record_audit
from apps.customers.models import StoreSetting

STORE_SETTINGS_CACHE_KEY = "store:settings:runtime:v1"


def _as_int(raw, default: int) -> int:
    try:
        return int(raw)
    except (TypeError, ValueError):
        return default


def get_runtime_store_config() -> dict:
    cached = cache.get(STORE_SETTINGS_CACHE_KEY)
    if isinstance(cached, dict):
        return cached

    rows = {row.key: row.value for row in StoreSetting.objects.all()}

    flat_fee = _as_int(
        (rows.get("shipping.flat_fee_paise") or {}).get("amount"),
        settings.SHIPPING_FLAT_FEE_PAISE,
    )
    free_over = _as_int(
        (rows.get("shipping.free_over_paise") or {}).get("amount"),
        settings.SHIPPING_FREE_OVER_PAISE,
    )
    low_threshold = _as_int(
        (rows.get("stock.low_threshold") or {}).get("qty"),
        10,
    )
    ttl_minutes = max(
        1,
        _as_int(
            (rows.get("stock.reservation_ttl_minutes") or {}).get("minutes"),
            settings.RESERVATION_TTL_MINUTES,
        ),
    )
    seller_state = str(
        (rows.get("seller.state_code") or {}).get("code") or settings.SELLER_STATE_CODE
    ).strip()
    seller_gstin = str(
        (rows.get("seller.gstin") or {}).get("gstin") or settings.SELLER_GSTIN
    ).strip()
    seller_fssai = str(
        (rows.get("seller.fssai") or {}).get("fssai") or settings.SELLER_FSSAI
    ).strip()

    config = {
        "shipping_flat_fee_paise": flat_fee,
        "shipping_free_over_paise": free_over,
        "stock_low_threshold": low_threshold,
        "reservation_ttl_minutes": ttl_minutes,
        "seller_state_code": seller_state,
        "seller_gstin": seller_gstin,
        "seller_fssai": seller_fssai,
    }
    cache.set(STORE_SETTINGS_CACHE_KEY, config, timeout=60)
    return config


@transaction.atomic
def update_runtime_store_config(*, data: dict, actor, ip: str | None = None) -> dict:
    before = get_runtime_store_config()
    updates = [
        ("shipping_flat_fee_paise", "shipping.flat_fee_paise", "amount", "Flat shipping fee under free threshold"),
        ("shipping_free_over_paise", "shipping.free_over_paise", "amount", "Free shipping order subtotal"),
        ("stock_low_threshold", "stock.low_threshold", "qty", "Default low stock indicator"),
        ("reservation_ttl_minutes", "stock.reservation_ttl_minutes", "minutes", "Checkout reservation TTL"),
        ("seller_state_code", "seller.state_code", "code", "Seller GST state code"),
        ("seller_gstin", "seller.gstin", "gstin", "Seller GSTIN"),
        ("seller_fssai", "seller.fssai", "fssai", "Seller FSSAI licence"),
    ]
    for field_name, setting_key, json_key, desc in updates:
        if field_name in data:
            StoreSetting.objects.update_or_create(
                key=setting_key,
                defaults={
                    "value": {json_key: data[field_name]},
                    "description": desc,
                },
            )

    cache.delete(STORE_SETTINGS_CACHE_KEY)
    after = get_runtime_store_config()
    record_audit(
        actor=actor,
        action="settings.update",
        entity_type="store_setting",
        entity_id="runtime",
        before=before,
        after=after,
        ip=ip,
    )
    return after
