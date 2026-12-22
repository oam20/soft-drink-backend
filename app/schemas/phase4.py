from datetime import datetime
from typing import Literal
from uuid import UUID
from pydantic import BaseModel, ConfigDict, EmailStr, Field
from .phase3 import AddressInput, PageMeta

OrderStatus = Literal[
    "pending_payment",
    "paid",
    "processing",
    "shipped",
    "out_for_delivery",
    "delivered",
    "cancelled",
    "payment_failed",
    "refunded",
]
PaymentStatus = Literal[
    "unpaid",
    "pending",
    "paid",
    "failed",
    "partially_refunded",
    "refunded",
]
ShipmentStatus = Literal[
    "created",
    "picked_up",
    "in_transit",
    "out_for_delivery",
    "delivered",
    "rto",
    "lost",
]


# ---------- Cart ----------


class CartAddItemRequest(BaseModel):
    variant_id: UUID | None = None
    sku: str | None = Field(default=None, max_length=64)
    qty: int = Field(ge=1, le=999)


class CartUpdateQtyRequest(BaseModel):
    qty: int = Field(ge=1, le=999)


class CartLineOut(BaseModel):
    id: UUID
    variant_id: UUID
    sku: str
    product_slug: str
    product_name: str
    variant_label: str
    image_url: str | None = None
    qty: int
    unit_price_paise: int
    line_total_paise: int
    max_qty: int


class PricingSummaryOut(BaseModel):
    subtotal_paise: int
    discount_paise: int
    shipping_paise: int
    tax_included_paise: int
    total_paise: int
    free_shipping_remaining_paise: int | None = None


class CartOut(BaseModel):
    id: UUID | None = None
    items: list[CartLineOut]
    summary: PricingSummaryOut
    warnings: list[str] = Field(default_factory=list)


# ---------- Checkout & Payments ----------


class CheckoutContact(BaseModel):
    email: EmailStr
    phone: str = Field(pattern=r"^[6-9][0-9]{9}$")


class CheckoutRequest(BaseModel):
    contact: CheckoutContact
    shipping_address: AddressInput
    billing_address: AddressInput | None = None
    coupon_code: str | None = None
    customer_note: str | None = Field(default=None, max_length=500)
    expected_total_paise: int | None = Field(default=None, ge=0)


class CheckoutPrefill(BaseModel):
    name: str
    email: EmailStr
    contact: str


class CheckoutResponse(BaseModel):
    order_no: str
    razorpay_order_id: str
    razorpay_key_id: str
    amount_paise: int
    currency: str = "INR"
    reservation_expires_at: datetime
    is_mock_mode: bool = False
    prefill: CheckoutPrefill


class CheckoutQuoteResponse(BaseModel):
    subtotal_paise: int
    discount_paise: int
    shipping_paise: int
    tax_included_paise: int
    total_paise: int
    currency: str = "INR"
    quote_expires_at: datetime


class PaymentVerifyRequest(BaseModel):
    razorpay_order_id: str
    razorpay_payment_id: str
    razorpay_signature: str


class PaymentVerifyResponse(BaseModel):
    order_no: str
    status: OrderStatus
    payment_status: PaymentStatus


class TestPaymentSimulateRequest(BaseModel):
    order_no: str
    outcome: Literal["captured", "failed"] = "captured"


# ---------- Orders & Tracking ----------


class OrderItemOut(BaseModel):
    sku: str
    product_name: str
    variant_label: str
    hsn_code: str
    qty: int
    unit_price_paise: int
    line_gross_paise: int
    gst_rate_bps: int
    taxable_value_paise: int
    cgst_paise: int
    sgst_paise: int
    igst_paise: int


class OrderEventOut(BaseModel):
    status: OrderStatus | None = None
    event_type: str
    note: str | None = None
    at: datetime


class ShipmentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    carrier: str
    awb: str | None = None
    tracking_url: str | None = None
    status: ShipmentStatus
    shipped_at: datetime | None = None
    delivered_at: datetime | None = None


class ShipmentInput(BaseModel):
    carrier: str = Field(min_length=2, max_length=60)
    awb: str | None = Field(default=None, max_length=60)
    tracking_url: str | None = Field(default=None, max_length=500)


class OrderSummaryOut(BaseModel):
    order_no: str
    status: OrderStatus
    payment_status: PaymentStatus
    total_paise: int
    item_count: int
    placed_at: datetime


class OrderOut(OrderSummaryOut):
    contact_email: EmailStr
    contact_phone: str
    shipping_address: AddressInput
    place_of_supply_state: str
    seller_state_code: str
    seller_gstin: str
    seller_fssai: str
    summary: PricingSummaryOut
    items: list[OrderItemOut]
    timeline: list[OrderEventOut]
    shipments: list[ShipmentOut]
    invoice_no: str | None = None
    invoice_available: bool = False


class OrderListOut(BaseModel):
    data: list[OrderSummaryOut]
    meta: PageMeta


class GuestOrderTrackRequest(BaseModel):
    order_no: str = Field(min_length=4, max_length=40)
    contact: str = Field(min_length=3, max_length=320)


class AdminOrderStatusUpdate(BaseModel):
    to_status: OrderStatus
    note: str | None = Field(default=None, max_length=500)


class AdminRefundRequest(BaseModel):
    amount_paise: int = Field(ge=1)
    reason: str = Field(min_length=2, max_length=300)


class RefundOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    amount_paise: int
    status: Literal["pending", "processed", "failed"]
    reason: str | None = None


class InvoiceDataOut(BaseModel):
    invoice_no: str
    order_no: str
    issued_at: datetime
    seller_name: str
    seller_gstin: str
    seller_fssai: str
    seller_state_code: str
    buyer_name: str
    buyer_email: EmailStr
    buyer_phone: str
    place_of_supply_state: str
    shipping_address: AddressInput
    items: list[OrderItemOut]
    summary: PricingSummaryOut
