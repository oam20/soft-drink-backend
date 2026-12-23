from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.authorization.policies import require_permission
from apps.customauth.admin_services import (
    admin_create_user,
    admin_delete_user,
    admin_revoke_user_sessions,
    admin_update_user,
    get_admin_user_detail,
    list_admin_users,
)
from apps.customauth.serializers import (
    AdminUserCreateSerializer,
    AdminUserUpdateSerializer,
)
from shared.authentication import CsrfProtectedMixin
from shared.security import get_client_ip


class AdminUserListCreateView(CsrfProtectedMixin, APIView):
    def get(self, request):
        require_permission(request.user, "users:read")
        try:
            page = max(1, int(request.query_params.get("page", "1")))
        except ValueError:
            page = 1
        try:
            page_size = min(100, max(1, int(request.query_params.get("page_size", "50"))))
        except ValueError:
            page_size = 50
        role = request.query_params.get("role") or None
        is_active_raw = request.query_params.get("is_active")
        is_active = None
        if is_active_raw is not None and is_active_raw != "":
            is_active = is_active_raw.strip().lower() in {"true", "1", "yes"}

        items, total = list_admin_users(
            q=request.query_params.get("q"),
            role=role,
            is_active=is_active,
            page=page,
            page_size=page_size,
        )
        return Response(
            {
                "data": items,
                "meta": {"page": page, "page_size": page_size, "total": total},
            }
        )

    def post(self, request):
        actor = require_permission(request.user, "users:write")
        serializer = AdminUserCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        created = admin_create_user(
            data=serializer.validated_data,
            actor=actor,
            ip=get_client_ip(request),
        )
        return Response(created, status=status.HTTP_201_CREATED)


class AdminUserDetailView(CsrfProtectedMixin, APIView):
    def get(self, request, user_id):
        require_permission(request.user, "users:read")
        return Response(get_admin_user_detail(user_id=user_id))

    def patch(self, request, user_id):
        actor = require_permission(request.user, "users:write")
        serializer = AdminUserUpdateSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        updated = admin_update_user(
            user_id=user_id,
            data=serializer.validated_data,
            actor=actor,
            ip=get_client_ip(request),
        )
        return Response(updated)

    def delete(self, request, user_id):
        actor = require_permission(request.user, "users:write")
        admin_delete_user(
            user_id=user_id,
            actor=actor,
            ip=get_client_ip(request),
        )
        return Response(status=status.HTTP_204_NO_CONTENT)


class AdminUserRevokeSessionsView(CsrfProtectedMixin, APIView):
    def post(self, request, user_id):
        actor = require_permission(request.user, "users:write")
        revoked = admin_revoke_user_sessions(
            user_id=user_id,
            actor=actor,
            ip=get_client_ip(request),
        )
        return Response({"revoked_count": revoked})
