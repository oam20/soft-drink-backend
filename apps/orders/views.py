from rest_framework.response import Response
from rest_framework.views import APIView

from apps.authorization.policies import require_permission
from apps.customauth.policies import require_authenticated
from apps.orders.policies import require_order_transition_permission
from apps.orders.selectors import (
    admin_list_orders,
    build_invoice_data,
    get_user_order,
    list_user_orders,
    track_guest_order,
)
from apps.orders.serializers import (
    AdminOrderStatusSerializer,
    GuestOrderTrackSerializer,
)
from apps.orders.services import admin_transition_status, cancel_user_order
from shared.authentication import CsrfProtectedMixin
from shared.rate_limit import rate_limiter
from shared.security import get_client_ip


class OrderListView(APIView):
    def get(self, request):
        user = require_authenticated(request.user)
        try:
            page = max(1, int(request.query_params.get("page", "1")))
        except ValueError:
            page = 1
        try:
            page_size = min(100, max(1, int(request.query_params.get("page_size", "20"))))
        except ValueError:
            page_size = 20
        items, total = list_user_orders(user=user, page=page, page_size=page_size)
        return Response(
            {"data": items, "meta": {"page": page, "page_size": page_size, "total": total}}
        )


class GuestOrderTrackView(CsrfProtectedMixin, APIView):
    authentication_classes = []

    def post(self, request):
        ip = get_client_ip(request)
        rate_limiter.check(f"track:{ip}", limit=20, window_seconds=300)
        serializer = GuestOrderTrackSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        return Response(
            track_guest_order(order_no=data["order_no"], contact=data["contact"])
        )


class OrderDetailView(APIView):
    def get(self, request, order_no: str):
        user = require_authenticated(request.user)
        return Response(get_user_order(user=user, order_no=order_no))


class OrderCancelView(CsrfProtectedMixin, APIView):
    def post(self, request, order_no: str):
        user = require_authenticated(request.user)
        return Response(
            cancel_user_order(user=user, order_no=order_no, ip=get_client_ip(request))
        )


class OrderInvoiceView(APIView):
    def get(self, request, order_no: str):
        user = require_authenticated(request.user)
        return Response(build_invoice_data(user=user, order_no=order_no))


class AdminOrderListView(APIView):
    def get(self, request):
        require_permission(request.user, "orders:read")
        try:
            page = max(1, int(request.query_params.get("page", "1")))
        except ValueError:
            page = 1
        try:
            page_size = min(100, max(1, int(request.query_params.get("page_size", "20"))))
        except ValueError:
            page_size = 20
        status_filter = request.query_params.get("status")
        q = request.query_params.get("q")
        items, total = admin_list_orders(
            page=page, page_size=page_size, status=status_filter, q=q
        )
        return Response(
            {"data": items, "meta": {"page": page, "page_size": page_size, "total": total}}
        )


class AdminOrderDetailView(APIView):
    def get(self, request, order_no: str):
        actor = require_permission(request.user, "orders:read")
        return Response(get_user_order(user=actor, order_no=order_no))


class AdminOrderStatusView(CsrfProtectedMixin, APIView):
    def post(self, request, order_no: str):
        actor = require_order_transition_permission(request.user)
        serializer = AdminOrderStatusSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        return Response(
            admin_transition_status(
                order_no=order_no,
                to_status=data["to_status"],
                note=data.get("note"),
                actor=actor,
                ip=get_client_ip(request),
            )
        )
