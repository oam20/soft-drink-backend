import hashlib
import hmac
import httpx
from app.core.config import Settings
from app.core.problems import ProblemException


def is_mock_razorpay(settings: Settings) -> bool:
    key = (settings.RAZORPAY_KEY_ID or "").strip()
    return not key or key.startswith("rzp_test_placeholder")


def create_razorpay_order(
    *,
    amount_paise: int,
    receipt: str,
    settings: Settings,
) -> str:
    """Create a Razorpay order via REST API (or deterministic mock order in placeholder mode)."""
    if is_mock_razorpay(settings):
        return f"order_mock_{receipt.replace('-', '_')}"

    resp = httpx.post(
        "https://api.razorpay.com/v1/orders",
        auth=(settings.RAZORPAY_KEY_ID, settings.RAZORPAY_KEY_SECRET),
        json={
            "amount": amount_paise,
            "currency": "INR",
            "receipt": receipt,
            "payment_capture": 1,
        },
        timeout=10.0,
    )
    if resp.status_code not in (200, 201):
        raise ProblemException(
            status_code=502,
            code="payment_gateway_error",
            title="Payment gateway error",
            detail="Unable to create payment order with Razorpay. Please retry shortly.",
        )
    return resp.json()["id"]


def verify_checkout_signature(
    *,
    razorpay_order_id: str,
    razorpay_payment_id: str,
    razorpay_signature: str,
    settings: Settings,
) -> bool:
    payload = f"{razorpay_order_id}|{razorpay_payment_id}".encode("utf-8")
    secret = settings.RAZORPAY_KEY_SECRET.encode("utf-8")
    expected = hmac.new(secret, payload, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, razorpay_signature)


def compute_webhook_signature(raw_body: bytes, webhook_secret: str) -> str:
    return hmac.new(
        webhook_secret.encode("utf-8"), raw_body, hashlib.sha256
    ).hexdigest()


def verify_webhook_signature(
    *, raw_body: bytes, signature: str | None, webhook_secret: str
) -> bool:
    if not signature:
        return False
    expected = compute_webhook_signature(raw_body, webhook_secret)
    return hmac.compare_digest(expected, signature)
