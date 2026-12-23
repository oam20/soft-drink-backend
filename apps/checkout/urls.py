from apps.checkout.views import CheckoutQuoteView, CheckoutView
from shared.urls import flex_path

urlpatterns = [
    flex_path("", CheckoutView.as_view(), name="checkout-create"),
    flex_path("quote", CheckoutQuoteView.as_view(), name="checkout-quote"),
]
