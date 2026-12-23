from apps.authorization.policies import require_permission


def require_refund_permission(user):
    return require_permission(user, "orders:refund")
