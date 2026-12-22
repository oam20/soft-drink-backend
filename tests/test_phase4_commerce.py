import json
import uuid
from datetime import timedelta
from sqlalchemy import select
from app.core.config import get_settings
from app.services.payment_service import compute_webhook_signature
from app.services.pricing_service import compute_line_tax_inclusive, compute_shipping_paise
from app.services.maintenance_service import expire_stock_reservations
from app.models import StockReservation
from app.core.security import utc_now


def _csrf(client) -> str:
    return client.get("/api/v1/auth/csrf").json()["csrf_token"]


def test_gst_inclusive_math_and_shipping_rules():
    settings = get_settings()
    # Intra-state (MH 27 -> 27): ₹110.00 (11000 paise) at 18% GST
    # tax = round_half_up(11000 * 1800 / 11800) = 1678
    intra = compute_line_tax_inclusive(
        line_gross_paise=11000,
        gst_rate_bps=1800,
        place_of_supply_state="27",
        seller_state_code="27",
    )
    assert intra.tax_paise == 1678
    assert intra.cgst_paise + intra.sgst_paise == 1678
    assert intra.igst_paise == 0
    assert intra.taxable_value_paise + intra.tax_paise == 11000

    # Inter-state (Karnataka 29 != 27)
    inter = compute_line_tax_inclusive(
        line_gross_paise=11000,
        gst_rate_bps=1800,
        place_of_supply_state="29",
        seller_state_code="27",
    )
    assert inter.igst_paise == 1678
    assert inter.cgst_paise == 0 and inter.sgst_paise == 0

    assert compute_shipping_paise(subtotal_paise=30000, settings=settings) == (4900, 19900)
    assert compute_shipping_paise(subtotal_paise=50000, settings=settings) == (0, 0)


def test_guest_cart_merge_checkout_webhook_and_tracking(client):
    csrf = _csrf(client)

    # 1. Guest adds Citrus Spark 6-pack by SKU to cart (₹315 -> ₹49 shipping)
    added = client.post(
        "/api/v1/cart/items",
        headers={"X-CSRF-Token": csrf},
        json={"sku": "SOL-CIT-250-06", "qty": 1},
    )
    assert added.status_code == 200
    assert added.json()["summary"]["subtotal_paise"] == 31500
    assert added.json()["summary"]["shipping_paise"] == 4900
    assert added.json()["summary"]["total_paise"] == 36400

    # 2. Login as consumer -> guest cart merges automatically
    login = client.post(
        "/api/v1/auth/login",
        headers={"X-CSRF-Token": csrf},
        json={"email": "consumer@solara.example", "password": "ConsumerSolara#2026!"},
    )
    assert login.status_code == 200
    cart = client.get("/api/v1/cart").json()
    assert len(cart["items"]) == 1
    assert cart["summary"]["total_paise"] == 36400

    # 3. Price-changed tamper protection -> 409
    bad_checkout = client.post(
        "/api/v1/checkout",
        headers={"X-CSRF-Token": csrf, "Idempotency-Key": str(uuid.uuid4())},
        json={
            "contact": {"email": "consumer@solara.example", "phone": "9820044556"},
            "shipping_address": {
                "full_name": "Aarav Mehta",
                "phone": "9820044556",
                "line1": "101 Bandra West",
                "city": "Mumbai",
                "state": "Maharashtra",
                "state_code": "27",
                "pincode": "400051",
            },
            "expected_total_paise": 100,
        },
    )
    assert bad_checkout.status_code == 409
    assert bad_checkout.json()["code"] == "price_changed"

    # 4. Valid checkout with Idempotency-Key
    idem_key = str(uuid.uuid4())
    checkout_payload = {
        "contact": {"email": "consumer@solara.example", "phone": "9820044556"},
        "shipping_address": {
            "full_name": "Aarav Mehta",
            "phone": "9820044556",
            "line1": "101 Bandra West",
            "city": "Mumbai",
            "state": "Maharashtra",
            "state_code": "27",
            "pincode": "400051",
        },
        "expected_total_paise": 36400,
    }
    co1 = client.post(
        "/api/v1/checkout",
        headers={"X-CSRF-Token": csrf, "Idempotency-Key": idem_key},
        json=checkout_payload,
    )
    assert co1.status_code == 201
    order_no = co1.json()["order_no"]
    rzp_order_id = co1.json()["razorpay_order_id"]

    # Idempotent replay returns same order_no without creating duplicate
    co2 = client.post(
        "/api/v1/checkout",
        headers={"X-CSRF-Token": csrf, "Idempotency-Key": idem_key},
        json=checkout_payload,
    )
    assert co2.status_code == 201
    assert co2.json()["order_no"] == order_no

    # 5. Authoritative Razorpay Webhook marks order paid & commits stock
    settings = get_settings()
    webhook_body = json.dumps(
        {
            "event": "payment.captured",
            "payload": {
                "payment": {
                    "entity": {
                        "id": "pay_test_999001",
                        "order_id": rzp_order_id,
                        "amount": 36400,
                        "method": "upi",
                    }
                }
            },
        }
    ).encode("utf-8")
    sig = compute_webhook_signature(webhook_body, settings.RAZORPAY_WEBHOOK_SECRET)

    wh1 = client.post(
        "/api/v1/webhooks/razorpay",
        content=webhook_body,
        headers={
            "Content-Type": "application/json",
            "X-Razorpay-Signature": sig,
            "X-Razorpay-Event-Id": "evt_1001",
        },
    )
    assert wh1.status_code == 200
    assert wh1.json()["status"] == "processed"

    # Replaying same webhook is idempotent
    wh2 = client.post(
        "/api/v1/webhooks/razorpay",
        content=webhook_body,
        headers={
            "Content-Type": "application/json",
            "X-Razorpay-Signature": sig,
            "X-Razorpay-Event-Id": "evt_1001",
        },
    )
    assert wh2.status_code == 200
    assert wh2.json()["status"] == "already_processed"

    # Invoice available & order marked paid
    detail = client.get(f"/api/v1/orders/{order_no}").json()
    assert detail["status"] == "paid"
    assert detail["invoice_available"] is True
    inv = client.get(f"/api/v1/orders/{order_no}/invoice")
    assert inv.status_code == 200
    assert inv.json()["invoice_no"].startswith("INV-")

    # 6. Admin ships order, guest tracks order
    client.post(
        "/api/v1/auth/login",
        headers={"X-CSRF-Token": csrf},
        json={"email": "admin@solara.example", "password": "AdminSolara#2026!"},
    )
    ship = client.post(
        f"/api/v1/admin/orders/{order_no}/shipments",
        headers={"X-CSRF-Token": csrf},
        json={"carrier": "BlueDart Cold", "awb": "BD123456789"},
    )
    assert ship.status_code == 201
    assert ship.json()["awb"] == "BD123456789"

    # Guest tracking succeeds with matching phone & fails on wrong contact
    client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": csrf})
    tracked = client.post(
        "/api/v1/orders/track",
        headers={"X-CSRF-Token": csrf},
        json={"order_no": order_no, "contact": "9820044556"},
    )
    assert tracked.status_code == 200
    assert tracked.json()["status"] == "shipped"
    assert tracked.json()["shipments"][0]["awb"] == "BD123456789"

    wrong_track = client.post(
        "/api/v1/orders/track",
        headers={"X-CSRF-Token": csrf},
        json={"order_no": order_no, "contact": "wrong@example.com"},
    )
    assert wrong_track.status_code == 404


def test_checkout_quote_is_authoritative_and_validates_delivery(client):
    csrf = _csrf(client)
    added = client.post(
        "/api/v1/cart/items",
        headers={"X-CSRF-Token": csrf},
        json={"sku": "SOL-CIT-250-01", "qty": 1},
    )
    assert added.status_code == 200

    payload = {
        "contact": {"email": "guest@example.com", "phone": "9820011223"},
        "shipping_address": {
            "full_name": "Guest Buyer",
            "phone": "9820011223",
            "line1": "1 Test Street",
            "city": "Mumbai",
            "state": "Maharashtra",
            "state_code": "27",
            "pincode": "400051",
        },
    }
    quote = client.post("/api/v1/checkout/quote", headers={"X-CSRF-Token": csrf}, json=payload)
    assert quote.status_code == 200
    assert quote.json()["subtotal_paise"] == 5500
    assert quote.json()["shipping_paise"] == 4900
    assert quote.json()["total_paise"] == 10400
    assert quote.json()["tax_included_paise"] > 0
    assert quote.json()["quote_expires_at"]

    payload["shipping_address"]["pincode"] = "999999"
    unavailable = client.post(
        "/api/v1/checkout/quote", headers={"X-CSRF-Token": csrf}, json=payload
    )
    assert unavailable.status_code == 409
    assert unavailable.json()["code"] == "pincode_not_serviceable"


def test_expire_stock_reservations(test_db_engine):
    _engine, TestingSessionLocal = test_db_engine
    with TestingSessionLocal() as db:
        variant_id = db.scalar(select(StockReservation.variant_id))
        if variant_id is None:
            from app.models import ProductVariant

            variant_id = db.scalar(select(ProductVariant.id))
        reservation = StockReservation(
            order_id=uuid.uuid4(),
            variant_id=variant_id,
            qty=1,
            status="active",
            expires_at=utc_now() - timedelta(minutes=1),
        )
        db.add(reservation)
        db.commit()
        assert expire_stock_reservations(db) == 1
        db.refresh(reservation)
        assert reservation.status == "expired"
