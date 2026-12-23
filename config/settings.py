import os
from datetime import timedelta
from pathlib import Path
from urllib.parse import unquote, urlparse

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def _env_bool(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _parse_database(url: str) -> dict:
    clean = (url or "").strip()
    if not clean or clean.startswith("sqlite"):
        path = clean.replace("sqlite:///", "", 1) if clean.startswith("sqlite:///") else str(BASE_DIR / "db.sqlite3")
        return {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": path,
        }

    # Normalize SQLAlchemy prefixes (postgresql+psycopg:// -> postgresql://)
    clean = clean.replace("postgresql+psycopg://", "postgresql://", 1)
    if clean.startswith("postgres://"):
        clean = clean.replace("postgres://", "postgresql://", 1)

    parsed = urlparse(clean)
    options: dict = {}
    if parsed.query:
        for pair in parsed.query.split("&"):
            if "=" in pair:
                k, v = pair.split("=", 1)
                if k == "sslmode":
                    options["sslmode"] = v

    port = str(parsed.port or 5432)
    # Disable psycopg3 automatic prepared statements when using PgBouncer / Supabase Transaction Pooler (port 6543)
    if port == "6543":
        options.setdefault("prepare_threshold", None)

    default_conn_max_age = "0" if port == "5432" else "60"

    return {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": unquote(parsed.path.lstrip("/") or "postgres"),
        "USER": unquote(parsed.username or ""),
        "PASSWORD": unquote(parsed.password or ""),
        "HOST": parsed.hostname or "localhost",
        "PORT": port,
        "CONN_MAX_AGE": int(os.getenv("DB_CONN_MAX_AGE", default_conn_max_age)),
        "DISABLE_SERVER_SIDE_CURSORS": True,
        "OPTIONS": options,
    }


APP_ENV = os.getenv("APP_ENV", "development").strip()
APP_NAME = os.getenv("APP_NAME", "SOLARA Soft-Drink Platform API").strip()
API_PREFIX = os.getenv("API_PREFIX", "/api/v1").strip().strip("/")
SECRET_KEY = os.getenv("SECRET_KEY", "dev-insecure-django-secret-change-in-production")
DEBUG = APP_ENV != "production"

ALLOWED_HOSTS = [
    h.strip()
    for h in os.getenv("ALLOWED_HOSTS", "localhost,127.0.0.1,testserver,[::1]").split(",")
    if h.strip()
]

INSTALLED_APPS = [
    "daphne",
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "corsheaders",
    "rest_framework",
    "drf_spectacular",
    "channels",
    # Modular monolith domain apps
    "apps.customauth",
    "apps.authorization",
    "apps.customers",
    "apps.catalog",
    "apps.pricing",
    "apps.inventory",
    "apps.cart",
    "apps.checkout",
    "apps.payments",
    "apps.orders",
    "apps.fulfillment",
    "apps.notifications",
]

MIDDLEWARE = [
    "corsheaders.middleware.CorsMiddleware",
    "shared.middleware.RequestIdMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"
APPEND_SLASH = False

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

DATABASES = {
    "default": _parse_database(os.getenv("DATABASE_URL", "")),
}

# Custom User model owned by `customauth` domain
AUTH_USER_MODEL = "customauth.User"

# Argon2id primary password hashing
PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.Argon2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
]

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True
STATIC_URL = "static/"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# CORS & Cookie Configuration
CORS_ALLOWED_ORIGINS = [
    o.strip()
    for o in os.getenv(
        "CORS_ORIGINS",
        "http://localhost:3001,http://127.0.0.1:3001,http://localhost:3000,http://127.0.0.1:3000,https://soft-drink.onrender.com",
    ).split(",")
    if o.strip()
]
CORS_ALLOW_CREDENTIALS = True
CORS_ALLOW_HEADERS = [
    "accept",
    "accept-encoding",
    "authorization",
    "content-type",
    "dnt",
    "origin",
    "user-agent",
    "x-csrftoken",
    "x-csrf-token",
    "idempotency-key",
    "x-request-id",
]

SESSION_COOKIE_NAME = os.getenv("SESSION_COOKIE_NAME", "sid")
CART_COOKIE_NAME = os.getenv("CART_COOKIE_NAME", "solara_cart")
CSRF_COOKIE_NAME = os.getenv("CSRF_COOKIE_NAME", "solara_csrf")
COOKIE_SECURE = _env_bool("COOKIE_SECURE", False)
COOKIE_SAMESITE = os.getenv("COOKIE_SAMESITE", "Lax").capitalize()
COOKIE_DOMAIN = os.getenv("COOKIE_DOMAIN", "").strip() or None
SESSION_TTL_DAYS = int(os.getenv("SESSION_TTL_DAYS", "14"))
SESSION_ABS_TTL_DAYS = int(os.getenv("SESSION_ABS_TTL_DAYS", "60"))

# Cache & Channels (Redis in staging/prod; local memory fallback for zero-cost local dev)
REDIS_URL = os.getenv("REDIS_URL", "").strip()
if REDIS_URL:
    CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.redis.RedisCache",
            "LOCATION": REDIS_URL,
        }
    }
    CHANNEL_LAYERS = {
        "default": {
            "BACKEND": "channels_redis.core.RedisChannelLayer",
            "CONFIG": {"hosts": [REDIS_URL]},
        }
    }
else:
    CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            "LOCATION": "solara-local-cache",
        }
    }
    CHANNEL_LAYERS = {
        "default": {
            "BACKEND": "channels.layers.InMemoryChannelLayer",
        }
    }

# Celery Configuration (falls back to synchronous eager execution without Redis)
CELERY_BROKER_URL = os.getenv("CELERY_BROKER_URL", REDIS_URL or "memory://")
CELERY_RESULT_BACKEND = os.getenv("CELERY_RESULT_BACKEND", REDIS_URL or "cache+memory://")
CELERY_TASK_ALWAYS_EAGER = _env_bool("CELERY_TASK_ALWAYS_EAGER", not bool(REDIS_URL))
CELERY_TASK_EAGER_PROPAGATES = True
CELERY_TIMEZONE = "UTC"
CELERY_BEAT_SCHEDULE = {
    "expire-stale-stock-reservations": {
        "task": "apps.inventory.tasks.expire_stale_reservations_task",
        "schedule": timedelta(minutes=5),
    },
}

# Django REST Framework
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "shared.authentication.CookieSessionAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": [
        "rest_framework.permissions.AllowAny",
    ],
    "EXCEPTION_HANDLER": "shared.exceptions.custom_exception_handler",
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "UNAUTHENTICATED_USER": None,
}

SPECTACULAR_SETTINGS = {
    "TITLE": APP_NAME,
    "DESCRIPTION": "Modular Monolith REST API for SOLARA Soft-Drink Storefront & Operations.",
    "VERSION": "1.0.0",
    "SERVE_INCLUDE_SCHEMA": False,
}

# Brand, Commerce, Supabase Storage & Razorpay
BRAND_NAME = os.getenv("BRAND_NAME", "SOLARA")
ASSET_BASE_URL = os.getenv(
    "ASSET_BASE_URL",
    "https://ntezwobrqzxivwyrufof.supabase.co/storage/v1/object/public/brand",
).rstrip("/")
SUPABASE_URL = os.getenv("SUPABASE_URL", "https://ntezwobrqzxivwyrufof.supabase.co").rstrip("/")
SUPABASE_SERVICE_ROLE_KEY = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "")
SUPABASE_PRODUCTS_BUCKET = os.getenv("SUPABASE_PRODUCTS_BUCKET", "products")
PRODUCT_ASSET_BASE_URL = (
    os.getenv("PRODUCT_ASSET_BASE_URL", "").strip().rstrip("/")
    or f"{SUPABASE_URL}/storage/v1/object/public/{SUPABASE_PRODUCTS_BUCKET}"
)

SELLER_STATE_CODE = os.getenv("SELLER_STATE_CODE", "27")
SELLER_GSTIN = os.getenv("SELLER_GSTIN", "27AABCS0000A1Z5")
SELLER_FSSAI = os.getenv("SELLER_FSSAI", "10026022000001")

SHIPPING_FLAT_FEE_PAISE = int(os.getenv("SHIPPING_FLAT_FEE_PAISE", "4900"))
SHIPPING_FREE_OVER_PAISE = int(os.getenv("SHIPPING_FREE_OVER_PAISE", "49900"))
RESERVATION_TTL_MINUTES = int(os.getenv("RESERVATION_TTL_MINUTES", "15"))

RAZORPAY_KEY_ID = os.getenv("RAZORPAY_KEY_ID", "rzp_test_placeholder")
RAZORPAY_KEY_SECRET = os.getenv("RAZORPAY_KEY_SECRET", "rzp_test_secret_placeholder")
RAZORPAY_WEBHOOK_SECRET = os.getenv("RAZORPAY_WEBHOOK_SECRET", "rzp_webhook_secret_placeholder")
