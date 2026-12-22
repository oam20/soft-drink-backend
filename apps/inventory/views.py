from rest_framework.response import Response
from rest_framework.views import APIView

from apps.inventory.policies import require_inventory_adjust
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
