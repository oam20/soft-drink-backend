import uuid

from django.conf import settings
from django.db import models


class StockReservation(models.Model):
    STATUS_ACTIVE = "active"
    STATUS_COMMITTED = "committed"
    STATUS_RELEASED = "released"
    STATUS_EXPIRED = "expired"
    STATUS_CHOICES = [
        (STATUS_ACTIVE, "Active"),
        (STATUS_COMMITTED, "Committed"),
        (STATUS_RELEASED, "Released"),
        (STATUS_EXPIRED, "Expired"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    order_id = models.UUIDField(db_index=True)
    variant = models.ForeignKey(
        "catalog.ProductVariant", on_delete=models.PROTECT, related_name="reservations"
    )
    qty = models.IntegerField()
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=STATUS_ACTIVE, db_index=True)
    expires_at = models.DateTimeField(db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)


class StockMovement(models.Model):
    REASON_CHOICES = [
        ("initial", "Initial"),
        ("purchase", "Purchase"),
        ("sale", "Sale"),
        ("return", "Return"),
        ("damage", "Damage"),
        ("adjustment", "Adjustment"),
    ]

    id = models.BigAutoField(primary_key=True)
    variant = models.ForeignKey(
        "catalog.ProductVariant", on_delete=models.PROTECT, related_name="stock_movements"
    )
    delta = models.IntegerField()
    balance_after = models.IntegerField()
    reason = models.CharField(max_length=32, choices=REASON_CHOICES)
    reference_type = models.CharField(max_length=40, null=True, blank=True)
    reference_id = models.CharField(max_length=80, null=True, blank=True)
    note = models.TextField(null=True, blank=True)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
