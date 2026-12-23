from rest_framework import serializers


class PaymentVerifySerializer(serializers.Serializer):
    razorpay_order_id = serializers.CharField(min_length=4, max_length=120)
    razorpay_payment_id = serializers.CharField(min_length=4, max_length=120)
    razorpay_signature = serializers.CharField(min_length=10, max_length=200)


class TestPaymentSimulateSerializer(serializers.Serializer):
    order_no = serializers.CharField(min_length=6, max_length=40)
    outcome = serializers.ChoiceField(choices=["captured", "failed"], default="captured")


class AdminRefundSerializer(serializers.Serializer):
    amount_paise = serializers.IntegerField(min_value=100)
    reason = serializers.CharField(min_length=3, max_length=300)
