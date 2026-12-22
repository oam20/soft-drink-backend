from rest_framework import serializers


class GuestOrderTrackSerializer(serializers.Serializer):
    order_no = serializers.CharField(min_length=6, max_length=40)
    contact = serializers.CharField(min_length=4, max_length=160)


class AdminOrderStatusSerializer(serializers.Serializer):
    to_status = serializers.ChoiceField(
        choices=[
            "processing",
            "shipped",
            "out_for_delivery",
            "delivered",
            "cancelled",
            "refunded",
        ]
    )
    note = serializers.CharField(max_length=400, required=False, allow_null=True, allow_blank=True)
