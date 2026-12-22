from datetime import timedelta

from django.conf import settings

from apps.customauth.models import AuthToken, Session, User
from shared.exceptions import DomainError
from shared.security import (
    generate_numeric_otp,
    generate_opaque_token,
    hash_token,
    utc_now,
)


def serialize_user(user: User) -> dict:
    return {
        "id": str(user.id),
        "email": user.email,
        "full_name": user.full_name,
        "phone": user.phone,
        "role": user.role,
        "email_verified": user.email_verified_at is not None,
    }


def register_user(*, email: str, password: str, full_name: str, phone: str | None = None) -> User:
    clean_email = email.strip().lower()
    if User.objects.filter(email=clean_email).exists():
        raise DomainError(
            status_code=409,
            code="EMAIL_TAKEN",
            message="An account with this email already exists.",
            fields={"email": ["Email is already registered."]},
        )

    clean_phone = (phone or "").strip() or None
    return User.objects.create_user(
        email=clean_email,
        password=password,
        full_name=full_name.strip(),
        phone=clean_phone,
        role=User.ROLE_CONSUMER,
        is_active=True,
    )


def authenticate_user(*, email: str, password: str) -> User:
    clean_email = email.strip().lower()
    user = User.objects.filter(email=clean_email).first()
    if not user or not user.check_password(password) or not user.is_active:
        raise DomainError(
            status_code=401,
            code="INVALID_CREDENTIALS",
            message="Invalid email or password.",
        )
    return user


def create_session(*, user: User, ip: str | None, user_agent: str | None) -> tuple[str, int]:
    raw_sid = generate_opaque_token(32)
    now = utc_now()
    ttl = settings.SESSION_TTL_DAYS * 86400
    Session.objects.create(
        user=user,
        token_hash=hash_token(raw_sid),
        ip=ip,
        user_agent=user_agent,
        last_seen_at=now,
        expires_at=now + timedelta(days=settings.SESSION_TTL_DAYS),
        absolute_expires_at=now + timedelta(days=settings.SESSION_ABS_TTL_DAYS),
    )
    return raw_sid, ttl


def revoke_session_by_raw_token(raw_sid: str | None) -> None:
    if not raw_sid:
        return
    Session.objects.filter(
        token_hash=hash_token(raw_sid), revoked_at__isnull=True
    ).update(revoked_at=utc_now())


def create_otp_code(*, email: str) -> str | None:
    clean_email = email.strip().lower()
    user = User.objects.filter(email=clean_email, is_active=True).first()
    if not user:
        return None
    code = generate_numeric_otp(6)
    AuthToken.objects.create(
        user=user,
        purpose=AuthToken.PURPOSE_OTP,
        token_hash=hash_token(f"{clean_email}:{code}"),
        expires_at=utc_now() + timedelta(minutes=10),
    )
    return code


def verify_otp_code(*, email: str, code: str) -> User:
    clean_email = email.strip().lower()
    user = User.objects.filter(email=clean_email, is_active=True).first()
    if not user:
        raise DomainError(
            status_code=401,
            code="INVALID_OTP",
            message="The OTP code is invalid or expired.",
        )

    now = utc_now()
    token_obj = (
        AuthToken.objects.filter(
            user=user,
            purpose=AuthToken.PURPOSE_OTP,
            token_hash=hash_token(f"{clean_email}:{code}"),
            used_at__isnull=True,
            expires_at__gt=now,
        )
        .order_by("-created_at")
        .first()
    )
    if not token_obj:
        raise DomainError(
            status_code=401,
            code="INVALID_OTP",
            message="The OTP code is invalid or expired.",
        )

    token_obj.used_at = now
    token_obj.save(update_fields=["used_at"])
    if user.email_verified_at is None:
        user.email_verified_at = now
        user.save(update_fields=["email_verified_at"])
    return user


def create_password_reset_token(*, email: str) -> str | None:
    clean_email = email.strip().lower()
    user = User.objects.filter(email=clean_email, is_active=True).first()
    if not user:
        return None
    raw_token = generate_opaque_token(24)
    AuthToken.objects.create(
        user=user,
        purpose=AuthToken.PURPOSE_RESET,
        token_hash=hash_token(raw_token),
        expires_at=utc_now() + timedelta(minutes=30),
    )
    return raw_token


def reset_password_with_token(*, raw_token: str, new_password: str) -> None:
    now = utc_now()
    token_obj = (
        AuthToken.objects.select_related("user")
        .filter(
            purpose=AuthToken.PURPOSE_RESET,
            token_hash=hash_token(raw_token),
            used_at__isnull=True,
            expires_at__gt=now,
        )
        .first()
    )
    if not token_obj or not token_obj.user.is_active:
        raise DomainError(
            status_code=400,
            code="INVALID_RESET_TOKEN",
            message="Password reset link is invalid or expired.",
        )

    user = token_obj.user
    user.set_password(new_password)
    user.save(update_fields=["password"])
    token_obj.used_at = now
    token_obj.save(update_fields=["used_at"])
    Session.objects.filter(user=user, revoked_at__isnull=True).update(revoked_at=now)
