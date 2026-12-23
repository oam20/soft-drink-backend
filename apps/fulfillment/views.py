from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.fulfillment.policies import require_fulfillment_write
from apps.fulfillment.serializers import ShipmentInputSerializer
from apps.fulfillment.services import admin_create_shipment
from shared.authentication import CsrfProtectedMixin
from shared.security import get_client_ip


class AdminShipmentCreateView(CsrfProtectedMixin, APIView):
    def post(self, request, order_no: str):
        actor = require_fulfillment_write(request.user)
        serializer = ShipmentInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        return Response(
            admin_create_shipment(
                order_no=order_no,
                data=serializer.validated_data,
                actor=actor,
                ip=get_client_ip(request),
            ),
            status=status.HTTP_201_CREATED,
        )
