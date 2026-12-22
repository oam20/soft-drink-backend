from rest_framework import serializers


class ShipmentInputSerializer(serializers.Serializer):
    carrier = serializers.CharField(min_length=2, max_length=80)
    awb = serializers.CharField(max_length=80, required=False, allow_null=True, allow_blank=True)
    tracking_url = serializers.CharField(max_length=500, required=False, allow_null=True, allow_blank=True)
