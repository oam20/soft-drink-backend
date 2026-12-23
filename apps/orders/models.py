import uuid

from django.conf import settings
from django.db import models


class Order(models.Model):
    STATUS_PENDING = "pending_payment"
    STATUS_FAILED = "payment_failed"
    STATUS_PAID = "paid"
    STATUS_PROCESSING = "processing"
    STATUS_SHIPPED = "shipped"
    STATUS_OFD = "out_for_delivery"
    STATUS_DELIVERED = "delivered"
    STATUS_CANCELLED = "cancelled"
    STATUS_REFUNDED = "refunded"

    STATUS_CHOICES = [
        (STATUS_PENDING, "Pending Payment"),
        (STATUS_FAILED, "Payment Failed"),
        (STATUS_PAID, "Paid"),
        (STATUS_PROCESSING, "Processing"),
        (STATUS_SHIPPED, "Shipped"),
        (STATUS_OFD, "Out for Delivery"),
        (STATUS_DELIVERED, "Delivered"),
        (STATUS_CANCELLED, "Cancelled"),
        (STATUS_REFUNDED, "Refunded"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    order_no = models.CharField(max_length=40, unique=True, db_index=True)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="orders",
    )
    guest_email = models.EmailField(max_length=320, null=True, blank=True)
    guest_phone = models.CharField(max_length=20, null=True, blank=True)
    status = models.CharField(max_length=32, choices=STATUS_CHOICES, default=STATUS_PENDING, db_index=True)
    payment_status = models.CharField(max_length=32, default="pending")
    currency = models.CharField(max_length=3, default="INR")
    subtotal_paise = models.IntegerField()
    discount_paise = models.IntegerField(default=0)
    shipping_paise = models.IntegerField(default=0)
    tax_total_paise = models.IntegerField(default=0)
    total_paise = models.IntegerField()
    shipping_address = models.JSONField()
    place_of_supply_state = models.CharField(max_length=2)
    seller_state_code = models.CharField(max_length=2)
    seller_gstin = models.CharField(max_length=20)
    seller_fssai = models.CharField(max_length=20)
    customer_note = models.TextField(null=True, blank=True)
    idempotency_key = models.CharField(max_length=120, null=True, blank=True, unique=True)
    placed_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-placed_at"]


class OrderItem(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="items")
    variant = models.ForeignKey(
        "catalog.ProductVariant", on_delete=models.PROTECT, related_name="order_items"
    )
    sku = models.CharField(max_length=64)
    product_name = models.CharField(max_length=160)
    variant_label = models.CharField(max_length=120)
    hsn_code = models.CharField(max_length=16)
    qty = models.IntegerField()
    unit_price_paise = models.IntegerField()
    line_gross_paise = models.IntegerField()
    gst_rate_bps = models.IntegerField()
    taxable_value_paise = models.IntegerField()
    cgst_paise = models.IntegerField(default=0)
    sgst_paise = models.IntegerField(default=0)
    igst_paise = models.IntegerField(default=0)
    cess_paise = models.IntegerField(default=0)


class OrderEvent(models.Model):
    id = models.BigAutoField(primary_key=True)
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="events")
    status = models.CharField(max_length=32, null=True, blank=True)
    event_type = models.CharField(max_length=64)
    note = models.TextField(null=True, blank=True)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "id"]


class ReturnRequest(models.Model):
    STATUS_REQUESTED = "requested"
    STATUS_APPROVED = "approved"
    STATUS_REJECTED = "rejected"
    STATUS_REFUNDED = "refunded"

    STATUS_CHOICES = [
        (STATUS_REQUESTED, "Requested"),
        (STATUS_APPROVED, "Approved"),
        (STATUS_REJECTED, "Rejected"),
        (STATUS_REFUNDED, "Refunded"),
    ]

    REASON_DAMAGED = "damaged_bottle"
    REASON_WRONG = "wrong_item"
    REASON_MISSING = "missing_item"
    REASON_QUALITY = "quality_issue"
    REASON_OTHER = "other"

    REASON_CHOICES = [
        (REASON_DAMAGED, "Damaged bottle / seal"),
        (REASON_WRONG, "Wrong flavour or pack"),
        (REASON_MISSING, "Missing item"),
        (REASON_QUALITY, "Quality issue"),
        (REASON_OTHER, "Other"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="return_requests")
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="return_requests",
    )
    reason_code = models.CharField(max_length=40, choices=REASON_CHOICES)
    reason_note = models.TextField(null=True, blank=True)
    requested_amount_paise = models.IntegerField()
    status = models.CharField(
        max_length=24, choices=STATUS_CHOICES, default=STATUS_REQUESTED, db_index=True
    )
    resolution_note = models.TextField(null=True, blank=True)
    restock = models.BooleanField(default=False)
    refund = models.ForeignKey(
        "payments.Refund",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="return_requests",
    )
    resolved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="resolved_return_requests",
    )
    resolved_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
