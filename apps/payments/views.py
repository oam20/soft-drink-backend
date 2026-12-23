from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.authorization.policies import require_permission
from apps.payments.models import Payment, Refund, WebhookEvent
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


class AdminPaymentLogsView(APIView):
    def get(self, request):
        require_permission(request.user, "logs:read")
        payments = [
            {
                "id": str(p.id),
                "order_no": p.order.order_no,
                "provider": p.provider,
                "provider_order_id": p.provider_order_id,
                "provider_payment_id": p.provider_payment_id,
                "method": p.method,
                "amount_paise": p.amount_paise,
                "status": p.status,
                "created_at": p.created_at.isoformat(),
            }
            for p in Payment.objects.select_related("order").order_by("-created_at")[:40]
        ]
        refunds = [
            {
                "id": str(r.id),
                "order_no": r.order.order_no,
                "provider_refund_id": r.provider_refund_id,
                "amount_paise": r.amount_paise,
                "reason": r.reason,
                "status": r.status,
                "created_at": r.created_at.isoformat(),
            }
            for r in Refund.objects.select_related("order").order_by("-created_at")[:40]
        ]
        webhooks = [
            {
                "id": str(w.id),
                "provider": w.provider,
                "event_id": w.event_id,
                "event_type": w.event_type,
                "processed_at": w.processed_at.isoformat() if w.processed_at else None,
                "created_at": w.created_at.isoformat(),
            }
            for w in WebhookEvent.objects.order_by("-created_at")[:40]
        ]
        return Response(
            {
                "payments": payments,
                "refunds": refunds,
                "webhooks": webhooks,
            }
        )
