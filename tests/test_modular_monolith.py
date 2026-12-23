import hashlib
import hmac
import json

import pytest
from channels.testing import WebsocketCommunicator
from django.conf import settings
from django.utils import timezone

from apps.inventory.models import StockReservation
from apps.inventory.tasks import expire_stale_reservations_task
from apps.orders.models import Order
from config.asgi import application


def _csrf(api_client) -> str:
    res = api_client.get("/api/v1/auth/csrf")
    assert res.status_code == 200
    return res.json()["csrf_token"]


def _login(api_client, csrf: str, email: str, password: str) -> None:
    res = api_client.post(
        "/api/v1/auth/login",
        {"email": email, "password": password},
        format="json",
        HTTP_X_CSRF_TOKEN=csrf,
    )
    assert res.status_code == 200


def test_health_readiness_and_openapi_schema(api_client):
    assert api_client.get("/api/v1/healthz").json() == {"status": "ok"}
    assert api_client.get("/api/v1/readyz").json() == {"status": "ready"}
    schema = api_client.get("/api/v1/schema/")
    assert schema.status_code == 200


def test_policy_based_authz_capabilities_and_fail_closed_rbac(api_client):
    # Guest sees empty capabilities
    guest_caps = api_client.get("/api/v1/authz/capabilities")
    assert guest_caps.status_code == 200
    assert guest_caps.json()["authenticated"] is False

    csrf = _csrf(api_client)

    # Consumer cannot access admin or ops endpoints -> standard error envelope
    _login(api_client, csrf, "consumer@zuko.example", "ConsumerZuko#2026!")
    forbidden = api_client.get("/api/v1/admin/dashboard/summary")
    assert forbidden.status_code == 403
    assert forbidden.json()["error"]["code"] == "FORBIDDEN"

    # Operations staff can access orders/fulfillment but NOT catalog or refunds
    _login(api_client, csrf, "ops@zuko.example", "OpsZuko#2026!")
    ops_caps = api_client.get("/api/v1/authz/capabilities").json()
    assert ops_caps["role"] == "ops_staff"
    nav_ids = [item["id"] for item in ops_caps["navigation"]]
    assert "orders" in nav_ids
    assert "catalog" not in nav_ids
    assert api_client.get("/api/v1/admin/products").status_code == 403
    assert api_client.get("/api/v1/admin/orders").status_code == 200

    # Admin gets full capabilities
    _login(api_client, csrf, "admin@zuko.example", "AdminZuko#2026!")
    admin_caps = api_client.get("/api/v1/authz/capabilities").json()
    assert admin_caps["role"] == "admin"
    assert len(admin_caps["navigation"]) == 10
    assert "users" in [item["id"] for item in admin_caps["navigation"]]


def test_catalog_compatibility_aliases_and_supabase_product_image_upload(api_client, monkeypatch):
    # Both canonical /api/v1/catalog/products and compat /api/v1/products work
    r1 = api_client.get("/api/v1/catalog/products")
    r2 = api_client.get("/api/v1/products")
    assert r1.status_code == 200 and r2.status_code == 200
    assert len(r1.json()["data"]) == 2
    assert r1.json()["data"][0]["variants"][0]["price"]["currency"] == "INR"

    monkeypatch.setattr(settings, "SUPABASE_SERVICE_ROLE_KEY", "test-service-role")
    monkeypatch.setattr(settings, "SUPABASE_PRODUCTS_BUCKET", "products")

    captured: list[tuple[str, str]] = []

    class FakeResp:
        def __init__(self, status_code=200, text="ok"):
            self.status_code = status_code
            self.text = text

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, url, headers=None, content=None, json=None):
            captured.append(("POST", url))
            return FakeResp(200)

        def delete(self, url, headers=None):
            captured.append(("DELETE", url))
            return FakeResp(200)

    monkeypatch.setattr("shared.storage.httpx.Client", FakeClient)

    csrf = _csrf(api_client)
    _login(api_client, csrf, "admin@zuko.example", "AdminZuko#2026!")

    created = api_client.post(
        "/api/v1/admin/products",
        {
            "slug": "mango-fizz-spark",
            "name": "Mango Fizz Spark",
            "hsn_code": "22021010",
            "gst_rate_bps": 1800,
            "status": "active",
        },
        format="json",
        HTTP_X_CSRF_TOKEN=csrf,
    )
    assert created.status_code == 201
    prod_id = created.json()["id"]

    from django.core.files.uploadedfile import SimpleUploadedFile

    img = SimpleUploadedFile("raw-file.png", b"\x89PNG\r\n\x1a\nfake", content_type="image/png")
    upload = api_client.post(
        f"/api/v1/admin/products/{prod_id}/media/upload",
        {"file": img, "replace_primary": "true"},
        format="multipart",
        HTTP_X_CSRF_TOKEN=csrf,
    )
    assert upload.status_code == 201
    media = upload.json()["media"]
    assert media[0]["url"].endswith("/storage/v1/object/public/products/mango-fizz-spark.png")
    assert any(m == "POST" and u.endswith("/products/mango-fizz-spark.png") for m, u in captured)

    deleted = api_client.delete(
        f"/api/v1/admin/products/{prod_id}/media/{media[0]['id']}",
        HTTP_X_CSRF_TOKEN=csrf,
    )
    assert deleted.status_code == 200
    assert deleted.json()["media"] == []


def test_cart_merge_quote_checkout_webhook_invoice_and_celery_expiry(api_client):
    csrf = _csrf(api_client)

    # Guest adds 3x ZUKO Lemon & Ginger (36000 paise -> below 49900 threshold -> +4900 shipping)
    add_res = api_client.post(
        "/api/v1/cart/items",
        {"sku": "ZUK-LEM-300-01", "qty": 3},
        format="json",
        HTTP_X_CSRF_TOKEN=csrf,
    )
    assert add_res.status_code == 200
    assert add_res.json()["summary"]["shipping_paise"] == 4900
    assert add_res.json()["summary"]["free_shipping_remaining_paise"] == 13900

    # Guest cannot quote or place an order without signing in
    guest_shipping = {
        "full_name": "Guest Buyer",
        "phone": "9820044556",
        "line1": "12 Marine Drive",
        "city": "Mumbai",
        "state": "Maharashtra",
        "state_code": "27",
        "pincode": "400001",
    }
    guest_quote = api_client.post(
        "/api/v1/checkout/quote",
        {"contact": {"email": "guest@example.com", "phone": "9820044556"}, "shipping_address": guest_shipping},
        format="json",
        HTTP_X_CSRF_TOKEN=csrf,
    )
    assert guest_quote.status_code == 401
    guest_checkout = api_client.post(
        "/api/v1/checkout",
        {"contact": {"email": "guest@example.com", "phone": "9820044556"}, "shipping_address": guest_shipping},
        format="json",
        HTTP_X_CSRF_TOKEN=csrf,
    )
    assert guest_checkout.status_code == 401

    # Login merges guest cart
    _login(api_client, csrf, "consumer@zuko.example", "ConsumerZuko#2026!")
    cart = api_client.get("/api/v1/cart").json()
    assert len(cart["items"]) == 1

    shipping_address = {
        "full_name": "Aarav Mehta",
        "phone": "9820044556",
        "line1": "12 Marine Drive",
        "city": "Mumbai",
        "state": "Maharashtra",
        "state_code": "27",
        "pincode": "400001",
    }

    # Quote preview endpoint
    quote = api_client.post(
        "/api/v1/checkout/quote",
        {"contact": {"email": "consumer@zuko.example", "phone": "9820044556"}, "shipping_address": shipping_address},
        format="json",
        HTTP_X_CSRF_TOKEN=csrf,
    )
    assert quote.status_code == 200
    assert quote.json()["total_paise"] == 40900

    # Idempotent checkout
    co_payload = {
        "contact": {"email": "consumer@zuko.example", "phone": "9820044556"},
        "shipping_address": shipping_address,
        "expected_total_paise": 40900,
    }
    c1 = api_client.post(
        "/api/v1/checkout",
        co_payload,
        format="json",
        HTTP_X_CSRF_TOKEN=csrf,
        HTTP_IDEMPOTENCY_KEY="idem-django-1",
    )
    c2 = api_client.post(
        "/api/v1/checkout",
        co_payload,
        format="json",
        HTTP_X_CSRF_TOKEN=csrf,
        HTTP_IDEMPOTENCY_KEY="idem-django-1",
    )
    assert c1.status_code == 201 and c2.status_code == 201
    assert c1.json()["order_no"] == c2.json()["order_no"]
    order_no = c1.json()["order_no"]
    rzp_order_id = c1.json()["razorpay_order_id"]

    # Ordered products are removed from the cart immediately after order placement
    post_order_cart = api_client.get("/api/v1/cart")
    assert post_order_cart.status_code == 200
    assert post_order_cart.json()["items"] == []

    # Webhook verification + replay idempotency
    wh_body = json.dumps(
        {
            "event": "payment.captured",
            "payload": {
                "payment": {
                    "entity": {
                        "id": "pay_dj_1001",
                        "order_id": rzp_order_id,
                        "method": "upi",
                    }
                }
            },
        }
    ).encode("utf-8")
    sig = hmac.new(
        settings.RAZORPAY_WEBHOOK_SECRET.encode("utf-8"), wh_body, hashlib.sha256
    ).hexdigest()

    w1 = api_client.post(
        "/api/v1/webhooks/razorpay",
        data=wh_body,
        content_type="application/json",
        HTTP_X_RAZORPAY_SIGNATURE=sig,
        HTTP_X_RAZORPAY_EVENT_ID="evt_dj_1001",
    )
    assert w1.status_code == 200 and w1.json()["status"] == "processed"
    w2 = api_client.post(
        "/api/v1/webhooks/razorpay",
        data=wh_body,
        content_type="application/json",
        HTTP_X_RAZORPAY_SIGNATURE=sig,
        HTTP_X_RAZORPAY_EVENT_ID="evt_dj_1001",
    )
    assert w2.status_code == 200 and w2.json()["status"] == "already_processed"

    # Invoice available after capture with intra-state CGST + SGST split
    inv = api_client.get(f"/api/v1/orders/{order_no}/invoice")
    assert inv.status_code == 200
    item = inv.json()["items"][0]
    assert item["cgst_paise"] > 0 and item["sgst_paise"] > 0 and item["igst_paise"] == 0

    # Celery reservation expiration task expires past-due active reservations
    order_obj = Order.objects.get(order_no=order_no)
    StockReservation.objects.create(
        order_id=order_obj.id,
        variant_id=order_obj.items.first().variant_id,
        qty=1,
        status=StockReservation.STATUS_ACTIVE,
        expires_at=timezone.now() - timezone.timedelta(minutes=1),
    )
    expired_count = expire_stale_reservations_task.delay().get()
    assert expired_count == 1


def test_contact_notifications(api_client):
    csrf = _csrf(api_client)
    contact = api_client.post(
        "/api/v1/contact",
        {
            "name": "Meera Buyer",
            "email": "meera@example.com",
            "phone": "9820011223",
            "topic": "order_support",
            "message": "Help with my recent chill pack.",
        },
        format="json",
        HTTP_X_CSRF_TOKEN=csrf,
    )
    assert contact.status_code == 201
    assert contact.json()["status"] == "new"
    msg_id = contact.json()["id"]

    _login(api_client, csrf, "admin@zuko.example", "AdminZuko#2026!")

    msgs = api_client.get("/api/v1/admin/contact/messages?topic=order_support")
    assert msgs.status_code == 200
    assert any(m["id"] == msg_id for m in msgs.json())

    patched_msg = api_client.patch(
        f"/api/v1/admin/contact/messages/{msg_id}",
        {"status": "in_progress"},
        format="json",
        HTTP_X_CSRF_TOKEN=csrf,
    )
    assert patched_msg.status_code == 200
    assert patched_msg.json()["status"] == "in_progress"

    topics = api_client.get("/api/v1/admin/contact/topics")
    assert topics.status_code == 200
    assert len(topics.json()) == 5

    upserted_topic = api_client.put(
        "/api/v1/admin/contact/topics",
        {
            "topic": "order_support",
            "recipient_email": "care@zukobeverages.example",
            "is_active": True,
        },
        format="json",
        HTTP_X_CSRF_TOKEN=csrf,
    )
    assert upserted_topic.status_code == 200
    assert upserted_topic.json()["recipient_email"] == "care@zukobeverages.example"

    del_msg = api_client.delete(
        f"/api/v1/admin/contact/messages/{msg_id}",
        HTTP_X_CSRF_TOKEN=csrf,
    )
    assert del_msg.status_code == 204


def test_admin_pincodes_crud(api_client):
    csrf = _csrf(api_client)
    _login(api_client, csrf, "admin@zuko.example", "AdminZuko#2026!")

    listed = api_client.get("/api/v1/admin/pincodes")
    assert listed.status_code == 200
    assert len(listed.json()) >= 14

    created = api_client.post(
        "/api/v1/admin/pincodes",
        {
            "pincode": "411004",
            "city": "Pune",
            "district": "Pune",
            "state": "Maharashtra",
            "state_code": "27",
            "is_serviceable": True,
            "delivery_days_min": 1,
            "delivery_days_max": 3,
            "shipping_zone": "west-metro",
        },
        format="json",
        HTTP_X_CSRF_TOKEN=csrf,
    )
    assert created.status_code == 201

    patched = api_client.patch(
        "/api/v1/admin/pincodes/411004",
        {"is_serviceable": False, "delivery_days_max": 4},
        format="json",
        HTTP_X_CSRF_TOKEN=csrf,
    )
    assert patched.status_code == 200
    assert patched.json()["is_serviceable"] is False
    assert patched.json()["delivery_days_max"] == 4

    deleted = api_client.delete(
        "/api/v1/admin/pincodes/411004",
        HTTP_X_CSRF_TOKEN=csrf,
    )
    assert deleted.status_code == 204


def test_admin_settings_payment_logs_and_ops_capabilities(api_client):
    csrf = _csrf(api_client)
    _login(api_client, csrf, "admin@zuko.example", "AdminZuko#2026!")

    cfg = api_client.get("/api/v1/admin/settings")
    assert cfg.status_code == 200
    assert cfg.json()["shipping_free_over_paise"] == 49900

    # Updating free-shipping threshold dynamically updates cart pricing
    updated = api_client.patch(
        "/api/v1/admin/settings",
        {"shipping_flat_fee_paise": 2500, "shipping_free_over_paise": 20000},
        format="json",
        HTTP_X_CSRF_TOKEN=csrf,
    )
    assert updated.status_code == 200
    assert updated.json()["shipping_flat_fee_paise"] == 2500

    cart = api_client.post(
        "/api/v1/cart/items",
        {"sku": "ZUK-LEM-300-01", "qty": 2},
        format="json",
        HTTP_X_CSRF_TOKEN=csrf,
    )
    assert cart.status_code == 200
    assert cart.json()["summary"]["subtotal_paise"] == 24000
    assert cart.json()["summary"]["shipping_paise"] == 0

    pay_logs = api_client.get("/api/v1/admin/payments/logs")
    assert pay_logs.status_code == 200
    assert "payments" in pay_logs.json()

    email_logs = api_client.get("/api/v1/admin/notifications/logs")
    assert email_logs.status_code == 200

    # ops_staff cannot access settings or logs
    _login(api_client, csrf, "ops@zuko.example", "OpsZuko#2026!")
    assert api_client.get("/api/v1/admin/settings").status_code == 403
    assert api_client.get("/api/v1/admin/payments/logs").status_code == 403


def test_partial_refund_late_payment_admin_cancel_and_shipment_delivery_sync(api_client):
    from apps.catalog.models import ProductVariant
    from apps.inventory.models import StockReservation
    from apps.orders.models import Order

    csrf = _csrf(api_client)
    _login(api_client, csrf, "consumer@zuko.example", "ConsumerZuko#2026!")

    shipping_address = {
        "full_name": "Aarav Mehta",
        "phone": "9820044556",
        "line1": "12 Marine Drive",
        "city": "Mumbai",
        "state": "Maharashtra",
        "state_code": "27",
        "pincode": "400001",
    }

    # 1. Place order for 3 bottles (36000 + 4900 shipping = 40900), capture, dispatch, deliver, partial refund
    api_client.post(
        "/api/v1/cart/items",
        {"sku": "ZUK-LEM-300-01", "qty": 3},
        format="json",
        HTTP_X_CSRF_TOKEN=csrf,
    )
    co = api_client.post(
        "/api/v1/checkout",
        {
            "contact": {"email": "consumer@zuko.example", "phone": "9820044556"},
            "shipping_address": shipping_address,
        },
        format="json",
        HTTP_X_CSRF_TOKEN=csrf,
        HTTP_IDEMPOTENCY_KEY="idem-rel-1",
    )
    assert co.status_code == 201
    order_no = co.json()["order_no"]
    assert api_client.post(
        "/api/v1/payments/test-complete",
        {"order_no": order_no, "outcome": "captured"},
        format="json",
        HTTP_X_CSRF_TOKEN=csrf,
    ).status_code == 200

    _login(api_client, csrf, "admin@zuko.example", "AdminZuko#2026!")
    assert api_client.post(
        f"/api/v1/admin/orders/{order_no}/shipments",
        {"carrier": "BlueDart Cold", "awb": "AWB999"},
        format="json",
        HTTP_X_CSRF_TOKEN=csrf,
    ).status_code == 201

    ofd = api_client.post(
        f"/api/v1/admin/orders/{order_no}/status",
        {"to_status": "out_for_delivery"},
        format="json",
        HTTP_X_CSRF_TOKEN=csrf,
    )
    assert ofd.status_code == 200 and ofd.json()["shipments"][0]["status"] == "out_for_delivery"

    delivered = api_client.post(
        f"/api/v1/admin/orders/{order_no}/status",
        {"to_status": "delivered"},
        format="json",
        HTTP_X_CSRF_TOKEN=csrf,
    )
    assert delivered.status_code == 200
    assert delivered.json()["shipments"][0]["status"] == "delivered"
    assert delivered.json()["shipments"][0]["delivered_at"] is not None

    # Partial refund keeps order status as 'delivered' and invoice accessible
    part_ref = api_client.post(
        f"/api/v1/admin/orders/{order_no}/refund",
        {"amount_paise": 12000, "reason": "1 bottle damaged"},
        format="json",
        HTTP_X_CSRF_TOKEN=csrf,
    )
    assert part_ref.status_code == 202
    assert part_ref.json()["payment_status"] == "partially_refunded"
    assert part_ref.json()["order_status"] == "delivered"

    # Excess refund blocked, second partial refund completing total marks 'refunded'
    over_ref = api_client.post(
        f"/api/v1/admin/orders/{order_no}/refund",
        {"amount_paise": 30000, "reason": "Too high"},
        format="json",
        HTTP_X_CSRF_TOKEN=csrf,
    )
    assert over_ref.status_code == 400

    rem_ref = api_client.post(
        f"/api/v1/admin/orders/{order_no}/refund",
        {"amount_paise": 28900, "reason": "Remaining refund"},
        format="json",
        HTTP_X_CSRF_TOKEN=csrf,
    )
    assert rem_ref.status_code == 202
    assert rem_ref.json()["payment_status"] == "refunded"
    assert rem_ref.json()["order_status"] == "refunded"

    # 2. Admin cancel from paid with restock=True restores stock
    _login(api_client, csrf, "consumer@zuko.example", "ConsumerZuko#2026!")
    api_client.post(
        "/api/v1/cart/items",
        {"sku": "ZUK-CRN-300-01", "qty": 2},
        format="json",
        HTTP_X_CSRF_TOKEN=csrf,
    )
    co2 = api_client.post(
        "/api/v1/checkout",
        {
            "contact": {"email": "consumer@zuko.example", "phone": "9820044556"},
            "shipping_address": shipping_address,
        },
        format="json",
        HTTP_X_CSRF_TOKEN=csrf,
        HTTP_IDEMPOTENCY_KEY="idem-rel-2",
    )
    order2 = co2.json()["order_no"]
    api_client.post(
        "/api/v1/payments/test-complete",
        {"order_no": order2, "outcome": "captured"},
        format="json",
        HTTP_X_CSRF_TOKEN=csrf,
    )
    stock_after_pay = ProductVariant.objects.get(sku="ZUK-CRN-300-01").stock_on_hand

    _login(api_client, csrf, "admin@zuko.example", "AdminZuko#2026!")
    cancel2 = api_client.post(
        f"/api/v1/admin/orders/{order2}/status",
        {"to_status": "cancelled", "restock": True},
        format="json",
        HTTP_X_CSRF_TOKEN=csrf,
    )
    assert cancel2.status_code == 200
    assert ProductVariant.objects.get(sku="ZUK-CRN-300-01").stock_on_hand == stock_after_pay + 2

    # 3. Late payment after reservation expiry blocks oversell & auto-refunds when out of stock
    _login(api_client, csrf, "consumer@zuko.example", "ConsumerZuko#2026!")
    api_client.post(
        "/api/v1/cart/items",
        {"sku": "ZUK-CRN-300-01", "qty": 2},
        format="json",
        HTTP_X_CSRF_TOKEN=csrf,
    )
    co3 = api_client.post(
        "/api/v1/checkout",
        {
            "contact": {"email": "consumer@zuko.example", "phone": "9820044556"},
            "shipping_address": shipping_address,
        },
        format="json",
        HTTP_X_CSRF_TOKEN=csrf,
        HTTP_IDEMPOTENCY_KEY="idem-rel-3",
    )
    order3 = co3.json()["order_no"]
    order3_obj = Order.objects.get(order_no=order3)
    StockReservation.objects.filter(order_id=order3_obj.id).update(
        status=StockReservation.STATUS_EXPIRED
    )
    # Zero out stock on hand while hold was expired
    ProductVariant.objects.filter(sku="ZUK-CRN-300-01").update(stock_on_hand=0)

    late_pay = api_client.post(
        "/api/v1/payments/test-complete",
        {"order_no": order3, "outcome": "captured"},
        format="json",
        HTTP_X_CSRF_TOKEN=csrf,
    )
    assert late_pay.status_code == 200
    assert late_pay.json()["status"] == "refunded"
    assert late_pay.json()["payment_status"] == "refunded"
    assert ProductVariant.objects.get(sku="ZUK-CRN-300-01").stock_on_hand == 0


def test_asgi_websocket_order_tracking_consumer(transactional_db):
    from asgiref.sync import async_to_sync

    async def _run():
        communicator = WebsocketCommunicator(application, "/ws/orders/ZUK-TEST-123/")
        connected, _ = await communicator.connect()
        assert connected is True
        await communicator.disconnect()

    async_to_sync(_run)()


def test_batch_duo_cart_add_single_request(api_client):
    csrf = _csrf(api_client)
    res = api_client.post(
        "/api/v1/cart/items",
        {
            "items": [
                {"sku": "ZUK-LEM-300-01", "qty": 1},
                {"sku": "ZUK-CRN-300-01", "qty": 1},
            ]
        },
        format="json",
        HTTP_X_CSRF_TOKEN=csrf,
    )
    assert res.status_code == 200
    body = res.json()
    skus = {item["sku"] for item in body["items"]}
    assert skus == {"ZUK-LEM-300-01", "ZUK-CRN-300-01"}
    assert body["summary"]["subtotal_paise"] == 24000


def test_admin_users_crud_and_self_protection(api_client):
    csrf = _csrf(api_client)
    _login(api_client, csrf, "admin@zuko.example", "AdminZuko#2026!")

    listed = api_client.get("/api/v1/admin/users")
    assert listed.status_code == 200
    admin_row = next(u for u in listed.json()["data"] if u["email"] == "admin@zuko.example")

    # Cannot demote or delete own active admin account
    self_demote = api_client.patch(
        f"/api/v1/admin/users/{admin_row['id']}",
        {"role": "consumer"},
        format="json",
        HTTP_X_CSRF_TOKEN=csrf,
    )
    assert self_demote.status_code == 400
    self_del = api_client.delete(
        f"/api/v1/admin/users/{admin_row['id']}",
        HTTP_X_CSRF_TOKEN=csrf,
    )
    assert self_del.status_code == 400

    # Create ops_staff user, update, revoke sessions, and delete cleanly
    created = api_client.post(
        "/api/v1/admin/users",
        {
            "email": "ops.helper@zuko.example",
            "password": "OpsHelper#2026!",
            "full_name": "Ops Helper",
            "phone": "9820012345",
            "role": "ops_staff",
        },
        format="json",
        HTTP_X_CSRF_TOKEN=csrf,
    )
    assert created.status_code == 201
    uid = created.json()["id"]

    detail = api_client.get(f"/api/v1/admin/users/{uid}")
    assert detail.status_code == 200
    assert detail.json()["role"] == "ops_staff"

    updated = api_client.patch(
        f"/api/v1/admin/users/{uid}",
        {"full_name": "Ops Lead", "is_active": False},
        format="json",
        HTTP_X_CSRF_TOKEN=csrf,
    )
    assert updated.status_code == 200
    assert updated.json()["full_name"] == "Ops Lead"
    assert updated.json()["is_active"] is False

    revoked = api_client.post(
        f"/api/v1/admin/users/{uid}/revoke-sessions",
        {},
        format="json",
        HTTP_X_CSRF_TOKEN=csrf,
    )
    assert revoked.status_code == 200

    deleted = api_client.delete(
        f"/api/v1/admin/users/{uid}",
        HTTP_X_CSRF_TOKEN=csrf,
    )
    assert deleted.status_code == 204


def test_admin_variant_update_delete_and_inventory_movements(api_client):
    csrf = _csrf(api_client)
    _login(api_client, csrf, "admin@zuko.example", "AdminZuko#2026!")

    prod = api_client.post(
        "/api/v1/admin/products",
        {
            "slug": "temp-mango-fizz",
            "name": "Temp Mango Fizz",
            "hsn_code": "22021090",
            "gst_rate_bps": 1800,
            "status": "draft",
        },
        format="json",
        HTTP_X_CSRF_TOKEN=csrf,
    )
    assert prod.status_code == 201
    pid = prod.json()["id"]

    var = api_client.post(
        f"/api/v1/admin/products/{pid}/variants",
        {
            "sku": "ZUK-MNG-TMP-01",
            "label": "Single Can 300ml",
            "size_ml": 300,
            "pack_qty": 1,
            "mrp_paise": 15000,
            "price_paise": 12000,
            "stock_on_hand": 5,
        },
        format="json",
        HTTP_X_CSRF_TOKEN=csrf,
    )
    assert var.status_code == 201
    vid = var.json()["id"]

    # Partial variant update
    patched = api_client.patch(
        f"/api/v1/admin/variants/{vid}",
        {"label": "Single Can Updated", "price_paise": 11000, "is_active": False},
        format="json",
        HTTP_X_CSRF_TOKEN=csrf,
    )
    assert patched.status_code == 200
    assert patched.json()["price_paise"] == 11000
    assert patched.json()["is_active"] is False

    # Stock movements endpoint returns the initial creation ledger entry
    movements = api_client.get("/api/v1/admin/inventory/movements?q=ZUK-MNG-TMP-01")
    assert movements.status_code == 200
    assert len(movements.json()["movements"]) >= 1

    # Delete variant & permanent delete product cleanly
    del_v = api_client.delete(
        f"/api/v1/admin/variants/{vid}",
        HTTP_X_CSRF_TOKEN=csrf,
    )
    assert del_v.status_code == 204

    del_p = api_client.delete(
        f"/api/v1/admin/products/{pid}?permanent=true",
        HTTP_X_CSRF_TOKEN=csrf,
    )
    assert del_p.status_code == 204


def test_consumer_return_request_and_admin_resolution(api_client):
    from apps.catalog.models import ProductVariant

    csrf = _csrf(api_client)
    _login(api_client, csrf, "consumer@zuko.example", "ConsumerZuko#2026!")

    api_client.post(
        "/api/v1/cart/items",
        {"sku": "ZUK-LEM-300-01", "qty": 2},
        format="json",
        HTTP_X_CSRF_TOKEN=csrf,
    )
    shipping = {
        "full_name": "Rhea Nair",
        "phone": "9811122334",
        "line1": "10 Linking Road",
        "city": "Mumbai",
        "state": "Maharashtra",
        "state_code": "27",
        "pincode": "400001",
    }
    co = api_client.post(
        "/api/v1/checkout",
        {
            "contact": {"email": "consumer@zuko.example", "phone": "9811122334"},
            "shipping_address": shipping,
        },
        format="json",
        HTTP_X_CSRF_TOKEN=csrf,
        HTTP_IDEMPOTENCY_KEY="idem-return-req-1",
    )
    assert co.status_code == 201
    order_no = co.json()["order_no"]
    rzp_order_id = co.json()["razorpay_order_id"]

    wh_body = json.dumps(
        {
            "event": "payment.captured",
            "payload": {
                "payment": {
                    "entity": {
                        "id": "pay_ret_1001",
                        "order_id": rzp_order_id,
                        "method": "upi",
                    }
                }
            },
        }
    ).encode("utf-8")
    sig = hmac.new(
        settings.RAZORPAY_WEBHOOK_SECRET.encode("utf-8"), wh_body, hashlib.sha256
    ).hexdigest()
    w = api_client.post(
        "/api/v1/webhooks/razorpay",
        data=wh_body,
        content_type="application/json",
        HTTP_X_RAZORPAY_SIGNATURE=sig,
        HTTP_X_RAZORPAY_EVENT_ID="evt_ret_1001",
    )
    assert w.status_code == 200

    # Admin progresses order -> shipped -> delivered
    _login(api_client, csrf, "admin@zuko.example", "AdminZuko#2026!")
    for step in ("processing", "shipped", "delivered"):
        res = api_client.post(
            f"/api/v1/admin/orders/{order_no}/status",
            {"to_status": step},
            format="json",
            HTTP_X_CSRF_TOKEN=csrf,
        )
        assert res.status_code == 200

    # Consumer views delivered order & submits partial return request
    _login(api_client, csrf, "consumer@zuko.example", "ConsumerZuko#2026!")
    detail = api_client.get(f"/api/v1/orders/{order_no}")
    assert detail.status_code == 200
    assert detail.json()["payment_method"] == "Razorpay · UPI"
    assert detail.json()["can_request_return"] is True

    ret = api_client.post(
        f"/api/v1/orders/{order_no}/return-request",
        {
            "reason_code": "damaged_bottle",
            "reason_note": "One bottle cap cracked on arrival.",
            "requested_amount_paise": 12000,
        },
        format="json",
        HTTP_X_CSRF_TOKEN=csrf,
    )
    assert ret.status_code == 201
    assert ret.json()["can_request_return"] is False
    req_id = ret.json()["return_requests"][0]["id"]

    # Duplicate open return request is blocked
    dup = api_client.post(
        f"/api/v1/orders/{order_no}/return-request",
        {"reason_code": "other"},
        format="json",
        HTTP_X_CSRF_TOKEN=csrf,
    )
    assert dup.status_code == 409

    # Admin lists and approves return request with restock
    _login(api_client, csrf, "admin@zuko.example", "AdminZuko#2026!")
    stock_before = ProductVariant.objects.get(sku="ZUK-LEM-300-01").stock_on_hand

    listed = api_client.get("/api/v1/admin/returns?status=requested")
    assert listed.status_code == 200
    assert any(r["id"] == req_id for r in listed.json()["data"])

    resolved = api_client.post(
        f"/api/v1/admin/returns/{req_id}/resolve",
        {
            "action": "approve_and_refund",
            "resolution_note": "Approved damaged bottle refund.",
            "restock": True,
        },
        format="json",
        HTTP_X_CSRF_TOKEN=csrf,
    )
    assert resolved.status_code == 200
    body = resolved.json()
    assert body["payment_status"] == "partially_refunded"
    assert body["status"] == "delivered"
    assert body["refunded_paise"] == 12000
    assert body["return_requests"][0]["status"] == "refunded"
    assert ProductVariant.objects.get(sku="ZUK-LEM-300-01").stock_on_hand == stock_before + 2
