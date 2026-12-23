from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.authorization.policies import require_permission
from apps.customauth.policies import require_authenticated
from apps.customauth.services import serialize_user
from apps.customers.selectors import list_addresses
from apps.customers.serializers import (
    AddressInputSerializer,
    AdminStoreSettingsSerializer,
    ProfileUpdateSerializer,
)
from apps.customers.services import (
    anonymize_user,
    create_address,
    delete_address,
    update_address,
    update_profile,
)
from apps.customers.settings_store import (
    get_runtime_store_config,
    update_runtime_store_config,
)
from shared.authentication import CsrfProtectedMixin
from shared.security import clear_session_cookie, get_client_ip


class MeView(CsrfProtectedMixin, APIView):
    def get(self, request):
        user = require_authenticated(request.user)
        return Response(serialize_user(user))

    def patch(self, request):
        user = require_authenticated(request.user)
        serializer = ProfileUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        updated = update_profile(user=user, data=serializer.validated_data)
        return Response(serialize_user(updated))

    def delete(self, request):
        user = require_authenticated(request.user)
        anonymize_user(user=user)
        resp = Response({"status": "anonymization_accepted"}, status=status.HTTP_202_ACCEPTED)
        clear_session_cookie(resp)
        return resp


class AddressesView(CsrfProtectedMixin, APIView):
    def get(self, request):
        user = require_authenticated(request.user)
        return Response(list_addresses(user))

    def post(self, request):
        user = require_authenticated(request.user)
        serializer = AddressInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        created = create_address(user=user, data=serializer.validated_data)
        return Response(created, status=status.HTTP_201_CREATED)


class AddressDetailView(CsrfProtectedMixin, APIView):
    def put(self, request, address_id):
        user = require_authenticated(request.user)
        serializer = AddressInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        updated = update_address(
            user=user, address_id=address_id, data=serializer.validated_data
        )
        return Response(updated)

    def delete(self, request, address_id):
        user = require_authenticated(request.user)
        delete_address(user=user, address_id=address_id)
        return Response(status=status.HTTP_204_NO_CONTENT)


class AdminStoreSettingsView(CsrfProtectedMixin, APIView):
    def get(self, request):
        require_permission(request.user, "settings:write")
        return Response(get_runtime_store_config())

    def patch(self, request):
        actor = require_permission(request.user, "settings:write")
        serializer = AdminStoreSettingsSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        return Response(
            update_runtime_store_config(
                data=serializer.validated_data,
                actor=actor,
                ip=get_client_ip(request),
            )
        )

    def put(self, request):
        return self.patch(request)
