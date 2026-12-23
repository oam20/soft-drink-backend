from django.db import transaction

from apps.customauth.models import Session, User
from apps.customers.models import Address
from apps.customers.policies import require_owned_address
from apps.customers.selectors import serialize_address
from shared.security import utc_now


def update_profile(*, user: User, data: dict) -> User:
    if "full_name" in data:
        user.full_name = data["full_name"].strip()
    if "phone" in data:
        user.phone = (data["phone"] or "").strip() or None
    user.save()
    return user


@transaction.atomic
def anonymize_user(*, user: User) -> None:
    user.email = f"deleted-{user.id}@anonymized.invalid"
    user.full_name = "Deleted User"
    user.phone = None
    user.is_active = False
    user.set_unusable_password()
    user.save()
    Session.objects.filter(user=user, revoked_at__isnull=True).update(revoked_at=utc_now())
    Address.objects.filter(user=user).delete()


@transaction.atomic
def create_address(*, user: User, data: dict) -> dict:
    if data.get("is_default"):
        Address.objects.filter(user=user, is_default=True).update(is_default=False)
    addr = Address.objects.create(user=user, **data)
    return serialize_address(addr)


@transaction.atomic
def update_address(*, user: User, address_id, data: dict) -> dict:
    addr = require_owned_address(user, address_id)
    if data.get("is_default"):
        Address.objects.filter(user=user, is_default=True).exclude(id=addr.id).update(
            is_default=False
        )
    for key, val in data.items():
        setattr(addr, key, val)
    addr.save()
    return serialize_address(addr)


def delete_address(*, user: User, address_id) -> None:
    addr = require_owned_address(user, address_id)
    addr.delete()
