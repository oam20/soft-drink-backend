from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.payments.policies import require_refund_permission
from apps.payments.serializers import (
    AdminRefundSerializer,
    PaymentVerifySerializer,
    TestPaymentSimulateSerializer,
)
from apps.payments.services import (
    admin_issue_refund,
    process_razorpay_webhook,
    simulate_test_payment,
    verify_payment_callback,
)
from shared.authentication import CsrfProtectedMixin
from shared.security import get_client_ip


class PaymentVerifyView(CsrfProtectedMixin, APIView):
    def post(self, request):
        serializer = PaymentVerifySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        return Response(
            verify_payment_callback(
                razorpay_order_id=data["razorpay_order_id"],
                razorpay_payment_id=data["razorpay_payment_id"],
                razorpay_signature=data["razorpay_signature"],
            )
        )


class TestPaymentSimulateView(CsrfProtectedMixin, APIView):
    def post(self, request):
        serializer = TestPaymentSimulateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        return Response(
            simulate_test_payment(order_no=data["order_no"], outcome=data["outcome"])
        )


class RazorpayWebhookView(APIView):
    authentication_classes = []

    def post(self, request):
        signature = request.headers.get("X-Razorpay-Signature")
        event_id = request.headers.get("X-Razorpay-Event-Id")
        return Response(
            process_razorpay_webhook(
                raw_body=request.body,
                signature=signature,
                event_id_header=event_id,
            )
        )


class AdminRefundView(CsrfProtectedMixin, APIView):
    def post(self, request, order_no: str):
        actor = require_refund_permission(request.user)
        serializer = AdminRefundSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        return Response(
            admin_issue_refund(
                order_no=order_no,
                amount_paise=data["amount_paise"],
                reason=data["reason"],
                actor=actor,
                ip=get_client_ip(request),
            ),
            status=status.HTTP_202_ACCEPTED,
        )
