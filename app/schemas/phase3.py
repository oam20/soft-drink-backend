import re
from datetime import datetime
from typing import Any, Literal
from uuid import UUID
from pydantic import BaseModel, ConfigDict, EmailStr, Field, model_validator

PHONE_RE = re.compile(r"^[6-9][0-9]{9}$")
PINCODE_RE = re.compile(r"^[1-9][0-9]{5}$")
SLUG_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
HSN_RE = re.compile(r"^[0-9]{4,8}$")


class PageMeta(BaseModel):
    page: int
    page_size: int
    total: int


# ---------- Auth & Account ----------


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=10, max_length=128)
    full_name: str = Field(min_length=2, max_length=100)
    phone: str | None = Field(default=None, pattern=r"^[6-9][0-9]{9}$")


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class OtpRequest(BaseModel):
    email: EmailStr


class OtpVerifyRequest(BaseModel):
    email: EmailStr
    code: str = Field(pattern=r"^[0-9]{6}$")


class ForgotPasswordRequest(BaseModel):
    email: EmailStr


class ResetPasswordRequest(BaseModel):
    token: str = Field(min_length=16, max_length=256)
    new_password: str = Field(min_length=10, max_length=128)


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    email: EmailStr
    full_name: str
    phone: str | None = None
    role: Literal["consumer", "retailer", "distributor", "admin"]
    b2b_status: Literal["none", "pending", "approved", "rejected"]
    business_name: str | None = None
    gstin: str | None = None
    email_verified: bool = False


class ProfileUpdate(BaseModel):
    full_name: str | None = Field(default=None, min_length=2, max_length=100)
    phone: str | None = Field(default=None, pattern=r"^[6-9][0-9]{9}$")


class AddressInput(BaseModel):
    label: str | None = Field(default=None, max_length=30)
    full_name: str = Field(min_length=2, max_length=100)
    phone: str = Field(pattern=r"^[6-9][0-9]{9}$")
    line1: str = Field(min_length=3, max_length=200)
    line2: str | None = Field(default=None, max_length=200)
    landmark: str | None = Field(default=None, max_length=100)
    city: str = Field(min_length=2, max_length=100)
    state: str = Field(min_length=2, max_length=100)
    state_code: str = Field(pattern=r"^[0-9]{2}$")
    pincode: str = Field(pattern=r"^[1-9][0-9]{5}$")
    is_default: bool = False


class AddressOut(AddressInput):
    model_config = ConfigDict(from_attributes=True)
    id: UUID


# ---------- Catalog ----------


class PriceTierOut(BaseModel):
    min_qty: int = Field(ge=1)
    price_paise: int = Field(ge=1)
    includes_tax: bool = True


class MediaOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    kind: Literal["image", "video"]
    url: str
    alt: str | None = None
    width: int | None = None
    height: int | None = None


class VariantOut(BaseModel):
    id: UUID
    sku: str
    label: str
    size_ml: int
    pack_qty: int
    mrp_paise: int
    price_paise: int
    stock_state: Literal["in_stock", "low_stock", "out_of_stock"]
    available_qty: int | None = None
    stock_on_hand: int | None = None
    weight_g: int | None = None
    is_active: bool = True
    tiers: list[PriceTierOut] = Field(default_factory=list)


class ProductOut(BaseModel):
    id: UUID
    slug: str
    name: str
    tagline: str | None = None
    description: str | None = None
    ingredients: str | None = None
    nutrition: dict[str, Any] | None = None
    hsn_code: str
    gst_rate_bps: int
    status: Literal["draft", "active", "archived"]
    theme_color: str | None = None
    media: list[MediaOut] = Field(default_factory=list)
    variants: list[VariantOut] = Field(default_factory=list)
    seo: dict[str, str | None] = Field(default_factory=dict)


class ProductListOut(BaseModel):
    data: list[ProductOut]
    meta: PageMeta


class PincodeInfoOut(BaseModel):
    pincode: str
    city: str
    state: str
    state_code: str
    serviceable: bool
    delivery_days_min: int | None = None
    delivery_days_max: int | None = None


# ---------- Admin ----------


class PriceTierInput(BaseModel):
    role: Literal["retailer", "distributor"]
    min_qty: int = Field(ge=1)
    price_paise: int = Field(gt=0)
    includes_tax: bool = True


class MediaInput(BaseModel):
    kind: Literal["image", "video"] = "image"
    url: str = Field(min_length=4, max_length=1000)
    alt: str | None = Field(default=None, max_length=250)


class ProductInput(BaseModel):
    slug: str = Field(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$")
    name: str = Field(min_length=2, max_length=160)
    tagline: str | None = Field(default=None, max_length=240)
    description: str | None = Field(default=None, max_length=4000)
    ingredients: str | None = Field(default=None, max_length=2000)
    nutrition: dict[str, Any] | None = None
    hsn_code: str = Field(pattern=r"^[0-9]{4,8}$")
    gst_rate_bps: int = Field(ge=0, le=10000)
    cess_rate_bps: int = Field(default=0, ge=0, le=10000)
    status: Literal["draft", "active", "archived"] = "draft"
    theme_color: str | None = Field(default=None, max_length=20)
    sort_order: int = 0
    seo_title: str | None = Field(default=None, max_length=180)
    seo_description: str | None = Field(default=None, max_length=400)
    media: list[MediaInput] = Field(default_factory=list)


class VariantInput(BaseModel):
    sku: str = Field(min_length=2, max_length=64)
    label: str = Field(min_length=2, max_length=120)
    size_ml: int = Field(gt=0)
    pack_qty: int = Field(default=1, gt=0)
    mrp_paise: int = Field(gt=0)
    price_paise: int = Field(gt=0)
    stock_on_hand: int = Field(default=0, ge=0)
    low_stock_threshold: int = Field(default=10, ge=0)
    weight_g: int | None = Field(default=None, gt=0)
    barcode: str | None = Field(default=None, max_length=64)
    is_active: bool = True
    sort_order: int = 0
    tiers: list[PriceTierInput] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_price_not_above_mrp(self):
        if self.price_paise > self.mrp_paise:
            raise ValueError("price_paise cannot exceed mrp_paise")
        return self


class StockAdjustmentInput(BaseModel):
    delta: int
    reason: Literal["initial", "purchase", "sale", "adjustment", "return", "damage"]
    note: str | None = Field(default=None, max_length=300)

    @model_validator(mode="after")
    def validate_nonzero(self):
        if self.delta == 0:
            raise ValueError("delta cannot be zero")
        return self


class StockAdjustmentOut(BaseModel):
    variant_id: UUID
    sku: str
    stock_on_hand: int


class DashboardSummaryOut(BaseModel):
    active_products: int
    total_variants: int
    low_stock_variants: int
    out_of_stock_variants: int
    registered_users: int
    serviceable_pincodes: int


class AuditLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    actor_id: UUID | None = None
    action: str
    entity_type: str
    entity_id: str
    before: dict[str, Any] | None = None
    after: dict[str, Any] | None = None
    created_at: datetime
