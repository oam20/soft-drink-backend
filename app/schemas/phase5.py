from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID
from pydantic import BaseModel, ConfigDict, EmailStr, Field


StoreType = Literal["shop", "restaurant", "cafe", "flagship"]
ContactTopic = Literal["general", "order_support", "partnerships", "press", "careers"]
ContactStatus = Literal["new", "in_progress", "closed"]


class StoreInput(BaseModel):
    name: str = Field(min_length=2, max_length=160)
    store_type: StoreType = "shop"
    address: str = Field(min_length=5, max_length=500)
    city: str = Field(min_length=2, max_length=100)
    state: str = Field(min_length=2, max_length=100)
    pincode: str = Field(pattern=r"^[1-9][0-9]{5}$")
    latitude: Decimal = Field(ge=-90, le=90)
    longitude: Decimal = Field(ge=-180, le=180)
    phone: str | None = Field(default=None, max_length=20)
    hours: str | None = Field(default=None, max_length=240)
    directions_url: str | None = Field(default=None, max_length=1000)
    is_active: bool = True


class StoreOut(StoreInput):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    distance_km: float | None = None


class ContactMessageInput(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    email: EmailStr
    phone: str | None = Field(default=None, pattern=r"^[6-9][0-9]{9}$")
    topic: ContactTopic = "general"
    message: str = Field(min_length=5, max_length=2000)
    website: str | None = Field(default=None, max_length=200)


class ContactMessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    name: str
    email: EmailStr
    phone: str | None = None
    topic: str
    message: str
    status: ContactStatus
    created_at: datetime
    updated_at: datetime


class ContactStatusUpdate(BaseModel):
    status: ContactStatus
