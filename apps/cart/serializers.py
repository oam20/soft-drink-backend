from rest_framework import serializers


class CartAddItemSerializer(serializers.Serializer):
    variant_id = serializers.UUIDField(required=False, allow_null=True)
    sku = serializers.CharField(max_length=64, required=False, allow_null=True, allow_blank=True)
    qty = serializers.IntegerField(min_value=1, max_value=999, default=1)


class CartAddBatchSerializer(serializers.Serializer):
    items = CartAddItemSerializer(many=True, min_length=1, max_length=20)


class CartUpdateQtySerializer(serializers.Serializer):
    qty = serializers.IntegerField(min_value=0, max_value=999)
