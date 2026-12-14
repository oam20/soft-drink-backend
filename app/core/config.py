from functools import lru_cache
from typing import Literal
from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    APP_ENV: str = "development"
    APP_NAME: str = "SOLARA Soft-Drink API"
    API_PREFIX: str = "/api/v1"

    DATABASE_URL: str = "sqlite:///./softdrink_dev.db"

    SECRET_KEY: str = "dev-insecure-secret-change-in-production"
    COOKIE_SECURE: bool = False
    COOKIE_SAMESITE: Literal["lax", "strict", "none"] = "lax"
    COOKIE_DOMAIN: str | None = None
    SESSION_COOKIE_NAME: str = "sid"
    CART_COOKIE_NAME: str = "cart_sid"
    CSRF_COOKIE_NAME: str = "csrf_token"
    SESSION_TTL_DAYS: int = 14
    SESSION_ABS_TTL_DAYS: int = 60

    CORS_ORIGINS: str = "http://localhost:3000,https://soft-drink.onrender.com"

    BRAND_NAME: str = "SOLARA"
    ASSET_BASE_URL: str = (
        "https://ntezwobrqzxivwyrufof.supabase.co/storage/v1/object/public/brand"
    )
    SUPABASE_URL: str = "https://ntezwobrqzxivwyrufof.supabase.co"
    SUPABASE_SERVICE_ROLE_KEY: str = ""
    SUPABASE_PRODUCTS_BUCKET: str = "products"
    PRODUCT_ASSET_BASE_URL: str = ""
    SELLER_STATE_CODE: str = "27"

    @property
    def product_asset_base_url(self) -> str:
        if self.PRODUCT_ASSET_BASE_URL.strip():
            return self.PRODUCT_ASSET_BASE_URL.rstrip("/")
        return f"{self.SUPABASE_URL.rstrip('/')}/storage/v1/object/public/{self.SUPABASE_PRODUCTS_BUCKET}"
    SELLER_GSTIN: str = "27AABCS0000A1Z5"
    SELLER_FSSAI: str = "10026022000001"

    # Commerce, Shipping & Razorpay (Test Mode Defaults)
    SHIPPING_FLAT_FEE_PAISE: int = 4900
    SHIPPING_FREE_OVER_PAISE: int = 49900
    RESERVATION_TTL_MINUTES: int = 15
    RAZORPAY_KEY_ID: str = "rzp_test_placeholder"
    RAZORPAY_KEY_SECRET: str = "rzp_test_secret_placeholder"
    RAZORPAY_WEBHOOK_SECRET: str = "rzp_webhook_secret_placeholder"

    @field_validator("DATABASE_URL", mode="before")
    @classmethod
    def normalize_database_url(cls, v: str) -> str:
        url = (v or "").strip()
        if url.startswith("postgres://"):
            return url.replace("postgres://", "postgresql+psycopg://", 1)
        if url.startswith("postgresql://") and "+psycopg" not in url:
            return url.replace("postgresql://", "postgresql+psycopg://", 1)
        return url

    @field_validator("COOKIE_DOMAIN", mode="before")
    @classmethod
    def empty_cookie_domain_to_none(cls, v: str | None) -> str | None:
        if v is None or not str(v).strip():
            return None
        return str(v).strip()

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.CORS_ORIGINS.split(",") if o.strip()]

    @property
    def is_postgres(self) -> bool:
        return self.DATABASE_URL.startswith("postgresql")


@lru_cache
def get_settings() -> Settings:
    return Settings()
