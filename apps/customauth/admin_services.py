from django.db import transaction
from django.db.models import Count, Q, Sum

from apps.authorization.services import record_audit
from apps.customauth.models import Session, User
from apps.customers.selectors import list_addresses
from apps.orders.models import Order
from apps.orders.selectors import list_user_orders
from shared.exceptions import DomainError
from shared.security import utc_now


def _user_aggregates(user_ids: list) -> tuple[dict, dict]:
    if not user_ids:
        return {}, {}

    now = utc_now()
    order_rows = (
        Order.objects.filter(user_id__in=user_ids)
        .values("user_id")
        .annotate(cnt=Count("id"), spent=Sum("total_paise"))
    )
    orders_map = {
        row["user_id"]: (int(row["cnt"] or 0), int(row["spent"] or 0))
        for row in order_rows
    }

    session_rows = (
        Session.objects.filter(
            user_id__in=user_ids,
            revoked_at__isnull=True,
            expires_at__gt=now,
        )
        .values("user_id")
        .annotate(cnt=Count("id"))
    )
    sessions_map = {row["user_id"]: int(row["cnt"] or 0) for row in session_rows}
    return orders_map, sessions_map


def serialize_admin_user(
    user: User,
    *,
    orders_count: int = 0,
    total_spent_paise: int = 0,
    active_sessions_count: int = 0,
) -> dict:
    return {
        "id": str(user.id),
        "email": user.email,
        "full_name": user.full_name,
        "phone": user.phone,
        "role": user.role,
        "is_active": user.is_active,
        "is_staff": user.is_staff,
        "email_verified": user.email_verified_at is not None,
        "created_at": user.created_at.isoformat(),
        "updated_at": user.updated_at.isoformat(),
        "orders_count": orders_count,
        "total_spent_paise": total_spent_paise,
        "active_sessions_count": active_sessions_count,
    }


def list_admin_users(
    *,
    q: str | None = None,
    role: str | None = None,
    is_active: bool | None = None,
    page: int = 1,
    page_size: int = 50,
) -> tuple[list[dict], int]:
    qs = User.objects.all().order_by("-created_at")
    if role:
        qs = qs.filter(role=role)
    if is_active is not None:
        qs = qs.filter(is_active=is_active)
    if q and q.strip():
        needle = q.strip()
        qs = qs.filter(
            Q(email__icontains=needle)
            | Q(full_name__icontains=needle)
            | Q(phone__icontains=needle)
        )

    total = qs.count()
    offset = (page - 1) * page_size
    users = list(qs[offset : offset + page_size])
    orders_map, sessions_map = _user_aggregates([u.id for u in users])

    items = []
    for u in users:
        cnt, spent = orders_map.get(u.id, (0, 0))
        items.append(
            serialize_admin_user(
                u,
                orders_count=cnt,
                total_spent_paise=spent,
                active_sessions_count=sessions_map.get(u.id, 0),
            )
        )
    return items, total


def get_admin_user_detail(*, user_id) -> dict:
    user = User.objects.filter(id=user_id).first()
    if not user:
        raise DomainError(status_code=404, code="NOT_FOUND", message="User not found.")

    orders_map, sessions_map = _user_aggregates([user.id])
    cnt, spent = orders_map.get(user.id, (0, 0))
    payload = serialize_admin_user(
        user,
        orders_count=cnt,
        total_spent_paise=spent,
        active_sessions_count=sessions_map.get(user.id, 0),
    )
    orders, _ = list_user_orders(user=user, page=1, page_size=10)
    payload["addresses"] = list_addresses(user)
    payload["recent_orders"] = orders
    return payload


@transaction.atomic
def admin_create_user(*, data: dict, actor: User, ip: str | None = None) -> dict:
    clean_email = data["email"].strip().lower()
    if User.objects.filter(email=clean_email).exists():
        raise DomainError(
            status_code=409,
            code="EMAIL_TAKEN",
            message="An account with this email already exists.",
            fields={"email": ["Email is already registered."]},
        )

    role = data.get("role", User.ROLE_CONSUMER)
    clean_phone = (data.get("phone") or "").strip() or None
    verified = bool(data.get("email_verified", True))
    user = User.objects.create_user(
        email=clean_email,
        password=data["password"],
        full_name=data["full_name"].strip(),
        phone=clean_phone,
        role=role,
        is_active=bool(data.get("is_active", True)),
        is_staff=role in {User.ROLE_ADMIN, User.ROLE_OPS},
        email_verified_at=utc_now() if verified else None,
    )

    record_audit(
        actor=actor,
        action="user.create",
        entity_type="user",
        entity_id=str(user.id),
        before=None,
        after={"email": user.email, "role": user.role, "is_active": user.is_active},
        ip=ip,
    )
    return serialize_admin_user(user)


def _assert_remaining_active_admin(*, target_user: User) -> None:
    if target_user.role == User.ROLE_ADMIN and target_user.is_active:
        others = User.objects.filter(
            role=User.ROLE_ADMIN, is_active=True
        ).exclude(id=target_user.id)
        if not others.exists():
            raise DomainError(
                status_code=400,
                code="LAST_ADMIN",
                message="At least one active administrator account must remain.",
            )


@transaction.atomic
def admin_update_user(*, user_id, data: dict, actor: User, ip: str | None = None) -> dict:
    user = User.objects.filter(id=user_id).first()
    if not user:
        raise DomainError(status_code=404, code="NOT_FOUND", message="User not found.")

    before = {
        "full_name": user.full_name,
        "role": user.role,
        "is_active": user.is_active,
        "email_verified": user.email_verified_at is not None,
    }

    next_role = data.get("role", user.role)
    next_active = data.get("is_active", user.is_active)

    if user.id == actor.id and (next_role != User.ROLE_ADMIN or not next_active):
        raise DomainError(
            status_code=400,
            code="SELF_LOCKOUT",
            message="You cannot demote or deactivate your own administrator account.",
        )

    if (next_role != User.ROLE_ADMIN or not next_active) and user.role == User.ROLE_ADMIN:
        _assert_remaining_active_admin(target_user=user)

    if "full_name" in data:
        user.full_name = data["full_name"].strip()
    if "phone" in data:
        user.phone = (data.get("phone") or "").strip() or None
    if "role" in data:
        user.role = next_role
        user.is_staff = next_role in {User.ROLE_ADMIN, User.ROLE_OPS}
    if "is_active" in data:
        user.is_active = bool(next_active)
    if "email_verified" in data:
        if data["email_verified"]:
            user.email_verified_at = user.email_verified_at or utc_now()
        else:
            user.email_verified_at = None

    new_password = (data.get("password") or "").strip()
    if new_password:
        user.set_password(new_password)

    user.save()

    now = utc_now()
    if not user.is_active or new_password:
        Session.objects.filter(user=user, revoked_at__isnull=True).update(revoked_at=now)

    record_audit(
        actor=actor,
        action="user.update",
        entity_type="user",
        entity_id=str(user.id),
        before=before,
        after={
            "full_name": user.full_name,
            "role": user.role,
            "is_active": user.is_active,
            "email_verified": user.email_verified_at is not None,
            "password_reset": bool(new_password),
        },
        ip=ip,
    )
    return get_admin_user_detail(user_id=user.id)


@transaction.atomic
def admin_revoke_user_sessions(*, user_id, actor: User, ip: str | None = None) -> int:
    user = User.objects.filter(id=user_id).first()
    if not user:
        raise DomainError(status_code=404, code="NOT_FOUND", message="User not found.")

    count = Session.objects.filter(user=user, revoked_at__isnull=True).update(
        revoked_at=utc_now()
    )
    record_audit(
        actor=actor,
        action="user.sessions.revoke",
        entity_type="user",
        entity_id=str(user.id),
        before=None,
        after={"revoked_sessions": count},
        ip=ip,
    )
    return int(count)


@transaction.atomic
def admin_delete_user(*, user_id, actor: User, ip: str | None = None) -> None:
    user = User.objects.filter(id=user_id).first()
    if not user:
        raise DomainError(status_code=404, code="NOT_FOUND", message="User not found.")

    if user.id == actor.id:
        raise DomainError(
            status_code=400,
            code="SELF_LOCKOUT",
            message="You cannot delete your own administrator account.",
        )

    _assert_remaining_active_admin(target_user=user)

    if Order.objects.filter(user=user).exists():
        raise DomainError(
            status_code=409,
            code="USER_HAS_ORDERS",
            message="Users with existing orders cannot be deleted; deactivate the account instead.",
        )

    before = {"email": user.email, "role": user.role}
    entity_id = str(user.id)
    user.delete()
    record_audit(
        actor=actor,
        action="user.delete",
        entity_type="user",
        entity_id=entity_id,
        before=before,
        after=None,
        ip=ip,
    )
