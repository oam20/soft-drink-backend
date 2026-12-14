from uuid import UUID
from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.orm import Session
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
from app.services import catalog_service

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
