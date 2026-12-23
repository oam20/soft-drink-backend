import hashlib
import hmac
import secrets

import httpx
from django.conf import settings

from shared.exceptions import DomainError


def is_mock_razorpay() -> bool:
    key = (settings.RAZORPAY_KEY_ID or "").strip()
    return not key or key.startswith("rzp_test_placeholder")


def create_razorpay_order(*, amount_paise: int, receipt: str) -> str:
    if is_mock_razorpay():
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
        raise DomainError(
            status_code=502,
            code="PAYMENT_GATEWAY_ERROR",
            message="Unable to create payment order with Razorpay. Please retry shortly.",
        )
    return resp.json()["id"]


def create_razorpay_refund(
    *, provider_payment_id: str, amount_paise: int, reason: str | None = None
) -> str:
    if is_mock_razorpay():
        return f"rfnd_mock_{secrets.token_hex(4)}"

    resp = httpx.post(
        f"https://api.razorpay.com/v1/payments/{provider_payment_id}/refund",
        auth=(settings.RAZORPAY_KEY_ID, settings.RAZORPAY_KEY_SECRET),
        json={
            "amount": amount_paise,
            "notes": {"reason": (reason or "Admin refund")[:200]},
        },
        timeout=10.0,
    )
    if resp.status_code not in (200, 201):
        raise DomainError(
            status_code=502,
            code="REFUND_GATEWAY_ERROR",
            message="Razorpay rejected the refund request. Please check payment status and retry.",
        )
    return resp.json()["id"]


def verify_checkout_signature(
    *,
    razorpay_order_id: str,
    razorpay_payment_id: str,
    razorpay_signature: str,
) -> bool:
    payload = f"{razorpay_order_id}|{razorpay_payment_id}".encode("utf-8")
    secret = settings.RAZORPAY_KEY_SECRET.encode("utf-8")
    expected = hmac.new(secret, payload, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, razorpay_signature)


def compute_webhook_signature(raw_body: bytes, webhook_secret: str) -> str:
    return hmac.new(webhook_secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()


def verify_webhook_signature(*, raw_body: bytes, signature: str | None) -> bool:
    if not signature:
        return False
    expected = compute_webhook_signature(raw_body, settings.RAZORPAY_WEBHOOK_SECRET)
    return hmac.compare_digest(expected, signature)
