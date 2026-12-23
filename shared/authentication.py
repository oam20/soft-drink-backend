from datetime import timedelta

from django.conf import settings
from rest_framework.authentication import BaseAuthentication

from apps.customauth.models import Session
from shared.exceptions import DomainError
from shared.security import constant_time_equals, hash_token, utc_now


class CookieSessionAuthentication(BaseAuthentication):
    """Authenticate opaque HttpOnly `sid` session cookies stored as SHA-256 hashes."""

    def authenticate(self, request):
        raw_token = request.COOKIES.get(settings.SESSION_COOKIE_NAME)
        if not raw_token:
            return None

        token_digest = hash_token(raw_token)
        session = (
            Session.objects.select_related("user")
            .filter(token_hash=token_digest, revoked_at__isnull=True)
            .first()
        )
        if not session or not session.user or not session.user.is_active:
            return None

        now = utc_now()
        if session.expires_at <= now or session.absolute_expires_at <= now:
            return None

        # Throttle sliding-session DB writes so read/cart taps avoid redundant UPDATE round-trips
        if not session.last_seen_at or (now - session.last_seen_at) >= timedelta(minutes=5):
            sliding = now + timedelta(days=settings.SESSION_TTL_DAYS)
            session.last_seen_at = now
            session.expires_at = min(sliding, session.absolute_expires_at)
            session.save(update_fields=["last_seen_at", "expires_at"])

        return (session.user, session)


def verify_csrf(request) -> None:
    """Enforce double-submit X-CSRF-Token header matching cookie on mutating requests."""
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return
    cookie_token = request.COOKIES.get(settings.CSRF_COOKIE_NAME)
    header_token = request.headers.get("X-CSRF-Token")
    if not constant_time_equals(cookie_token, header_token):
        raise DomainError(
            status_code=403,
            code="CSRF_FAILED",
            message="Missing or invalid CSRF token. Refresh the page and try again.",
        )


class CsrfProtectedMixin:
    """Mixin for DRF APIViews that mutate state and enforce double-submit CSRF."""

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        verify_csrf(request)
