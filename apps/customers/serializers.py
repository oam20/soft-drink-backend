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


class AdminStoreSettingsSerializer(serializers.Serializer):
    shipping_flat_fee_paise = serializers.IntegerField(min_value=0, required=False)
    shipping_free_over_paise = serializers.IntegerField(min_value=0, required=False)
    stock_low_threshold = serializers.IntegerField(min_value=0, max_value=1000, required=False)
    reservation_ttl_minutes = serializers.IntegerField(min_value=1, max_value=120, required=False)
    seller_state_code = serializers.RegexField(r"^[0-9]{2}$", required=False)
    seller_gstin = serializers.CharField(min_length=5, max_length=32, required=False)
    seller_fssai = serializers.CharField(min_length=5, max_length=32, required=False)
