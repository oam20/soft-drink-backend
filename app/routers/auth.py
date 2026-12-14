import logging
from fastapi import APIRouter, Depends, Request, Response, status
from sqlalchemy.orm import Session
from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.core.dependencies import verify_csrf
from app.core.security import (
    clear_session_cookie,
    generate_opaque_token,
    rate_limiter,
    set_csrf_cookie,
    set_session_cookie,
)
from app.schemas.phase3 import (
    ForgotPasswordRequest,
    LoginRequest,
    OtpRequest,
    OtpVerifyRequest,
    RegisterRequest,
    ResetPasswordRequest,
    UserOut,
)
from app.services import auth_service, cart_service

logger = logging.getLogger("solara.auth")
router = APIRouter(prefix="/auth", tags=["Auth"])


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


@router.get("/csrf")
def get_csrf_token(
    response: Response,
    settings: Settings = Depends(get_settings),
) -> dict[str, str]:
    token = generate_opaque_token(24)
    set_csrf_cookie(response, csrf_token=token, settings=settings)
    return {"csrf_token": token}


@router.post(
    "/register",
    status_code=status.HTTP_201_CREATED,
    response_model=UserOut,
    dependencies=[Depends(verify_csrf)],
)
def register(
    payload: RegisterRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    ip = _client_ip(request)
    rate_limiter.check(f"register:{ip}", limit=10, window_seconds=300)
    user = auth_service.register_user(db, payload)
    raw_sid, max_age = auth_service.create_session(
        db,
        user=user,
        settings=settings,
        ip=ip,
        user_agent=request.headers.get("user-agent"),
    )
    set_session_cookie(
        response, raw_token=raw_sid, settings=settings, max_age_seconds=max_age
    )
    cart_service.merge_guest_cart_to_user(
        db, user=user, raw_cart_token=request.cookies.get(settings.CART_COOKIE_NAME)
    )
    return auth_service.serialize_user(user)


@router.post(
    "/login",
    response_model=UserOut,
    dependencies=[Depends(verify_csrf)],
)
def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    ip = _client_ip(request)
    email_key = payload.email.strip().lower()
    rate_limiter.check(f"login:ip:{ip}", limit=20, window_seconds=60)
    rate_limiter.check(f"login:acct:{email_key}", limit=10, window_seconds=300)

    user = auth_service.authenticate_user(db, email=email_key, password=payload.password)
    raw_sid, max_age = auth_service.create_session(
        db,
        user=user,
        settings=settings,
        ip=ip,
        user_agent=request.headers.get("user-agent"),
    )
    set_session_cookie(
        response, raw_token=raw_sid, settings=settings, max_age_seconds=max_age
    )
    cart_service.merge_guest_cart_to_user(
        db, user=user, raw_cart_token=request.cookies.get(settings.CART_COOKIE_NAME)
    )
    return auth_service.serialize_user(user)


@router.post(
    "/logout",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(verify_csrf)],
)
def logout(
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> None:
    raw_sid = request.cookies.get(settings.SESSION_COOKIE_NAME)
    auth_service.revoke_session_by_raw_token(db, raw_sid)
    clear_session_cookie(response, settings=settings)


@router.post(
    "/otp/request",
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(verify_csrf)],
)
def request_otp(
    payload: OtpRequest,
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, str]:
    ip = _client_ip(request)
    email_key = payload.email.strip().lower()
    rate_limiter.check(f"otp:ip:{ip}", limit=10, window_seconds=300)
    rate_limiter.check(f"otp:acct:{email_key}", limit=5, window_seconds=300)

    code = auth_service.create_otp_code(db, email=email_key)
    if code and settings.APP_ENV != "production":
        logger.info("DEV OTP generated for %s: %s", email_key, code)
    return {"status": "accepted"}


@router.post(
    "/otp/verify",
    response_model=UserOut,
    dependencies=[Depends(verify_csrf)],
)
def verify_otp(
    payload: OtpVerifyRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    ip = _client_ip(request)
    email_key = payload.email.strip().lower()
    rate_limiter.check(f"otp_verify:{ip}:{email_key}", limit=10, window_seconds=300)

    user = auth_service.verify_otp_code(db, email=email_key, code=payload.code)
    raw_sid, max_age = auth_service.create_session(
        db,
        user=user,
        settings=settings,
        ip=ip,
        user_agent=request.headers.get("user-agent"),
    )
    set_session_cookie(
        response, raw_token=raw_sid, settings=settings, max_age_seconds=max_age
    )
    cart_service.merge_guest_cart_to_user(
        db, user=user, raw_cart_token=request.cookies.get(settings.CART_COOKIE_NAME)
    )
    return auth_service.serialize_user(user)


@router.post(
    "/password/forgot",
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(verify_csrf)],
)
def forgot_password(
    payload: ForgotPasswordRequest,
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, str]:
    ip = _client_ip(request)
    email_key = payload.email.strip().lower()
    rate_limiter.check(f"pw_forgot:{ip}", limit=10, window_seconds=300)

    token = auth_service.create_password_reset_token(db, email=email_key)
    if token and settings.APP_ENV != "production":
        logger.info("DEV password reset token for %s: %s", email_key, token)
    return {"status": "accepted"}


@router.post(
    "/password/reset",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(verify_csrf)],
)
def reset_password(
    payload: ResetPasswordRequest,
    response: Response,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> None:
    auth_service.reset_password_with_token(
        db, raw_token=payload.token, new_password=payload.new_password
    )
    clear_session_cookie(response, settings=settings)
