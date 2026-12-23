from django.conf import settings
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.cart.selectors import serialize_cart
from apps.cart.serializers import (
    CartAddBatchSerializer,
    CartAddItemSerializer,
    CartUpdateQtySerializer,
)
from apps.cart.services import (
    add_item,
    add_items,
    remove_item,
    resolve_cart,
    update_item_qty,
)
from shared.authentication import CsrfProtectedMixin
from shared.security import set_cart_cookie


class CartView(APIView):
    def get(self, request):
        raw_cart = request.COOKIES.get(settings.CART_COOKIE_NAME)
        cart, new_token = resolve_cart(
            user=request.user, raw_cart_token=raw_cart, create_if_missing=False
        )
        resp = Response(serialize_cart(cart=cart))
        set_cart_cookie(resp, raw_token=new_token)
        return resp


class CartItemsView(CsrfProtectedMixin, APIView):
    def post(self, request):
        is_batch = isinstance(request.data, dict) and "items" in request.data
        raw_cart = request.COOKIES.get(settings.CART_COOKIE_NAME)

        if is_batch:
            serializer = CartAddBatchSerializer(data=request.data)
            serializer.is_valid(raise_exception=True)
            cart, new_token = resolve_cart(
                user=request.user, raw_cart_token=raw_cart, create_if_missing=True
            )
            payload = add_items(cart=cart, entries=serializer.validated_data["items"])
        else:
            serializer = CartAddItemSerializer(data=request.data)
            serializer.is_valid(raise_exception=True)
            data = serializer.validated_data
            cart, new_token = resolve_cart(
                user=request.user, raw_cart_token=raw_cart, create_if_missing=True
            )
            payload = add_item(
                cart=cart,
                variant_id=data.get("variant_id"),
                sku=data.get("sku"),
                qty=data["qty"],
            )
        resp = Response(payload)
        set_cart_cookie(resp, raw_token=new_token)
        return resp


class CartItemDetailView(CsrfProtectedMixin, APIView):
    def patch(self, request, item_id):
        serializer = CartUpdateQtySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        raw_cart = request.COOKIES.get(settings.CART_COOKIE_NAME)
        cart, _ = resolve_cart(
            user=request.user, raw_cart_token=raw_cart, create_if_missing=True
        )
        return Response(
            update_item_qty(cart=cart, item_id=item_id, qty=serializer.validated_data["qty"])
        )

    def delete(self, request, item_id):
        raw_cart = request.COOKIES.get(settings.CART_COOKIE_NAME)
        cart, _ = resolve_cart(
            user=request.user, raw_cart_token=raw_cart, create_if_missing=True
        )
        return Response(remove_item(cart=cart, item_id=item_id))
