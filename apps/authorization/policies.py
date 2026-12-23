from apps.customauth.models import User
from apps.customauth.policies import require_authenticated
from shared.exceptions import DomainError

ROLE_PERMISSIONS: dict[str, set[str]] = {
    User.ROLE_CONSUMER: {
        "account:self",
        "cart:self",
        "orders:self",
    },
    User.ROLE_OPS: {
        "account:self",
        "orders:read",
        "orders:transition",
        "fulfillment:write",
        "inventory:read",
        "contact:manage",
    },
    User.ROLE_ADMIN: {
        "*",
        "account:self",
        "catalog:write",
        "inventory:read",
        "inventory:adjust",
        "orders:read",
        "orders:transition",
        "orders:refund",
        "fulfillment:write",
        "audit:read",
        "contact:manage",
        "pincodes:write",
        "settings:write",
        "logs:read",
        "users:read",
        "users:write",
    },
}


def get_user_permissions(user: User | None) -> set[str]:
    if not user or not getattr(user, "is_authenticated", False) or not user.is_active:
        return set()
    return set(ROLE_PERMISSIONS.get(user.role, set()))


def has_permission(user: User | None, permission: str) -> bool:
    """Fail-closed authorization policy evaluator."""
    perms = get_user_permissions(user)
    return "*" in perms or permission in perms


def require_permission(user: User | None, permission: str) -> User:
    authed = require_authenticated(user)
    if not has_permission(authed, permission):
        raise DomainError(
            status_code=403,
            code="FORBIDDEN",
            message="You do not have permission to perform this action.",
        )
    return authed


def require_admin(user: User | None) -> User:
    authed = require_authenticated(user)
    if authed.role != User.ROLE_ADMIN:
        raise DomainError(
            status_code=403,
            code="FORBIDDEN",
            message="Administrator access required.",
        )
    return authed


def can_access_order(user: User | None, order) -> bool:
    if not user or not getattr(user, "is_authenticated", False) or not user.is_active:
        return False
    if has_permission(user, "orders:read"):
        return True
    return order.user_id == user.id


def get_capabilities(user: User | None) -> dict:
    """Backend-driven navigation & capability map for frontend portals."""
    if not user or not getattr(user, "is_authenticated", False):
        return {
            "authenticated": False,
            "role": "guest",
            "permissions": [],
            "navigation": [],
        }

    perms = sorted(get_user_permissions(user))
    nav: list[dict] = []
    if has_permission(user, "orders:read") or has_permission(user, "catalog:write"):
        nav.append({"id": "overview", "label": "Overview"})
    if has_permission(user, "catalog:write"):
        nav.append({"id": "catalog", "label": "Catalog & SKUs"})
    if has_permission(user, "inventory:read") or has_permission(user, "inventory:adjust"):
        nav.append({"id": "inventory", "label": "Inventory"})
    if has_permission(user, "orders:read"):
        nav.append({"id": "orders", "label": "Orders"})
    if has_permission(user, "users:read"):
        nav.append({"id": "users", "label": "Users & Access"})
    if has_permission(user, "contact:manage"):
        nav.append({"id": "messages", "label": "Inquiries & Routing"})
    if has_permission(user, "pincodes:write"):
        nav.append({"id": "pincodes", "label": "Pincodes & Delivery"})
    if has_permission(user, "settings:write"):
        nav.append({"id": "settings", "label": "Store Settings"})
    if has_permission(user, "logs:read"):
        nav.append({"id": "logs", "label": "Payments & Emails"})
    if has_permission(user, "audit:read"):
        nav.append({"id": "audit", "label": "Audit Log"})

    return {
        "authenticated": True,
        "role": user.role,
        "permissions": perms,
        "navigation": nav,
    }
