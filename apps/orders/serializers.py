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
    restock = serializers.BooleanField(required=False, default=True)


class OrderReturnRequestSerializer(serializers.Serializer):
    reason_code = serializers.ChoiceField(
        choices=[
            "damaged_bottle",
            "wrong_item",
            "missing_item",
            "quality_issue",
            "other",
        ]
    )
    reason_note = serializers.CharField(
        max_length=500, required=False, allow_null=True, allow_blank=True
    )
    requested_amount_paise = serializers.IntegerField(min_value=1, required=False, allow_null=True)


class AdminReturnResolveSerializer(serializers.Serializer):
    action = serializers.ChoiceField(choices=["approve_and_refund", "reject"])
    resolution_note = serializers.CharField(
        max_length=500, required=False, allow_null=True, allow_blank=True
    )
    restock = serializers.BooleanField(required=False, default=False)
    amount_paise = serializers.IntegerField(min_value=1, required=False, allow_null=True)
