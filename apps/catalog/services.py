from django.core.cache import cache
from django.db import transaction

from apps.authorization.services import record_audit
from apps.catalog.models import (
    ContactMessage,
    Media,
    Product,
    ProductVariant,
    TopicRoute,
)
from apps.catalog.selectors import (
    serialize_contact_message,
    serialize_product,
    serialize_variant,
)
from apps.cart.models import CartItem
from apps.inventory.models import StockMovement, StockReservation
from apps.notifications.services import queue_contact_emails
from apps.orders.models import OrderItem
from shared.exceptions import DomainError
from shared.storage import (
    delete_product_image_from_supabase,
    upload_product_image_to_supabase,
)

DEFAULT_TOPIC_ROUTES = {
    "general": "support@example.com",
    "order_support": "support@example.com",
    "partnerships": "partnerships@example.com",
    "press": "press@example.com",
    "careers": "careers@example.com",
}


def invalidate_catalog_cache() -> None:
    current = cache.get("catalog:ver", 1)
    cache.set("catalog:ver", int(current) + 1)


@transaction.atomic
def create_product(*, data: dict, actor, ip: str | None = None) -> dict:
    if Product.objects.filter(slug=data["slug"]).exists():
        raise DomainError(
            status_code=409,
            code="DUPLICATE_SLUG",
            message=f"A product with slug '{data['slug']}' already exists.",
            fields={"slug": ["Product slug already exists."]},
        )

    media_items = data.pop("media", [])
    product = Product.objects.create(**data)
    for idx, m in enumerate(media_items):
        Media.objects.create(
            product=product,
            kind=m.get("kind", "image"),
            url=m["url"],
            alt=m.get("alt"),
            sort_order=idx + 1,
        )

    record_audit(
        actor=actor,
        action="product.create",
        entity_type="product",
        entity_id=str(product.id),
        before=None,
        after={"slug": product.slug, "name": product.name, "status": product.status},
        ip=ip,
    )
    invalidate_catalog_cache()
    return serialize_product(product, include_inactive_variants=True, include_admin_stock=True)


@transaction.atomic
def update_product(*, product_id, data: dict, actor, ip: str | None = None) -> dict:
    product = Product.objects.filter(id=product_id).first()
    if not product:
        raise DomainError(status_code=404, code="NOT_FOUND", message="Product not found.")

    before = {"slug": product.slug, "name": product.name, "status": product.status}
    if "slug" in data and data["slug"] != product.slug:
        if Product.objects.filter(slug=data["slug"]).exclude(id=product.id).exists():
            raise DomainError(
                status_code=409,
                code="DUPLICATE_SLUG",
                message=f"A product with slug '{data['slug']}' already exists.",
                fields={"slug": ["Product slug already exists."]},
            )
    media_items = data.pop("media", [])
    for key, val in data.items():
        setattr(product, key, val)
    product.save()

    if media_items:
        product.media.all().delete()
        for idx, m in enumerate(media_items):
            Media.objects.create(
                product=product,
                kind=m.get("kind", "image"),
                url=m["url"],
                alt=m.get("alt"),
                sort_order=idx + 1,
            )

    record_audit(
        actor=actor,
        action="product.update",
        entity_type="product",
        entity_id=str(product.id),
        before=before,
        after={"slug": product.slug, "name": product.name, "status": product.status},
        ip=ip,
    )
    invalidate_catalog_cache()
    return serialize_product(product, include_inactive_variants=True, include_admin_stock=True)


@transaction.atomic
def archive_product(*, product_id, actor, ip: str | None = None) -> None:
    product = Product.objects.filter(id=product_id).first()
    if not product:
        raise DomainError(status_code=404, code="NOT_FOUND", message="Product not found.")
    before = {"status": product.status}
    product.status = Product.STATUS_ARCHIVED
    product.save(update_fields=["status", "updated_at"])
    record_audit(
        actor=actor,
        action="product.archive",
        entity_type="product",
        entity_id=str(product.id),
        before=before,
        after={"status": Product.STATUS_ARCHIVED},
        ip=ip,
    )
    invalidate_catalog_cache()


@transaction.atomic
def delete_product(*, product_id, actor, ip: str | None = None) -> None:
    product = Product.objects.prefetch_related("media", "variants").filter(id=product_id).first()
    if not product:
        raise DomainError(status_code=404, code="NOT_FOUND", message="Product not found.")

    if OrderItem.objects.filter(variant__product_id=product.id).exists():
        raise DomainError(
            status_code=409,
            code="PRODUCT_HAS_ORDERS",
            message="Products referenced in existing orders cannot be permanently deleted; archive instead.",
        )

    if StockReservation.objects.filter(
        variant__product_id=product.id,
        status__in=[StockReservation.STATUS_ACTIVE, StockReservation.STATUS_COMMITTED],
    ).exists():
        raise DomainError(
            status_code=409,
            code="PRODUCT_RESERVED",
            message="Products with active checkout stock reservations cannot be deleted right now.",
        )

    variant_ids = [v.id for v in product.variants.all()]
    media_urls = [m.url for m in product.media.all()]
    before = {"slug": product.slug, "name": product.name}
    entity_id = str(product.id)

    if variant_ids:
        CartItem.objects.filter(variant_id__in=variant_ids).delete()
        StockReservation.objects.filter(variant_id__in=variant_ids).delete()
        StockMovement.objects.filter(variant_id__in=variant_ids).delete()

    product.delete()
    for url in media_urls:
        delete_product_image_from_supabase(url=url)

    record_audit(
        actor=actor,
        action="product.delete",
        entity_type="product",
        entity_id=entity_id,
        before=before,
        after=None,
        ip=ip,
    )
    invalidate_catalog_cache()


@transaction.atomic
def attach_product_image(
    *,
    product_id,
    file_bytes: bytes,
    content_type: str,
    alt: str | None,
    replace_primary: bool,
    actor,
    ip: str | None = None,
) -> dict:
    product = Product.objects.prefetch_related("media", "variants").filter(id=product_id).first()
    if not product:
        raise DomainError(status_code=404, code="NOT_FOUND", message="Product not found.")

    ordered_media = list(product.media.all())
    gallery_index = 1 if (replace_primary or not ordered_media) else len(ordered_media) + 1

    object_name, public_url = upload_product_image_to_supabase(
        file_bytes=file_bytes,
        content_type=content_type,
        product_name=product.name,
        gallery_index=gallery_index,
    )

    resolved_alt = (alt or "").strip() or product.name
    if replace_primary and ordered_media:
        primary = ordered_media[0]
        if primary.url != public_url:
            delete_product_image_from_supabase(url=primary.url)
        primary.url = public_url
        primary.alt = resolved_alt
        primary.kind = Media.KIND_IMAGE
        primary.sort_order = 1
        primary.save()
    else:
        Media.objects.create(
            product=product,
            kind=Media.KIND_IMAGE,
            url=public_url,
            alt=resolved_alt,
            sort_order=gallery_index,
        )

    record_audit(
        actor=actor,
        action="product.media.upload",
        entity_type="product",
        entity_id=str(product.id),
        before=None,
        after={"object_name": object_name, "url": public_url, "replace_primary": replace_primary},
        ip=ip,
    )
    refreshed = Product.objects.prefetch_related("media", "variants").get(id=product.id)
    invalidate_catalog_cache()
    return serialize_product(refreshed, include_inactive_variants=True, include_admin_stock=True)


@transaction.atomic
def delete_product_media(*, product_id, media_id, actor, ip: str | None = None) -> dict:
    product = Product.objects.prefetch_related("media", "variants").filter(id=product_id).first()
    if not product:
        raise DomainError(status_code=404, code="NOT_FOUND", message="Product not found.")

    target = product.media.filter(id=media_id).first()
    if not target:
        raise DomainError(status_code=404, code="NOT_FOUND", message="Media item not found.")

    removed_url = target.url
    target.delete()

    for idx, item in enumerate(Media.objects.filter(product=product).order_by("sort_order", "created_at")):
        item.sort_order = idx + 1
        item.save(update_fields=["sort_order"])

    record_audit(
        actor=actor,
        action="product.media.delete",
        entity_type="product",
        entity_id=str(product.id),
        before={"media_id": str(media_id), "url": removed_url},
        after=None,
        ip=ip,
    )
    delete_product_image_from_supabase(url=removed_url)

    refreshed = Product.objects.prefetch_related("media", "variants").get(id=product.id)
    invalidate_catalog_cache()
    return serialize_product(refreshed, include_inactive_variants=True, include_admin_stock=True)


@transaction.atomic
def create_variant(*, product_id, data: dict, actor, ip: str | None = None) -> dict:
    product = Product.objects.filter(id=product_id).first()
    if not product:
        raise DomainError(status_code=404, code="NOT_FOUND", message="Product not found.")
    if ProductVariant.objects.filter(sku=data["sku"]).exists():
        raise DomainError(
            status_code=409,
            code="DUPLICATE_SKU",
            message=f"Variant with SKU '{data['sku']}' already exists.",
            fields={"sku": ["SKU already exists."]},
        )

    variant = ProductVariant.objects.create(product=product, **data)
    if variant.stock_on_hand > 0:
        StockMovement.objects.create(
            variant=variant,
            delta=variant.stock_on_hand,
            balance_after=variant.stock_on_hand,
            reason="initial",
            note="Initial variant stock",
            actor=actor,
        )

    record_audit(
        actor=actor,
        action="variant.create",
        entity_type="product_variant",
        entity_id=str(variant.id),
        before=None,
        after={"sku": variant.sku, "price_paise": variant.price_paise},
        ip=ip,
    )
    invalidate_catalog_cache()
    return serialize_variant(variant, include_admin_stock=True)


@transaction.atomic
def update_variant(*, variant_id, data: dict, actor, ip: str | None = None) -> dict:
    variant = ProductVariant.objects.filter(id=variant_id).first()
    if not variant:
        raise DomainError(status_code=404, code="NOT_FOUND", message="Variant not found.")

    before = {"sku": variant.sku, "price_paise": variant.price_paise, "is_active": variant.is_active}
    if "sku" in data and data["sku"] != variant.sku:
        if ProductVariant.objects.filter(sku=data["sku"]).exclude(id=variant.id).exists():
            raise DomainError(
                status_code=409,
                code="DUPLICATE_SKU",
                message=f"Variant with SKU '{data['sku']}' already exists.",
                fields={"sku": ["SKU already exists."]},
            )
    for key, val in data.items():
        if key != "stock_on_hand":
            setattr(variant, key, val)
    if variant.price_paise > variant.mrp_paise:
        raise DomainError(
            status_code=400,
            code="INVALID_PRICE",
            message="Selling price cannot exceed MRP.",
            fields={"price_paise": ["Selling price cannot exceed MRP."]},
        )
    variant.save()

    record_audit(
        actor=actor,
        action="variant.update",
        entity_type="product_variant",
        entity_id=str(variant.id),
        before=before,
        after={"sku": variant.sku, "price_paise": variant.price_paise, "is_active": variant.is_active},
        ip=ip,
    )
    invalidate_catalog_cache()
    return serialize_variant(variant, include_admin_stock=True)


@transaction.atomic
def delete_variant(*, variant_id, actor, ip: str | None = None) -> None:
    variant = ProductVariant.objects.filter(id=variant_id).first()
    if not variant:
        raise DomainError(status_code=404, code="NOT_FOUND", message="Variant not found.")

    if OrderItem.objects.filter(variant_id=variant.id).exists():
        raise DomainError(
            status_code=409,
            code="VARIANT_IN_ORDERS",
            message="This SKU appears in existing orders and cannot be deleted; mark it inactive instead.",
        )

    if StockReservation.objects.filter(
        variant_id=variant.id,
        status__in=[StockReservation.STATUS_ACTIVE, StockReservation.STATUS_COMMITTED],
    ).exists():
        raise DomainError(
            status_code=409,
            code="VARIANT_RESERVED",
            message="This SKU currently has active stock reservations; deactivate it instead.",
        )

    before = {"sku": variant.sku, "product_id": str(variant.product_id)}
    entity_id = str(variant.id)
    CartItem.objects.filter(variant_id=variant.id).delete()
    StockReservation.objects.filter(variant_id=variant.id).delete()
    StockMovement.objects.filter(variant_id=variant.id).delete()
    variant.delete()

    record_audit(
        actor=actor,
        action="variant.delete",
        entity_type="product_variant",
        entity_id=entity_id,
        before=before,
        after=None,
        ip=ip,
    )
    invalidate_catalog_cache()


@transaction.atomic
def create_contact_message(*, data: dict, source_ip: str | None) -> dict:
    message = ContactMessage.objects.create(
        name=data["name"].strip(),
        email=data["email"].strip().lower(),
        phone=(data.get("phone") or "").strip() or None,
        topic=data["topic"],
        message=data["message"].strip(),
        source_ip=source_ip,
    )
    route = TopicRoute.objects.filter(topic=message.topic, is_active=True).first()
    recipient_email = route.recipient_email if route else DEFAULT_TOPIC_ROUTES[message.topic]
    queue_contact_emails(
        recipient_email=recipient_email,
        sender_email=message.email,
        topic=message.topic,
    )
    return serialize_contact_message(message)


def update_contact_status(*, message_id, status: str) -> dict:
    message = ContactMessage.objects.filter(id=message_id).first()
    if not message:
        raise DomainError(status_code=404, code="NOT_FOUND", message="Contact message not found.")
    message.status = status
    message.save(update_fields=["status", "updated_at"])
    return serialize_contact_message(message)
