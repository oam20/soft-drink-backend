import uuid

from django.db import models


class Product(models.Model):
    STATUS_DRAFT = "draft"
    STATUS_ACTIVE = "active"
    STATUS_ARCHIVED = "archived"
    STATUS_CHOICES = [
        (STATUS_DRAFT, "Draft"),
        (STATUS_ACTIVE, "Active"),
        (STATUS_ARCHIVED, "Archived"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    slug = models.CharField(max_length=120, unique=True, db_index=True)
    name = models.CharField(max_length=160)
    tagline = models.CharField(max_length=240, null=True, blank=True)
    description = models.TextField(null=True, blank=True)
    ingredients = models.TextField(null=True, blank=True)
    nutrition = models.JSONField(null=True, blank=True)
    hsn_code = models.CharField(max_length=16)
    gst_rate_bps = models.IntegerField(default=1800)
    cess_rate_bps = models.IntegerField(default=0)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=STATUS_DRAFT, db_index=True)
    theme_color = models.CharField(max_length=20, null=True, blank=True)
    sort_order = models.IntegerField(default=0)
    seo_title = models.CharField(max_length=180, null=True, blank=True)
    seo_description = models.CharField(max_length=400, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["sort_order", "created_at"]


class ProductVariant(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="variants")
    sku = models.CharField(max_length=64, unique=True, db_index=True)
    label = models.CharField(max_length=120)
    size_ml = models.IntegerField()
    pack_qty = models.IntegerField(default=1)
    mrp_paise = models.IntegerField()
    price_paise = models.IntegerField()
    stock_on_hand = models.IntegerField(default=0)
    low_stock_threshold = models.IntegerField(default=10)
    weight_g = models.IntegerField(null=True, blank=True)
    barcode = models.CharField(max_length=64, null=True, blank=True)
    is_active = models.BooleanField(default=True)
    sort_order = models.IntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["sort_order", "created_at"]


class Media(models.Model):
    KIND_IMAGE = "image"
    KIND_VIDEO = "video"
    KIND_CHOICES = [(KIND_IMAGE, "Image"), (KIND_VIDEO, "Video")]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    product = models.ForeignKey(
        Product, on_delete=models.CASCADE, null=True, blank=True, related_name="media"
    )
    variant = models.ForeignKey(
        ProductVariant, on_delete=models.CASCADE, null=True, blank=True, related_name="media"
    )
    kind = models.CharField(max_length=20, choices=KIND_CHOICES, default=KIND_IMAGE)
    url = models.TextField()
    alt = models.TextField(null=True, blank=True)
    width = models.IntegerField(null=True, blank=True)
    height = models.IntegerField(null=True, blank=True)
    sort_order = models.IntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["sort_order", "created_at"]


class Pincode(models.Model):
    pincode = models.CharField(max_length=6, primary_key=True)
    city = models.CharField(max_length=100)
    district = models.CharField(max_length=100, null=True, blank=True)
    state = models.CharField(max_length=100)
    state_code = models.CharField(max_length=2)
    lat = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    lng = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    is_serviceable = models.BooleanField(default=True)
    delivery_days_min = models.IntegerField(null=True, blank=True)
    delivery_days_max = models.IntegerField(null=True, blank=True)
    shipping_zone = models.CharField(max_length=60, null=True, blank=True)


class Store(models.Model):
    TYPE_CHOICES = [
        ("shop", "Shop"),
        ("restaurant", "Restaurant"),
        ("cafe", "Cafe"),
        ("flagship", "Flagship"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=160)
    store_type = models.CharField(max_length=32, choices=TYPE_CHOICES, default="shop")
    address = models.TextField()
    city = models.CharField(max_length=100, db_index=True)
    state = models.CharField(max_length=100)
    pincode = models.CharField(max_length=6, db_index=True)
    latitude = models.DecimalField(max_digits=9, decimal_places=6)
    longitude = models.DecimalField(max_digits=9, decimal_places=6)
    phone = models.CharField(max_length=20, null=True, blank=True)
    hours = models.CharField(max_length=240, null=True, blank=True)
    directions_url = models.TextField(null=True, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)


class TopicRoute(models.Model):
    topic = models.CharField(max_length=60, primary_key=True)
    recipient_email = models.EmailField(max_length=320)
    is_active = models.BooleanField(default=True)


class ContactMessage(models.Model):
    TOPIC_CHOICES = [
        ("general", "General"),
        ("order_support", "Order Support"),
        ("partnerships", "Partnerships"),
        ("press", "Press"),
        ("careers", "Careers"),
    ]
    STATUS_CHOICES = [
        ("new", "New"),
        ("in_progress", "In Progress"),
        ("closed", "Closed"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=120)
    email = models.EmailField(max_length=320)
    phone = models.CharField(max_length=20, null=True, blank=True)
    topic = models.CharField(max_length=40, choices=TOPIC_CHOICES, default="general")
    message = models.TextField()
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="new")
    source_ip = models.CharField(max_length=64, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
