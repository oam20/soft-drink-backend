from rest_framework import serializers


class MediaInputSerializer(serializers.Serializer):
    kind = serializers.ChoiceField(choices=["image", "video"], default="image")
    url = serializers.CharField(min_length=4, max_length=1000)
    alt = serializers.CharField(max_length=250, required=False, allow_null=True, allow_blank=True)


class ProductInputSerializer(serializers.Serializer):
    slug = serializers.RegexField(r"^[a-z0-9]+(-[a-z0-9]+)*$")
    name = serializers.CharField(min_length=2, max_length=160)
    tagline = serializers.CharField(max_length=240, required=False, allow_null=True, allow_blank=True)
    description = serializers.CharField(max_length=4000, required=False, allow_null=True, allow_blank=True)
    ingredients = serializers.CharField(max_length=2000, required=False, allow_null=True, allow_blank=True)
    nutrition = serializers.DictField(required=False, allow_null=True)
    hsn_code = serializers.RegexField(r"^[0-9]{4,8}$")
    gst_rate_bps = serializers.IntegerField(min_value=0, max_value=10000)
    cess_rate_bps = serializers.IntegerField(min_value=0, max_value=10000, default=0)
    status = serializers.ChoiceField(choices=["draft", "active", "archived"], default="draft")
    theme_color = serializers.CharField(max_length=20, required=False, allow_null=True, allow_blank=True)
    sort_order = serializers.IntegerField(default=0)
    seo_title = serializers.CharField(max_length=180, required=False, allow_null=True, allow_blank=True)
    seo_description = serializers.CharField(max_length=400, required=False, allow_null=True, allow_blank=True)
    media = MediaInputSerializer(many=True, required=False, default=list)


class VariantInputSerializer(serializers.Serializer):
    sku = serializers.CharField(min_length=2, max_length=64)
    label = serializers.CharField(min_length=2, max_length=120)
    size_ml = serializers.IntegerField(min_value=1)
    pack_qty = serializers.IntegerField(min_value=1, default=1)
    mrp_paise = serializers.IntegerField(min_value=1)
    price_paise = serializers.IntegerField(min_value=1)
    stock_on_hand = serializers.IntegerField(min_value=0, default=0)
    low_stock_threshold = serializers.IntegerField(min_value=0, default=10)
    weight_g = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    barcode = serializers.CharField(max_length=64, required=False, allow_null=True, allow_blank=True)
    is_active = serializers.BooleanField(default=True)
    sort_order = serializers.IntegerField(default=0)

    def validate(self, attrs):
        if attrs["price_paise"] > attrs["mrp_paise"]:
            raise serializers.ValidationError({"price_paise": "Selling price cannot exceed MRP."})
        return attrs


class StoreInputSerializer(serializers.Serializer):
    name = serializers.CharField(min_length=2, max_length=160)
    store_type = serializers.ChoiceField(choices=["shop", "restaurant", "cafe", "flagship"], default="shop")
    address = serializers.CharField(min_length=5, max_length=500)
    city = serializers.CharField(min_length=2, max_length=100)
    state = serializers.CharField(min_length=2, max_length=100)
    pincode = serializers.RegexField(r"^[1-9][0-9]{5}$")
    latitude = serializers.DecimalField(max_digits=9, decimal_places=6, min_value=-90, max_value=90)
    longitude = serializers.DecimalField(max_digits=9, decimal_places=6, min_value=-180, max_value=180)
    phone = serializers.CharField(max_length=20, required=False, allow_null=True, allow_blank=True)
    hours = serializers.CharField(max_length=240, required=False, allow_null=True, allow_blank=True)
    directions_url = serializers.CharField(max_length=1000, required=False, allow_null=True, allow_blank=True)
    is_active = serializers.BooleanField(default=True)


class ContactMessageInputSerializer(serializers.Serializer):
    name = serializers.CharField(min_length=2, max_length=120)
    email = serializers.EmailField()
    phone = serializers.RegexField(
        r"^[6-9][0-9]{9}$", required=False, allow_null=True, allow_blank=True
    )
    topic = serializers.ChoiceField(
        choices=["general", "order_support", "partnerships", "press", "careers"],
        default="general",
    )
    message = serializers.CharField(min_length=5, max_length=2000)
    website = serializers.CharField(max_length=200, required=False, allow_null=True, allow_blank=True)


class ContactStatusUpdateSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=["new", "in_progress", "closed"])
