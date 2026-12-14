"""Supabase Storage helper for product images stored in a dedicated bucket."""
import re
import httpx
from app.core.config import Settings
from app.core.problems import ProblemException

ALLOWED_IMAGE_TYPES: dict[str, str] = {
    "image/jpeg": "jpg",
    "image/jpg": "jpg",
    "image/png": "png",
    "image/webp": "webp",
    "image/svg+xml": "svg",
}

MAX_PRODUCT_IMAGE_BYTES = 5 * 1024 * 1024  # 5 MB


def slugify_product_name(name: str) -> str:
    """Convert product name into a clean, predictable filename stem."""
    cleaned = re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-")
    return cleaned or "product"


def build_product_image_object_name(
    *,
    product_name: str,
    content_type: str,
    gallery_index: int | None = None,
) -> str:
    """Build object key inside the dedicated products bucket matching product name."""
    normalized_type = content_type.split(";")[0].strip().lower()
    ext = ALLOWED_IMAGE_TYPES.get(normalized_type)
    if not ext:
        raise ProblemException(
            status_code=415,
            code="unsupported_media_type",
            title="Unsupported image format",
            detail="Allowed formats: PNG, JPEG, WebP, or SVG.",
        )

    stem = slugify_product_name(product_name)
    if gallery_index is not None and gallery_index > 1:
        return f"{stem}-{gallery_index}.{ext}"
    return f"{stem}.{ext}"


def _supabase_headers(service_role_key: str, *, content_type: str | None = None) -> dict[str, str]:
    headers = {
        "Authorization": f"Bearer {service_role_key}",
        "apikey": service_role_key,
    }
    if content_type:
        headers["Content-Type"] = content_type
    return headers


def _ensure_public_bucket(
    *,
    client: httpx.Client,
    supabase_url: str,
    bucket: str,
    service_role_key: str,
) -> None:
    """Create the public products bucket in Supabase Storage if it does not exist yet."""
    res = client.post(
        f"{supabase_url}/storage/v1/bucket",
        headers=_supabase_headers(service_role_key, content_type="application/json"),
        json={"id": bucket, "name": bucket, "public": True},
    )
    if res.status_code not in (200, 201, 409):
        raise ProblemException(
            status_code=502,
            code="storage_bucket_error",
            title="Unable to initialize Supabase products bucket",
            detail=res.text[:300] or f"Supabase returned HTTP {res.status_code}.",
        )


def upload_product_image_to_supabase(
    *,
    file_bytes: bytes,
    content_type: str,
    product_name: str,
    gallery_index: int | None = None,
    settings: Settings,
) -> tuple[str, str]:
    """Upload image bytes to Supabase Storage `products` bucket named after the product.

    Returns (object_name, public_url).
    """
    if not file_bytes:
        raise ProblemException(
            status_code=400,
            code="empty_file",
            title="Empty image file",
            detail="Please select a non-empty image file to upload.",
        )
    if len(file_bytes) > MAX_PRODUCT_IMAGE_BYTES:
        raise ProblemException(
            status_code=413,
            code="file_too_large",
            title="Image exceeds 5 MB limit",
            detail="Please upload an image smaller than 5 MB.",
        )

    service_key = settings.SUPABASE_SERVICE_ROLE_KEY.strip()
    supabase_url = settings.SUPABASE_URL.strip().rstrip("/")
    bucket = settings.SUPABASE_PRODUCTS_BUCKET.strip() or "products"
    if not service_key or not supabase_url:
        raise ProblemException(
            status_code=503,
            code="storage_not_configured",
            title="Supabase Storage upload not configured",
            detail=(
                "Set SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY in backend .env "
                f"to upload product images to the '{bucket}' bucket."
            ),
        )

    object_name = build_product_image_object_name(
        product_name=product_name,
        content_type=content_type,
        gallery_index=gallery_index,
    )
    normalized_type = content_type.split(";")[0].strip().lower()
    upload_url = f"{supabase_url}/storage/v1/object/{bucket}/{object_name}"
    headers = {
        **_supabase_headers(service_key, content_type=normalized_type),
        "x-upsert": "true",
        "cache-control": "3600",
    }

    try:
        with httpx.Client(timeout=20.0) as client:
            res = client.post(upload_url, headers=headers, content=file_bytes)
            if res.status_code in (400, 404) and "bucket" in res.text.lower():
                _ensure_public_bucket(
                    client=client,
                    supabase_url=supabase_url,
                    bucket=bucket,
                    service_role_key=service_key,
                )
                res = client.post(upload_url, headers=headers, content=file_bytes)
    except httpx.HTTPError as exc:
        raise ProblemException(
            status_code=502,
            code="storage_network_error",
            title="Supabase Storage upload failed",
            detail=f"Network error contacting Supabase Storage: {exc}",
        ) from exc

    if res.status_code not in (200, 201):
        raise ProblemException(
            status_code=502,
            code="storage_upload_failed",
            title="Supabase Storage rejected upload",
            detail=res.text[:300] or f"Supabase returned HTTP {res.status_code}.",
        )

    public_url = f"{settings.product_asset_base_url}/{object_name}"
    return object_name, public_url


def delete_product_image_from_supabase(*, url: str, settings: Settings) -> None:
    """Best-effort removal of an object from the `products` bucket when deleted in admin."""
    service_key = settings.SUPABASE_SERVICE_ROLE_KEY.strip()
    supabase_url = settings.SUPABASE_URL.strip().rstrip("/")
    bucket = settings.SUPABASE_PRODUCTS_BUCKET.strip() or "products"
    prefix = f"{settings.product_asset_base_url}/"
    if not service_key or not supabase_url or not url.startswith(prefix):
        return

    object_name = url[len(prefix) :].split("?")[0].lstrip("/")
    if not object_name:
        return

    try:
        with httpx.Client(timeout=10.0) as client:
            client.delete(
                f"{supabase_url}/storage/v1/object/{bucket}/{object_name}",
                headers=_supabase_headers(service_key),
            )
    except httpx.HTTPError:
        # Storage cleanup should never block DB media deletion
        return
