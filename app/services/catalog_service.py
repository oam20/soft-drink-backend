from uuid import UUID
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload
from app.core.config import Settings
from app.core.problems import ProblemException
from app.core.security import utc_now
from app.models import (
    AuditLog,
    Media,
    Pincode,
    Product,
    ProductVariant,
    StockMovement,
    StockReservation,
    User,
)
from app.schemas.phase3 import ProductInput, StockAdjustmentInput, VariantInput
from app.services.storage_service import (
    delete_product_image_from_supabase,
    upload_product_image_to_supabase,
)


def _active_reserved_qty(db: Session, variant_id: UUID) -> int:
    now = utc_now()
    reserved = db.scalar(
        select(func.coalesce(func.sum(StockReservation.qty), 0)).where(
            StockReservation.variant_id == variant_id,
            StockReservation.status == "active",
            StockReservation.expires_at > now,
        )
    )
    return int(reserved or 0)


def serialize_variant(
    db: Session,
    variant: ProductVariant,
    *,
    include_admin_stock: bool = False,
) -> dict:
    reserved = _active_reserved_qty(db, variant.id)
    available = max(0, variant.stock_on_hand - reserved)

    if available == 0:
        stock_state = "out_of_stock"
    elif available <= variant.low_stock_threshold:
        stock_state = "low_stock"
    else:
        stock_state = "in_stock"

    return {
        "id": variant.id,
        "sku": variant.sku,
        "label": variant.label,
        "size_ml": variant.size_ml,
        "pack_qty": variant.pack_qty,
        "mrp_paise": variant.mrp_paise,
        "price_paise": variant.price_paise,
        "stock_state": stock_state,
        "available_qty": available if (stock_state == "low_stock" or include_admin_stock) else None,
        "stock_on_hand": variant.stock_on_hand if include_admin_stock else None,
        "weight_g": variant.weight_g,
        "is_active": variant.is_active,
    }


def serialize_product(
    db: Session,
    product: Product,
    *,
    include_inactive_variants: bool = False,
    include_admin_stock: bool = False,
) -> dict:
    variants = [
        serialize_variant(
            db, v, include_admin_stock=include_admin_stock
        )
        for v in product.variants
        if include_inactive_variants or v.is_active
    ]
    ordered_media = sorted(product.media, key=lambda m: (m.sort_order, m.created_at))
    return {
        "id": product.id,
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
                "id": m.id,
                "kind": m.kind,
                "url": m.url,
                "alt": m.alt,
                "width": m.width,
                "height": m.height,
                "sort_order": m.sort_order,
            }
            for m in ordered_media
        ],
        "variants": variants,
        "seo": {
            "title": product.seo_title,
            "description": product.seo_description,
        },
    }


def list_products(
    db: Session,
    *,
    page: int,
    page_size: int,
    q: str | None = None,
    active_only: bool = True,
    caller: User | None = None,
    include_admin_stock: bool = False,
) -> tuple[list[dict], int]:
    stmt = (
        select(Product)
        .options(
            selectinload(Product.variants),
            selectinload(Product.media),
        )
        .order_by(Product.sort_order.asc(), Product.created_at.desc())
    )
    count_stmt = select(func.count(Product.id))

    if active_only:
        stmt = stmt.where(Product.status == "active")
        count_stmt = count_stmt.where(Product.status == "active")
    if q and q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.where(Product.name.ilike(like))
        count_stmt = count_stmt.where(Product.name.ilike(like))

    total = int(db.scalar(count_stmt) or 0)
    rows = list(
        db.scalars(stmt.offset((page - 1) * page_size).limit(page_size)).unique()
    )
    serialized = [
        serialize_product(
            db,
            p,
            include_inactive_variants=not active_only,
            include_admin_stock=include_admin_stock,
        )
        for p in rows
    ]
    return serialized, total


def get_product_by_slug(
    db: Session, *, slug: str, caller: User | None = None
) -> dict:
    product = db.scalar(
        select(Product)
        .options(
            selectinload(Product.variants),
            selectinload(Product.media),
        )
        .where(Product.slug == slug, Product.status == "active")
    )
    if not product:
        raise ProblemException(
            status_code=404,
            code="not_found",
            title="Product not found",
            detail=f"No active product found with slug '{slug}'.",
        )
    return serialize_product(db, product)


def check_pincode(db: Session, *, pincode: str) -> dict:
    row = db.get(Pincode, pincode)
    if not row:
        raise ProblemException(
            status_code=404,
            code="not_found",
            title="Pincode not found",
            detail=f"PIN {pincode} is not currently in our serviceable metro database.",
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


def _record_audit(
    db: Session,
    *,
    actor_id: UUID,
    action: str,
    entity_type: str,
    entity_id: str,
    before: dict | None,
    after: dict | None,
    ip: str | None,
) -> None:
    db.add(
        AuditLog(
            actor_id=actor_id,
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            before=before,
            after=after,
            ip=ip,
        )
    )


def create_product(
    db: Session, payload: ProductInput, *, actor: User, ip: str | None
) -> dict:
    existing = db.scalar(select(Product).where(Product.slug == payload.slug))
    if existing:
        raise ProblemException(
            status_code=409,
            code="duplicate",
            title="Duplicate product slug",
            detail=f"A product with slug '{payload.slug}' already exists.",
        )

    data = payload.model_dump(exclude={"media"})
    product = Product(**data)
    db.add(product)
    db.flush()

    for idx, m in enumerate(payload.media):
        db.add(
            Media(
                product_id=product.id,
                kind=m.kind,
                url=m.url,
                alt=m.alt,
                sort_order=idx + 1,
            )
        )

    _record_audit(
        db,
        actor_id=actor.id,
        action="product.create",
        entity_type="product",
        entity_id=str(product.id),
        before=None,
        after={"slug": product.slug, "name": product.name, "status": product.status},
        ip=ip,
    )
    db.commit()
    return serialize_product(
        db,
        db.scalar(
            select(Product)
            .options(
                selectinload(Product.variants),
                selectinload(Product.media),
            )
            .where(Product.id == product.id)
        ),
        include_inactive_variants=True,
        include_admin_stock=True,
    )


def update_product(
    db: Session, product_id: UUID, payload: ProductInput, *, actor: User, ip: str | None
) -> dict:
    product = db.scalar(
        select(Product)
        .options(
            selectinload(Product.variants),
            selectinload(Product.media),
        )
        .where(Product.id == product_id)
    )
    if not product:
        raise ProblemException(
            status_code=404,
            code="not_found",
            title="Product not found",
        )

    before = {"slug": product.slug, "name": product.name, "status": product.status}
    for k, v in payload.model_dump(exclude={"media"}).items():
        setattr(product, k, v)

    if payload.media:
        product.media.clear()
        db.flush()
        for idx, m in enumerate(payload.media):
            db.add(
                Media(
                    product_id=product.id,
                    kind=m.kind,
                    url=m.url,
                    alt=m.alt,
                    sort_order=idx + 1,
                )
            )

    _record_audit(
        db,
        actor_id=actor.id,
        action="product.update",
        entity_type="product",
        entity_id=str(product.id),
        before=before,
        after={"slug": product.slug, "name": product.name, "status": product.status},
        ip=ip,
    )
    db.commit()
    db.refresh(product)
    return serialize_product(
        db,
        product,
        include_inactive_variants=True,
        include_admin_stock=True,
    )


def attach_product_image(
    db: Session,
    product_id: UUID,
    *,
    file_bytes: bytes,
    content_type: str,
    alt: str | None,
    replace_primary: bool,
    actor: User,
    ip: str | None,
    settings: Settings,
) -> dict:
    product = db.scalar(
        select(Product)
        .options(
            selectinload(Product.variants),
            selectinload(Product.media),
        )
        .where(Product.id == product_id)
    )
    if not product:
        raise ProblemException(
            status_code=404,
            code="not_found",
            title="Product not found",
        )

    ordered_media = sorted(product.media, key=lambda m: (m.sort_order, m.created_at))
    gallery_index = 1 if (replace_primary or not ordered_media) else len(ordered_media) + 1

    object_name, public_url = upload_product_image_to_supabase(
        file_bytes=file_bytes,
        content_type=content_type,
        product_name=product.name,
        gallery_index=gallery_index,
        settings=settings,
    )

    resolved_alt = (alt or "").strip() or product.name
    if replace_primary and ordered_media:
        primary = ordered_media[0]
        if primary.url != public_url:
            delete_product_image_from_supabase(url=primary.url, settings=settings)
        primary.url = public_url
        primary.alt = resolved_alt
        primary.kind = "image"
        primary.sort_order = 1
    else:
        db.add(
            Media(
                product_id=product.id,
                kind="image",
                url=public_url,
                alt=resolved_alt,
                sort_order=gallery_index,
            )
        )

    _record_audit(
        db,
        actor_id=actor.id,
        action="product.media.upload",
        entity_type="product",
        entity_id=str(product.id),
        before=None,
        after={
            "object_name": object_name,
            "url": public_url,
            "replace_primary": replace_primary,
        },
        ip=ip,
    )
    db.commit()
    db.expire_all()
    refreshed = db.scalar(
        select(Product)
        .options(
            selectinload(Product.variants),
            selectinload(Product.media),
        )
        .where(Product.id == product.id)
    )
    return serialize_product(
        db,
        refreshed,
        include_inactive_variants=True,
        include_admin_stock=True,
    )


def delete_product_media(
    db: Session,
    product_id: UUID,
    media_id: UUID,
    *,
    actor: User,
    ip: str | None,
    settings: Settings,
) -> dict:
    product = db.scalar(
        select(Product)
        .options(
            selectinload(Product.variants),
            selectinload(Product.media),
        )
        .where(Product.id == product_id)
    )
    if not product:
        raise ProblemException(
            status_code=404,
            code="not_found",
            title="Product not found",
        )

    target = next((m for m in product.media if m.id == media_id), None)
    if not target:
        raise ProblemException(
            status_code=404,
            code="not_found",
            title="Media item not found",
        )

    removed_url = target.url
    db.delete(target)
    db.flush()

    remaining = sorted(
        [m for m in product.media if m.id != media_id],
        key=lambda m: (m.sort_order, m.created_at),
    )
    for idx, item in enumerate(remaining):
        item.sort_order = idx + 1

    _record_audit(
        db,
        actor_id=actor.id,
        action="product.media.delete",
        entity_type="product",
        entity_id=str(product.id),
        before={"media_id": str(media_id), "url": removed_url},
        after=None,
        ip=ip,
    )
    db.commit()
    delete_product_image_from_supabase(url=removed_url, settings=settings)

    refreshed = db.scalar(
        select(Product)
        .options(
            selectinload(Product.variants),
            selectinload(Product.media),
        )
        .where(Product.id == product.id)
    )
    return serialize_product(
        db,
        refreshed,
        include_inactive_variants=True,
        include_admin_stock=True,
    )


def archive_product(
    db: Session, product_id: UUID, *, actor: User, ip: str | None
) -> None:
    product = db.get(Product, product_id)
    if not product:
        raise ProblemException(status_code=404, code="not_found", title="Product not found")
    before = {"status": product.status}
    product.status = "archived"
    _record_audit(
        db,
        actor_id=actor.id,
        action="product.archive",
        entity_type="product",
        entity_id=str(product.id),
        before=before,
        after={"status": "archived"},
        ip=ip,
    )
    db.commit()


def create_variant(
    db: Session, product_id: UUID, payload: VariantInput, *, actor: User, ip: str | None
) -> dict:
    product = db.get(Product, product_id)
    if not product:
        raise ProblemException(status_code=404, code="not_found", title="Product not found")

    if db.scalar(select(ProductVariant).where(ProductVariant.sku == payload.sku)):
        raise ProblemException(
            status_code=409,
            code="duplicate",
            title="Duplicate SKU",
            detail=f"SKU '{payload.sku}' already exists.",
        )

    variant = ProductVariant(
        product_id=product.id,
        **payload.model_dump(),
    )
    db.add(variant)
    db.flush()

    if variant.stock_on_hand > 0:
        db.add(
            StockMovement(
                variant_id=variant.id,
                delta=variant.stock_on_hand,
                balance_after=variant.stock_on_hand,
                reason="initial",
                note="Created via admin API",
                actor_id=actor.id,
            )
        )

    _record_audit(
        db,
        actor_id=actor.id,
        action="variant.create",
        entity_type="variant",
        entity_id=str(variant.id),
        before=None,
        after={"sku": variant.sku, "price_paise": variant.price_paise},
        ip=ip,
    )
    db.commit()
    db.refresh(variant)
    return serialize_variant(db, variant, include_admin_stock=True)


def update_variant(
    db: Session, variant_id: UUID, payload: VariantInput, *, actor: User, ip: str | None
) -> dict:
    variant = db.scalar(
        select(ProductVariant).where(ProductVariant.id == variant_id)
    )
    if not variant:
        raise ProblemException(status_code=404, code="not_found", title="Variant not found")

    before = {
        "sku": variant.sku,
        "mrp_paise": variant.mrp_paise,
        "price_paise": variant.price_paise,
        "is_active": variant.is_active,
    }
    for k, v in payload.model_dump(exclude={"stock_on_hand"}).items():
        setattr(variant, k, v)

    _record_audit(
        db,
        actor_id=actor.id,
        action="variant.update",
        entity_type="variant",
        entity_id=str(variant.id),
        before=before,
        after={
            "sku": variant.sku,
            "mrp_paise": variant.mrp_paise,
            "price_paise": variant.price_paise,
            "is_active": variant.is_active,
        },
        ip=ip,
    )
    db.commit()
    db.refresh(variant)
    return serialize_variant(db, variant, include_admin_stock=True)


def adjust_stock(
    db: Session,
    variant_id: UUID,
    payload: StockAdjustmentInput,
    *,
    actor: User,
    ip: str | None,
) -> dict:
    stmt = select(ProductVariant).where(ProductVariant.id == variant_id)
    if db.bind and db.bind.dialect.name == "postgresql":
        stmt = stmt.with_for_update()

    variant = db.scalar(stmt)
    if not variant:
        raise ProblemException(status_code=404, code="not_found", title="Variant not found")

    new_balance = variant.stock_on_hand + payload.delta
    if new_balance < 0:
        raise ProblemException(
            status_code=409,
            code="insufficient_stock",
            title="Stock cannot go negative",
            detail=f"Current stock is {variant.stock_on_hand}; delta {payload.delta} would result in {new_balance}.",
        )

    before_qty = variant.stock_on_hand
    variant.stock_on_hand = new_balance
    db.add(
        StockMovement(
            variant_id=variant.id,
            delta=payload.delta,
            balance_after=new_balance,
            reason=payload.reason,
            note=payload.note,
            actor_id=actor.id,
        )
    )
    _record_audit(
        db,
        actor_id=actor.id,
        action="stock.adjust",
        entity_type="variant",
        entity_id=str(variant.id),
        before={"stock_on_hand": before_qty},
        after={
            "stock_on_hand": new_balance,
            "delta": payload.delta,
            "reason": payload.reason,
        },
        ip=ip,
    )
    db.commit()
    return {"variant_id": variant.id, "sku": variant.sku, "stock_on_hand": new_balance}


def dashboard_summary(db: Session) -> dict:
    active_products = int(
        db.scalar(select(func.count(Product.id)).where(Product.status == "active")) or 0
    )
    variants = list(db.scalars(select(ProductVariant)))
    total_variants = len(variants)
    out_of_stock_variants = sum(1 for v in variants if v.stock_on_hand == 0)
    low_stock_variants = sum(
        1 for v in variants if 0 < v.stock_on_hand <= v.low_stock_threshold
    )
    registered_users = int(
        db.scalar(select(func.count(User.id)).where(User.deleted_at.is_(None))) or 0
    )
    serviceable_pincodes = int(
        db.scalar(select(func.count(Pincode.pincode)).where(Pincode.is_serviceable.is_(True)))
        or 0
    )
    return {
        "active_products": active_products,
        "total_variants": total_variants,
        "low_stock_variants": low_stock_variants,
        "out_of_stock_variants": out_of_stock_variants,
        "registered_users": registered_users,
        "serviceable_pincodes": serviceable_pincodes,
    }


def list_audit_logs(db: Session, *, limit: int = 30) -> list[AuditLog]:
    return list(
        db.scalars(select(AuditLog).order_by(AuditLog.created_at.desc()).limit(limit))
    )
