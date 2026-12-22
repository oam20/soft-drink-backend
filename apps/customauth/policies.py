from apps.customauth.models import User
from shared.exceptions import DomainError


def require_authenticated(user: User | None) -> User:
    if not user or not getattr(user, "is_authenticated", False):
        raise DomainError(
            status_code=401,
            code="UNAUTHORIZED",
            message="Authentication is required.",
        )
    return user
