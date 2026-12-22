import uuid

from django.db import models


class Payment(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    order = models.ForeignKey("orders.Order", on_delete=models.CASCADE, related_name="payments")
    provider = models.CharField(max_length=32, default="razorpay")
    provider_order_id = models.CharField(max_length=80, unique=True)
    provider_payment_id = models.CharField(max_length=80, null=True, blank=True, unique=True)
    method = models.CharField(max_length=40, null=True, blank=True)
    amount_paise = models.IntegerField()
    currency = models.CharField(max_length=3, default="INR")
    status = models.CharField(max_length=32, default="created")
    raw_payload = models.JSONField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)


class Refund(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    order = models.ForeignKey("orders.Order", on_delete=models.CASCADE, related_name="refunds")
    payment = models.ForeignKey(Payment, on_delete=models.CASCADE, related_name="refunds")
    provider_refund_id = models.CharField(max_length=80, null=True, blank=True)
    amount_paise = models.IntegerField()
    reason = models.TextField(null=True, blank=True)
    status = models.CharField(max_length=32, default="processed")
    created_by = models.UUIDField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)


class WebhookEvent(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    provider = models.CharField(max_length=32, default="razorpay")
    event_id = models.CharField(max_length=120, unique=True)
    event_type = models.CharField(max_length=80)
    payload = models.JSONField()
    processed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
