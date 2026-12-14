from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.orm import Session
from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.core.dependencies import get_current_user, verify_csrf
from app.core.security import rate_limiter
from app.models import User
from app.schemas.phase3 import PageMeta
from app.schemas.phase4 import (
    GuestOrderTrackRequest,
    InvoiceDataOut,
    OrderListOut,
    OrderOut,
)
from app.services import order_service

router = APIRouter(prefix="/orders", tags=["Orders"])


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


@router.get("", response_model=OrderListOut)
def list_my_orders(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    items, total = order_service.list_user_orders(
        db, user=user, page=page, page_size=page_size
    )
    return {"data": items, "meta": PageMeta(page=page, page_size=page_size, total=total)}


@router.post(
    "/track",
    response_model=OrderOut,
    dependencies=[Depends(verify_csrf)],
)
def guest_track_order(
    payload: GuestOrderTrackRequest,
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    ip = _client_ip(request)
    rate_limiter.check(f"track:{ip}", limit=20, window_seconds=300)
    return order_service.track_guest_order(
        db, order_no=payload.order_no, contact=payload.contact, settings=settings
    )


@router.get("/{order_no}", response_model=OrderOut)
def get_my_order(
    order_no: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    settings: Settings = Depends(get_settings),
):
    return order_service.get_user_order(
        db, user=user, order_no=order_no, settings=settings
    )


@router.post(
    "/{order_no}/cancel",
    response_model=OrderOut,
    dependencies=[Depends(verify_csrf)],
)
def cancel_my_order(
    order_no: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    settings: Settings = Depends(get_settings),
):
    return order_service.cancel_user_order(
        db, user=user, order_no=order_no, settings=settings
    )


@router.get("/{order_no}/invoice", response_model=InvoiceDataOut)
def get_my_order_invoice(
    order_no: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    settings: Settings = Depends(get_settings),
):
    return order_service.build_invoice_data(
        db, user=user, order_no=order_no, settings=settings
    )
