from datetime import timedelta
from uuid import UUID
from sqlalchemy import select, update
from sqlalchemy.orm import Session
from app.core.config import Settings
from app.core.problems import ProblemException
from app.core.security import (
    generate_numeric_otp,
    generate_opaque_token,
    hash_password,
    hash_token,
    utc_now,
    verify_password,
)
from app.models import Address, AuthToken, Session as UserSession, User
from app.schemas.phase3 import AddressInput, ProfileUpdate, RegisterRequest


def _as_utc(dt):
    if dt is None:
        return None
    if dt.tzinfo is None:
        from datetime import timezone
        return dt.replace(tzinfo=timezone.utc)
    return dt


def serialize_user(user: User) -> dict:
    return {
        "id": user.id,
        "email": user.email,
        "full_name": user.full_name,
        "phone": user.phone,
        "role": user.role,
        "b2b_status": user.b2b_status,
        "business_name": user.business_name,
        "gstin": user.gstin,
        "email_verified": user.email_verified_at is not None,
    }


def create_session(
    db: Session,
    *,
    user: User,
    settings: Settings,
    ip: str | None,
    user_agent: str | None,
) -> tuple[str, int]:
    raw_token = generate_opaque_token(32)
    now = utc_now()
    ttl_seconds = settings.SESSION_TTL_DAYS * 86400
    session_row = UserSession(
        user_id=user.id,
        token_hash=hash_token(raw_token),
        created_at=now,
        last_seen_at=now,
        expires_at=now + timedelta(days=settings.SESSION_TTL_DAYS),
        absolute_expires_at=now + timedelta(days=settings.SESSION_ABS_TTL_DAYS),
        ip=ip,
        user_agent=user_agent[:500] if user_agent else None,
    )
    user.last_login_at = now
    db.add(session_row)
    db.commit()
    return raw_token, ttl_seconds


def register_user(db: Session, payload: RegisterRequest) -> User:
    normalized_email = payload.email.strip().lower()
    existing = db.scalar(select(User).where(User.email == normalized_email))
    if existing:
        raise ProblemException(
            status_code=409,
            code="duplicate",
            title="Account already exists",
            detail="An account with this email is already registered.",
        )

    user = User(
        email=normalized_email,
        password_hash=hash_password(payload.password),
        full_name=payload.full_name.strip(),
        phone=payload.phone,
        role="consumer",
        b2b_status="none",
        is_active=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def authenticate_user(db: Session, *, email: str, password: str) -> User:
    normalized_email = email.strip().lower()
    user = db.scalar(select(User).where(User.email == normalized_email))
    if (
        not user
        or not user.is_active
        or user.deleted_at is not None
        or not verify_password(password, user.password_hash)
    ):
        raise ProblemException(
            status_code=401,
            code="unauthorized",
            title="Invalid credentials",
            detail="Email or password is incorrect.",
        )
    return user


def revoke_session_by_raw_token(db: Session, raw_token: str | None) -> None:
    if not raw_token:
        return
    digest = hash_token(raw_token)
    session_row = db.scalar(select(UserSession).where(UserSession.token_hash == digest))
    if session_row and session_row.revoked_at is None:
        session_row.revoked_at = utc_now()
        db.commit()


def create_otp_code(db: Session, *, email: str) -> str | None:
    normalized_email = email.strip().lower()
    user = db.scalar(
        select(User).where(User.email == normalized_email, User.deleted_at.is_(None))
    )
    # Never expose whether the email exists to caller; still write token only if valid/pending
    code = generate_numeric_otp(6)
    now = utc_now()
    db.add(
        AuthToken(
            user_id=user.id if user else None,
            email=normalized_email,
            purpose="email_otp",
            token_hash=hash_token(f"{normalized_email}:{code}"),
            attempts=0,
            expires_at=now + timedelta(minutes=10),
        )
    )
    db.commit()
    return code if user else None


def verify_otp_code(db: Session, *, email: str, code: str) -> User:
    normalized_email = email.strip().lower()
    token_row = db.scalar(
        select(AuthToken)
        .where(
            AuthToken.email == normalized_email,
            AuthToken.purpose == "email_otp",
            AuthToken.used_at.is_(None),
        )
        .order_by(AuthToken.created_at.desc())
        .limit(1)
    )
    now = utc_now()
    if (
        not token_row
        or _as_utc(token_row.expires_at) <= now
        or token_row.attempts >= 5
    ):
        raise ProblemException(
            status_code=401,
            code="unauthorized",
            title="Invalid or expired OTP",
            detail="The one-time code is invalid, expired, or has exceeded maximum attempts.",
        )

    expected_digest = hash_token(f"{normalized_email}:{code}")
    if token_row.token_hash != expected_digest:
        token_row.attempts += 1
        db.commit()
        raise ProblemException(
            status_code=401,
            code="unauthorized",
            title="Invalid or expired OTP",
            detail="The one-time code did not match.",
        )

    user = db.scalar(
        select(User).where(
            User.email == normalized_email,
            User.is_active.is_(True),
            User.deleted_at.is_(None),
        )
    )
    if not user:
        raise ProblemException(
            status_code=401,
            code="unauthorized",
            title="Account unavailable",
            detail="No active account matches this email address.",
        )

    token_row.used_at = now
    if user.email_verified_at is None:
        user.email_verified_at = now
    db.commit()
    return user


def create_password_reset_token(db: Session, *, email: str) -> str | None:
    normalized_email = email.strip().lower()
    user = db.scalar(
        select(User).where(
            User.email == normalized_email,
            User.is_active.is_(True),
            User.deleted_at.is_(None),
        )
    )
    if not user:
        return None

    raw_token = generate_opaque_token(24)
    db.add(
        AuthToken(
            user_id=user.id,
            email=normalized_email,
            purpose="password_reset",
            token_hash=hash_token(raw_token),
            attempts=0,
            expires_at=utc_now() + timedelta(minutes=30),
        )
    )
    db.commit()
    return raw_token


def reset_password_with_token(db: Session, *, raw_token: str, new_password: str) -> None:
    now = utc_now()
    digest = hash_token(raw_token)
    token_row = db.scalar(
        select(AuthToken)
        .where(
            AuthToken.purpose == "password_reset",
            AuthToken.token_hash == digest,
            AuthToken.used_at.is_(None),
        )
        .limit(1)
    )
    if not token_row or _as_utc(token_row.expires_at) <= now or not token_row.user_id:
        raise ProblemException(
            status_code=400,
            code="invalid_token",
            title="Invalid or expired reset token",
            detail="Request a fresh password reset link.",
        )

    user = db.get(User, token_row.user_id)
    if not user or user.deleted_at is not None:
        raise ProblemException(
            status_code=400,
            code="invalid_token",
            title="Account unavailable",
            detail="Unable to reset password for this account.",
        )

    user.password_hash = hash_password(new_password)
    token_row.used_at = now
    # Revoke all active sessions for security
    db.execute(
        update(UserSession)
        .where(UserSession.user_id == user.id, UserSession.revoked_at.is_(None))
        .values(revoked_at=now)
    )
    db.commit()


def update_profile(db: Session, user: User, payload: ProfileUpdate) -> User:
    if payload.full_name is not None:
        user.full_name = payload.full_name.strip()
    if payload.phone is not None:
        user.phone = payload.phone
    db.commit()
    db.refresh(user)
    return user


def anonymize_user(db: Session, user: User) -> None:
    now = utc_now()
    user.email = f"deleted-{user.id}@anonymized.local"
    user.full_name = "Deleted User"
    user.phone = None
    user.password_hash = None
    user.is_active = False
    user.deleted_at = now
    db.execute(
        update(UserSession)
        .where(UserSession.user_id == user.id, UserSession.revoked_at.is_(None))
        .values(revoked_at=now)
    )
    db.commit()


def list_addresses(db: Session, user_id: UUID) -> list[Address]:
    return list(
        db.scalars(
            select(Address)
            .where(Address.user_id == user_id)
            .order_by(Address.is_default.desc(), Address.created_at.desc())
        )
    )


def create_address(db: Session, user_id: UUID, payload: AddressInput) -> Address:
    if payload.is_default:
        db.execute(
            update(Address).where(Address.user_id == user_id).values(is_default=False)
        )
    addr = Address(user_id=user_id, **payload.model_dump())
    db.add(addr)
    db.commit()
    db.refresh(addr)
    return addr


def update_address(
    db: Session, user_id: UUID, address_id: UUID, payload: AddressInput
) -> Address:
    addr = db.scalar(
        select(Address).where(Address.id == address_id, Address.user_id == user_id)
    )
    if not addr:
        raise ProblemException(
            status_code=404,
            code="not_found",
            title="Address not found",
            detail="No saved address matched that ID.",
        )
    if payload.is_default:
        db.execute(
            update(Address)
            .where(Address.user_id == user_id, Address.id != address_id)
            .values(is_default=False)
        )
    for k, v in payload.model_dump().items():
        setattr(addr, k, v)
    db.commit()
    db.refresh(addr)
    return addr


def delete_address(db: Session, user_id: UUID, address_id: UUID) -> None:
    addr = db.scalar(
        select(Address).where(Address.id == address_id, Address.user_id == user_id)
    )
    if not addr:
        raise ProblemException(
            status_code=404,
            code="not_found",
            title="Address not found",
            detail="No saved address matched that ID.",
        )
    db.delete(addr)
    db.commit()
