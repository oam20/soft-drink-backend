from datetime import timedelta
from fastapi import Depends, Header, Request
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.core.problems import ProblemException
from app.core.security import constant_time_equals, hash_token, utc_now
from app.models import Session as UserSession, User


def _normalize_utc(dt):
    if dt is None:
        return None
    if dt.tzinfo is None:
        from datetime import timezone
        return dt.replace(tzinfo=timezone.utc)
    return dt


def verify_csrf(
    request: Request,
    x_csrf_token: str | None = Header(default=None, alias="X-CSRF-Token"),
    settings: Settings = Depends(get_settings),
) -> None:
    cookie_token = request.cookies.get(settings.CSRF_COOKIE_NAME)
    if not constant_time_equals(cookie_token, x_csrf_token):
        raise ProblemException(
            status_code=403,
            code="invalid_csrf",
            title="CSRF token missing or invalid",
            detail="Fetch /api/v1/auth/csrf first and pass X-CSRF-Token matching the csrf_token cookie.",
        )


def get_optional_session_and_user(
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> tuple[UserSession | None, User | None]:
    raw_sid = request.cookies.get(settings.SESSION_COOKIE_NAME)
    if not raw_sid:
        return None, None

    token_digest = hash_token(raw_sid)
    session_row = db.scalar(select(UserSession).where(UserSession.token_hash == token_digest))
    if not session_row or session_row.revoked_at is not None:
        return None, None

    now = utc_now()
    expires_at = _normalize_utc(session_row.expires_at)
    abs_expires_at = _normalize_utc(session_row.absolute_expires_at)
    if expires_at <= now or abs_expires_at <= now:
        return None, None

    user = db.get(User, session_row.user_id)
    if not user or not user.is_active or user.deleted_at is not None:
        return None, None

    # Slide session expiry softly without exceeding absolute cap
    new_sliding = min(now + timedelta(days=settings.SESSION_TTL_DAYS), abs_expires_at)
    session_row.last_seen_at = now
    session_row.expires_at = new_sliding
    db.commit()

    return session_row, user


def get_optional_user(
    pair: tuple[UserSession | None, User | None] = Depends(get_optional_session_and_user),
) -> User | None:
    return pair[1]


def get_current_user(
    pair: tuple[UserSession | None, User | None] = Depends(get_optional_session_and_user),
) -> User:
    _, user = pair
    if not user:
        raise ProblemException(
            status_code=401,
            code="unauthorized",
            title="Authentication required",
            detail="Please sign in to access this resource.",
        )
    return user


def require_admin(user: User = Depends(get_current_user)) -> User:
    if user.role != "admin":
        raise ProblemException(
            status_code=403,
            code="forbidden",
            title="Admin privileges required",
            detail="Your account does not have permission for admin operations.",
        )
    return user
