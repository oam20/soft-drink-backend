from rest_framework import serializers


class ProfileUpdateSerializer(serializers.Serializer):
    full_name = serializers.CharField(min_length=2, max_length=100, required=False)
    phone = serializers.RegexField(
        r"^[6-9][0-9]{9}$", required=False, allow_null=True, allow_blank=True
    )


class AddressInputSerializer(serializers.Serializer):
    label = serializers.CharField(max_length=30, required=False, allow_null=True, allow_blank=True)
    full_name = serializers.CharField(min_length=2, max_length=100)
    phone = serializers.RegexField(r"^[6-9][0-9]{9}$")
    line1 = serializers.CharField(min_length=3, max_length=200)
    line2 = serializers.CharField(max_length=200, required=False, allow_null=True, allow_blank=True)
    landmark = serializers.CharField(max_length=100, required=False, allow_null=True, allow_blank=True)
    city = serializers.CharField(min_length=2, max_length=100)
    state = serializers.CharField(min_length=2, max_length=100)
    state_code = serializers.RegexField(r"^[0-9]{2}$")
    pincode = serializers.RegexField(r"^[1-9][0-9]{5}$")
    is_default = serializers.BooleanField(required=False, default=False)
