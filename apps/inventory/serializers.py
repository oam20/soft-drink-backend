from rest_framework import serializers


class StockAdjustmentSerializer(serializers.Serializer):
    delta = serializers.IntegerField()
    reason = serializers.ChoiceField(choices=["purchase", "adjustment", "return", "damage"])
    note = serializers.CharField(max_length=400, required=False, allow_null=True, allow_blank=True)
