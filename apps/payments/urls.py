from apps.payments.views import PaymentVerifyView, TestPaymentSimulateView
from shared.urls import flex_path

urlpatterns = [
    flex_path("verify", PaymentVerifyView.as_view(), name="payments-verify"),
    flex_path("test-complete", TestPaymentSimulateView.as_view(), name="payments-test-complete"),
]
