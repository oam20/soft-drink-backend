from apps.authorization.policies import require_permission


def require_fulfillment_write(user):
    return require_permission(user, "fulfillment:write")
