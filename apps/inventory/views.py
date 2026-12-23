from rest_framework.response import Response
from rest_framework.views import APIView

from apps.authorization.policies import require_permission
from apps.inventory.policies import require_inventory_adjust
from apps.inventory.selectors import list_active_reservations, list_stock_movements
from apps.inventory.serializers import StockAdjustmentSerializer
from apps.inventory.services import adjust_stock
from shared.authentication import CsrfProtectedMixin
from shared.security import get_client_ip


class AdminStockAdjustView(CsrfProtectedMixin, APIView):
    def post(self, request, variant_id):
        actor = require_inventory_adjust(request.user)
        serializer = StockAdjustmentSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        return Response(
            adjust_stock(
                variant_id=variant_id,
                delta=data["delta"],
                reason=data["reason"],
                note=data.get("note"),
                actor=actor,
                ip=get_client_ip(request),
            )
        )


class AdminInventoryMovementsView(APIView):
    def get(self, request):
        require_permission(request.user, "inventory:read")
        try:
            limit = min(100, max(1, int(request.query_params.get("limit", "50"))))
        except ValueError:
            limit = 50
        q = request.query_params.get("q")
        return Response(
            {
                "movements": list_stock_movements(q=q, limit=limit),
                "active_reservations": list_active_reservations(limit=limit),
            }
        )
