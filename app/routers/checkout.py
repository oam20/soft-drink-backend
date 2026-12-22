from fastapi import APIRouter, Depends, Header, Request, status
from sqlalchemy.orm import Session
from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.core.dependencies import get_optional_user, verify_csrf
from app.core.security import rate_limiter
from app.models import User
from app.schemas.phase4 import (
    CheckoutRequest,
    CheckoutQuoteResponse,
    CheckoutResponse,
    OrderOut,
    PaymentVerifyRequest,
    PaymentVerifyResponse,
    TestPaymentSimulateRequest,
)
from app.services import cart_service, order_service

router = APIRouter(tags=["Checkout & Payments"])


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


@router.post(
    "/checkout",
    status_code=status.HTTP_201_CREATED,
    response_model=CheckoutResponse,
    dependencies=[Depends(verify_csrf)],
)
def start_checkout(
    payload: CheckoutRequest,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    db: Session = Depends(get_db),
    user: User | None = Depends(get_optional_user),
    settings: Settings = Depends(get_settings),
):
    ip = _client_ip(request)
    rate_limiter.check(f"checkout:{ip}", limit=25, window_seconds=300)
    raw_cart = request.cookies.get(settings.CART_COOKIE_NAME)
    cart, _ = cart_service.resolve_cart(
        db, user=user, raw_cart_token=raw_cart, create_if_missing=False
    )
    return order_service.create_checkout(
        db,
        cart=cart,
        user=user,
        payload=payload,
        idempotency_key=idempotency_key,
        settings=settings,
    )


@router.post(
    "/checkout/quote",
    response_model=CheckoutQuoteResponse,
    dependencies=[Depends(verify_csrf)],
)
def checkout_quote(
    payload: CheckoutRequest,
    request: Request,
    db: Session = Depends(get_db),
    user: User | None = Depends(get_optional_user),
    settings: Settings = Depends(get_settings),
):
    rate_limiter.check(f"quote:{_client_ip(request)}", limit=40, window_seconds=300)
    raw_cart = request.cookies.get(settings.CART_COOKIE_NAME)
    cart, _ = cart_service.resolve_cart(db, user=user, raw_cart_token=raw_cart, create_if_missing=False)
    return order_service.build_checkout_quote(
        db, cart=cart, shipping_address=payload.shipping_address, settings=settings
    )


@router.post(
    "/payments/verify",
    response_model=PaymentVerifyResponse,
    dependencies=[Depends(verify_csrf)],
)
def verify_payment(
    payload: PaymentVerifyRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    return order_service.verify_payment_callback(
        db,
        razorpay_order_id=payload.razorpay_order_id,
        razorpay_payment_id=payload.razorpay_payment_id,
        razorpay_signature=payload.razorpay_signature,
        settings=settings,
    )


@router.post(
    "/payments/test-complete",
    response_model=OrderOut,
    dependencies=[Depends(verify_csrf)],
)
def simulate_test_payment(
    payload: TestPaymentSimulateRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    return order_service.simulate_test_payment(
        db, order_no=payload.order_no, outcome=payload.outcome, settings=settings
    )
