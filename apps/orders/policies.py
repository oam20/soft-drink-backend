from apps.authorization.policies import can_access_order, require_permission
from apps.customauth.policies import require_authenticated
from apps.orders.models import Order
from shared.exceptions import DomainError


def require_order_view_access(user, order: Order) -> None:
    authed = require_authenticated(user)
    if not can_access_order(authed, order):
        raise DomainError(
            status_code=403,
            code="FORBIDDEN",
            message="You do not have permission to view this order.",
        )


def require_order_owner_or_admin(user, order: Order) -> None:
    require_order_view_access(user, order)


def require_order_transition_permission(user):
    return require_permission(user, "orders:transition")
