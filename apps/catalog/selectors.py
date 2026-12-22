from math import asin, cos, radians, sin, sqrt

from django.db.models import Q

from apps.catalog.models import ContactMessage, Pincode, Product, ProductVariant, Store
from apps.inventory.selectors import get_available_qty, get_reserved_qty_map
from shared.exceptions import DomainError


def serialize_variant(
    variant: ProductVariant,
    *,
    include_admin_stock: bool = False,
    reserved_qty: int | None = None,
) -> dict:
    available = get_available_qty(variant, reserved_qty=reserved_qty)
    if available <= 0:
        stock_state = "out_of_stock"
    elif available <= variant.low_stock_threshold:
        stock_state = "low_stock"
    else:
        stock_state = "in_stock"

    show_exact = include_admin_stock or stock_state == "low_stock"
    return {
        "id": str(variant.id),
        "sku": variant.sku,
        "label": variant.label,
        "size_ml": variant.size_ml,
        "pack_qty": variant.pack_qty,
        "mrp_paise": variant.mrp_paise,
        "price_paise": variant.price_paise,
        "price": {
            "amount": f"{variant.price_paise / 100:.2f}",
            "currency": "INR",
        },
        "available": available > 0,
        "stock_state": stock_state,
        "available_qty": available if show_exact else None,
        "stock_quantity": available if show_exact else None,
        "stock_on_hand": variant.stock_on_hand if include_admin_stock else None,
        "weight_g": variant.weight_g,
        "is_active": variant.is_active,
    }


def serialize_product(
    product: Product,
    *,
    include_inactive_variants: bool = False,
    include_admin_stock: bool = False,
    reserved_map: dict | None = None,
) -> dict:
    variant_objs = [
        v for v in product.variants.all() if include_inactive_variants or v.is_active
    ]
    res_map = (
        reserved_map
        if reserved_map is not None
        else get_reserved_qty_map([v.id for v in variant_objs])
    )
    variants = [
        serialize_variant(
            v,
            include_admin_stock=include_admin_stock,
            reserved_qty=res_map.get(v.id, 0),
        )
        for v in variant_objs
    ]
    media_items = list(product.media.all())
    return {
        "id": str(product.id),
        "slug": product.slug,
        "name": product.name,
        "tagline": product.tagline,
        "description": product.description,
        "ingredients": product.ingredients,
        "nutrition": product.nutrition,
        "hsn_code": product.hsn_code,
        "gst_rate_bps": product.gst_rate_bps,
        "status": product.status,
        "theme_color": product.theme_color,
        "media": [
            {
                "id": str(m.id),
                "kind": m.kind,
                "url": m.url,
                "alt": m.alt,
                "width": m.width,
                "height": m.height,
                "sort_order": m.sort_order,
            }
            for m in media_items
        ],
        "variants": variants,
        "seo": {
            "title": product.seo_title,
            "description": product.seo_description,
        },
    }


def list_products(
    *,
    page: int = 1,
    page_size: int = 20,
    q: str | None = None,
    active_only: bool = True,
    include_admin_stock: bool = False,
) -> tuple[list[dict], int]:
    qs = Product.objects.prefetch_related("variants", "media").all()
    if active_only:
        qs = qs.filter(status=Product.STATUS_ACTIVE)
    if q and q.strip():
        needle = q.strip()
        qs = qs.filter(
            Q(name__icontains=needle)
            | Q(tagline__icontains=needle)
            | Q(description__icontains=needle)
        )

    total = qs.count()
    offset = (page - 1) * page_size
    rows = list(qs[offset : offset + page_size])
    all_variant_ids = [v.id for p in rows for v in p.variants.all()]
    reserved_map = get_reserved_qty_map(all_variant_ids)
    items = [
        serialize_product(
            p,
            include_inactive_variants=not active_only,
            include_admin_stock=include_admin_stock,
            reserved_map=reserved_map,
        )
        for p in rows
    ]
    return items, total


def get_product_by_slug(*, slug: str, include_inactive: bool = False) -> dict:
    qs = Product.objects.prefetch_related("variants", "media").filter(slug=slug)
    if not include_inactive:
        qs = qs.filter(status=Product.STATUS_ACTIVE)
    product = qs.first()
    if not product:
        raise DomainError(status_code=404, code="NOT_FOUND", message="Product not found.")
    return serialize_product(
        product,
        include_inactive_variants=include_inactive,
        include_admin_stock=include_inactive,
    )


def check_pincode(*, pincode: str) -> dict:
    row = Pincode.objects.filter(pincode=pincode).first()
    if not row:
        raise DomainError(
            status_code=404,
            code="PINCODE_NOT_FOUND",
            message=f"PIN code {pincode} was not found in our launch directory.",
        )
    return {
        "pincode": row.pincode,
        "city": row.city,
        "state": row.state,
        "state_code": row.state_code,
        "serviceable": row.is_serviceable,
        "delivery_days_min": row.delivery_days_min,
        "delivery_days_max": row.delivery_days_max,
    }


def _distance_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    radius_km = 6371.0088
    d_lat = radians(lat2 - lat1)
    d_lng = radians(lng2 - lng1)
    a = sin(d_lat / 2) ** 2 + cos(radians(lat1)) * cos(radians(lat2)) * sin(d_lng / 2) ** 2
    return 2 * radius_km * asin(sqrt(a))


def serialize_store(store: Store, distance_km: float | None = None) -> dict:
    return {
        "id": str(store.id),
        "name": store.name,
        "store_type": store.store_type,
        "address": store.address,
        "city": store.city,
        "state": store.state,
        "pincode": store.pincode,
        "latitude": float(store.latitude),
        "longitude": float(store.longitude),
        "phone": store.phone,
        "hours": store.hours,
        "directions_url": store.directions_url,
        "is_active": store.is_active,
        "distance_km": round(distance_km, 2) if distance_km is not None else None,
    }


def list_stores(
    *,
    city: str | None = None,
    pincode: str | None = None,
    store_type: str | None = None,
    latitude: float | None = None,
    longitude: float | None = None,
    limit: int = 50,
    active_only: bool = True,
) -> list[dict]:
    qs = Store.objects.all()
    if active_only:
        qs = qs.filter(is_active=True)
    if city:
        qs = qs.filter(city__icontains=city.strip())
    if pincode:
        qs = qs.filter(pincode=pincode.strip())
    if store_type:
        qs = qs.filter(store_type=store_type)

    stores = list(qs[:limit])
    if latitude is not None and longitude is not None:
        stores.sort(
            key=lambda s: _distance_km(latitude, longitude, float(s.latitude), float(s.longitude))
        )
        return [
            serialize_store(
                s,
                _distance_km(latitude, longitude, float(s.latitude), float(s.longitude)),
            )
            for s in stores
        ]
    return [serialize_store(s) for s in stores]


def serialize_contact_message(msg: ContactMessage) -> dict:
    return {
        "id": str(msg.id),
        "name": msg.name,
        "email": msg.email,
        "phone": msg.phone,
        "topic": msg.topic,
        "message": msg.message,
        "status": msg.status,
        "created_at": msg.created_at.isoformat(),
        "updated_at": msg.updated_at.isoformat(),
    }


def list_contact_messages(*, status: str | None = None, limit: int = 100) -> list[dict]:
    qs = ContactMessage.objects.all()
    if status:
        qs = qs.filter(status=status)
    return [serialize_contact_message(m) for m in qs[:limit]]
