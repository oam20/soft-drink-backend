from uuid import UUID
from fastapi import APIRouter, Depends, File, Form, Query, Request, UploadFile, status
from sqlalchemy.orm import Session
from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.core.dependencies import require_admin, verify_csrf
from app.models import User
from app.schemas.phase3 import (
    AuditLogOut,
    DashboardSummaryOut,
    PageMeta,
    ProductInput,
    ProductListOut,
    ProductOut,
    StockAdjustmentInput,
    StockAdjustmentOut,
    VariantInput,
    VariantOut,
)
from app.schemas.phase4 import (
    AdminOrderStatusUpdate,
    AdminRefundRequest,
    OrderListOut,
    OrderOut,
    RefundOut,
    ShipmentInput,
    ShipmentOut,
)
from app.services import catalog_service, order_service

router = APIRouter(prefix="/admin", tags=["Admin"])


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


@router.get("/dashboard/summary", response_model=DashboardSummaryOut)
def get_summary(
    db: Session = Depends(get_db),
    _admin: User = Depends(require_admin),
):
    return catalog_service.dashboard_summary(db)


@router.get("/products", response_model=ProductListOut)
def admin_list_products(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    items, total = catalog_service.list_products(
        db,
        page=page,
        page_size=page_size,
        active_only=False,
        caller=admin,
        include_admin_stock=True,
    )
    return {"data": items, "meta": PageMeta(page=page, page_size=page_size, total=total)}


@router.post(
    "/products",
    status_code=status.HTTP_201_CREATED,
    response_model=ProductOut,
    dependencies=[Depends(verify_csrf)],
)
def admin_create_product(
    payload: ProductInput,
    request: Request,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    return catalog_service.create_product(
        db, payload, actor=admin, ip=_client_ip(request)
    )


@router.put(
    "/products/{product_id}",
    response_model=ProductOut,
    dependencies=[Depends(verify_csrf)],
)
def admin_update_product(
    product_id: UUID,
    payload: ProductInput,
    request: Request,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    return catalog_service.update_product(
        db, product_id, payload, actor=admin, ip=_client_ip(request)
    )


@router.delete(
    "/products/{product_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(verify_csrf)],
)
def admin_archive_product(
    product_id: UUID,
    request: Request,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
) -> None:
    catalog_service.archive_product(
        db, product_id, actor=admin, ip=_client_ip(request)
    )


@router.post(
    "/products/{product_id}/media/upload",
    status_code=status.HTTP_201_CREATED,
    response_model=ProductOut,
    dependencies=[Depends(verify_csrf)],
)
async def admin_upload_product_image(
    product_id: UUID,
    request: Request,
    file: UploadFile = File(...),
    alt: str | None = Form(default=None),
    replace_primary: bool = Form(default=True),
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
    settings: Settings = Depends(get_settings),
):
    file_bytes = await file.read()
    content_type = file.content_type or "application/octet-stream"
    return catalog_service.attach_product_image(
        db,
        product_id,
        file_bytes=file_bytes,
        content_type=content_type,
        alt=alt,
        replace_primary=replace_primary,
        actor=admin,
        ip=_client_ip(request),
        settings=settings,
    )


@router.delete(
    "/products/{product_id}/media/{media_id}",
    response_model=ProductOut,
    dependencies=[Depends(verify_csrf)],
)
def admin_delete_product_media(
    product_id: UUID,
    media_id: UUID,
    request: Request,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
    settings: Settings = Depends(get_settings),
):
    return catalog_service.delete_product_media(
        db,
        product_id,
        media_id,
        actor=admin,
        ip=_client_ip(request),
        settings=settings,
    )


@router.post(
    "/products/{product_id}/variants",
    status_code=status.HTTP_201_CREATED,
    response_model=VariantOut,
    dependencies=[Depends(verify_csrf)],
)
def admin_create_variant(
    product_id: UUID,
    payload: VariantInput,
    request: Request,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    return catalog_service.create_variant(
        db, product_id, payload, actor=admin, ip=_client_ip(request)
    )


@router.put(
    "/variants/{variant_id}",
    response_model=VariantOut,
    dependencies=[Depends(verify_csrf)],
)
def admin_update_variant(
    variant_id: UUID,
    payload: VariantInput,
    request: Request,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    return catalog_service.update_variant(
        db, variant_id, payload, actor=admin, ip=_client_ip(request)
    )


@router.post(
    "/variants/{variant_id}/stock",
    response_model=StockAdjustmentOut,
    dependencies=[Depends(verify_csrf)],
)
def admin_adjust_stock(
    variant_id: UUID,
    payload: StockAdjustmentInput,
    request: Request,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    return catalog_service.adjust_stock(
        db, variant_id, payload, actor=admin, ip=_client_ip(request)
    )


@router.get("/audit", response_model=list[AuditLogOut])
def admin_audit_log(
    limit: int = Query(default=30, ge=1, le=100),
    db: Session = Depends(get_db),
    _admin: User = Depends(require_admin),
):
    return catalog_service.list_audit_logs(db, limit=limit)


@router.get("/orders", response_model=OrderListOut)
def admin_list_orders(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    status_filter: str | None = Query(default=None, alias="status"),
    q: str | None = Query(default=None),
    db: Session = Depends(get_db),
    _admin: User = Depends(require_admin),
):
    items, total = order_service.admin_list_orders(
        db, page=page, page_size=page_size, status=status_filter, q=q
    )
    return {"data": items, "meta": PageMeta(page=page, page_size=page_size, total=total)}


@router.get("/orders/{order_no}", response_model=OrderOut)
def admin_get_order(
    order_no: str,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
    settings: Settings = Depends(get_settings),
):
    return order_service.get_user_order(
        db, user=admin, order_no=order_no, settings=settings
    )


@router.post(
    "/orders/{order_no}/status",
    response_model=OrderOut,
    dependencies=[Depends(verify_csrf)],
)
def admin_update_order_status(
    order_no: str,
    payload: AdminOrderStatusUpdate,
    request: Request,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
    settings: Settings = Depends(get_settings),
):
    return order_service.admin_transition_status(
        db,
        order_no=order_no,
        payload=payload,
        admin=admin,
        ip=_client_ip(request),
        settings=settings,
    )


@router.post(
    "/orders/{order_no}/shipments",
    status_code=status.HTTP_201_CREATED,
    response_model=ShipmentOut,
    dependencies=[Depends(verify_csrf)],
)
def admin_add_shipment(
    order_no: str,
    payload: ShipmentInput,
    request: Request,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    return order_service.admin_create_shipment(
        db, order_no=order_no, payload=payload, admin=admin, ip=_client_ip(request)
    )


@router.post(
    "/orders/{order_no}/refund",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=RefundOut,
    dependencies=[Depends(verify_csrf)],
)
def admin_issue_refund(
    order_no: str,
    payload: AdminRefundRequest,
    request: Request,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    return order_service.admin_issue_refund(
        db, order_no=order_no, payload=payload, admin=admin, ip=_client_ip(request)
    )
