from uuid import UUID
from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.orm import Session
from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.core.dependencies import get_optional_user, verify_csrf
from app.models import User
from app.schemas.phase4 import CartAddItemRequest, CartOut, CartUpdateQtyRequest
from app.services import cart_service

router = APIRouter(prefix="/cart", tags=["Cart"])


def _set_cart_cookie(response: Response, *, raw_token: str | None, settings: Settings) -> None:
    if not raw_token:
        return
    response.set_cookie(
        key=settings.CART_COOKIE_NAME,
        value=raw_token,
        max_age=30 * 86400,
        httponly=True,
        secure=settings.COOKIE_SECURE,
        samesite=settings.COOKIE_SAMESITE,
        domain=settings.COOKIE_DOMAIN,
        path="/",
    )


@router.get("", response_model=CartOut)
def get_cart(
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    user: User | None = Depends(get_optional_user),
    settings: Settings = Depends(get_settings),
):
    raw_cart = request.cookies.get(settings.CART_COOKIE_NAME)
    cart, new_token = cart_service.resolve_cart(
        db, user=user, raw_cart_token=raw_cart, create_if_missing=False
    )
    _set_cart_cookie(response, raw_token=new_token, settings=settings)
    return cart_service.serialize_cart(db, cart=cart, settings=settings)


@router.post(
    "/items",
    response_model=CartOut,
    dependencies=[Depends(verify_csrf)],
)
def add_cart_item(
    payload: CartAddItemRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    user: User | None = Depends(get_optional_user),
    settings: Settings = Depends(get_settings),
):
    raw_cart = request.cookies.get(settings.CART_COOKIE_NAME)
    cart, new_token = cart_service.resolve_cart(
        db, user=user, raw_cart_token=raw_cart, create_if_missing=True
    )
    assert cart is not None
    _set_cart_cookie(response, raw_token=new_token, settings=settings)
    return cart_service.add_item(
        db,
        cart=cart,
        variant_id=payload.variant_id,
        sku=payload.sku,
        qty=payload.qty,
        settings=settings,
    )


@router.patch(
    "/items/{item_id}",
    response_model=CartOut,
    dependencies=[Depends(verify_csrf)],
)
def update_cart_item(
    item_id: UUID,
    payload: CartUpdateQtyRequest,
    request: Request,
    db: Session = Depends(get_db),
    user: User | None = Depends(get_optional_user),
    settings: Settings = Depends(get_settings),
):
    raw_cart = request.cookies.get(settings.CART_COOKIE_NAME)
    cart, _ = cart_service.resolve_cart(
        db, user=user, raw_cart_token=raw_cart, create_if_missing=True
    )
    assert cart is not None
    return cart_service.update_item_qty(
        db, cart=cart, item_id=item_id, qty=payload.qty, settings=settings
    )


@router.delete(
    "/items/{item_id}",
    response_model=CartOut,
    dependencies=[Depends(verify_csrf)],
)
def delete_cart_item(
    item_id: UUID,
    request: Request,
    db: Session = Depends(get_db),
    user: User | None = Depends(get_optional_user),
    settings: Settings = Depends(get_settings),
):
    raw_cart = request.cookies.get(settings.CART_COOKIE_NAME)
    cart, _ = cart_service.resolve_cart(
        db, user=user, raw_cart_token=raw_cart, create_if_missing=True
    )
    assert cart is not None
    return cart_service.remove_item(
        db, cart=cart, item_id=item_id, settings=settings
    )
