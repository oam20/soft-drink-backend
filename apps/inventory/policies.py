from apps.authorization.policies import require_permission


def require_inventory_adjust(user):
    return require_permission(user, "inventory:adjust")
