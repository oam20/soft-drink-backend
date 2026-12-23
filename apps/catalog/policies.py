from apps.authorization.policies import has_permission, require_permission


def can_view_admin_catalog(user) -> bool:
    return has_permission(user, "catalog:write")


def require_catalog_write(user):
    return require_permission(user, "catalog:write")


def require_contact_manage(user):
    return require_permission(user, "contact:manage")


def require_pincodes_write(user):
    return require_permission(user, "pincodes:write")
