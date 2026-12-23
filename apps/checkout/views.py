from django.conf import settings
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.cart.services import resolve_cart
from apps.checkout.serializers import CheckoutRequestSerializer
from apps.checkout.services import build_checkout_quote, create_checkout
from apps.customauth.policies import require_authenticated
from shared.authentication import CsrfProtectedMixin
from shared.rate_limit import rate_limiter
from shared.security import get_client_ip


class CheckoutView(CsrfProtectedMixin, APIView):
    def post(self, request):
        user = require_authenticated(request.user)
        ip = get_client_ip(request)
        rate_limiter.check(f"checkout:{ip}", limit=25, window_seconds=300)

        serializer = CheckoutRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        raw_cart = request.COOKIES.get(settings.CART_COOKIE_NAME)
        cart, _ = resolve_cart(
            user=user, raw_cart_token=raw_cart, create_if_missing=False
        )
        idempotency_key = request.headers.get("Idempotency-Key")
        payload = create_checkout(
            cart=cart,
            user=user,
            data=serializer.validated_data,
            idempotency_key=idempotency_key,
        )
        return Response(payload, status=status.HTTP_201_CREATED)


class CheckoutQuoteView(CsrfProtectedMixin, APIView):
    def post(self, request):
        user = require_authenticated(request.user)
        ip = get_client_ip(request)
        rate_limiter.check(f"quote:{ip}", limit=40, window_seconds=300)

        serializer = CheckoutRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        raw_cart = request.COOKIES.get(settings.CART_COOKIE_NAME)
        cart, _ = resolve_cart(
            user=user, raw_cart_token=raw_cart, create_if_missing=False
        )
        return Response(
            build_checkout_quote(
                cart=cart,
                shipping_address=serializer.validated_data["shipping_address"],
            )
        )
