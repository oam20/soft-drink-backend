from apps.customauth.policies import require_authenticated
from apps.customers.models import Address
from shared.exceptions import DomainError


def require_owned_address(user, address_id) -> Address:
    authed = require_authenticated(user)
    addr = Address.objects.filter(id=address_id, user=authed).first()
    if not addr:
        raise DomainError(
            status_code=404,
            code="NOT_FOUND",
            message="Address not found.",
        )
    return addr
