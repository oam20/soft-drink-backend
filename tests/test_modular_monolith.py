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
    _login(api_client, csrf, "consumer@solara.example", "ConsumerSolara#2026!")
    forbidden = api_client.get("/api/v1/admin/dashboard/summary")
    assert forbidden.status_code == 403
    assert forbidden.json()["error"]["code"] == "FORBIDDEN"

    # Operations staff can access orders/fulfillment but NOT catalog or refunds
    _login(api_client, csrf, "ops@solara.example", "OpsSolara#2026!")
    ops_caps = api_client.get("/api/v1/authz/capabilities").json()
    assert ops_caps["role"] == "ops_staff"
    nav_ids = [item["id"] for item in ops_caps["navigation"]]
    assert "orders" in nav_ids
    assert "catalog" not in nav_ids
    assert api_client.get("/api/v1/admin/products").status_code == 403
    assert api_client.get("/api/v1/admin/orders").status_code == 200

    # Admin gets full capabilities
    _login(api_client, csrf, "admin@solara.example", "AdminSolara#2026!")
    admin_caps = api_client.get("/api/v1/authz/capabilities").json()
    assert admin_caps["role"] == "admin"
    assert len(admin_caps["navigation"]) == 5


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
    _login(api_client, csrf, "admin@solara.example", "AdminSolara#2026!")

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
    _login(api_client, csrf, "consumer@solara.example", "ConsumerSolara#2026!")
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
        {"contact": {"email": "consumer@solara.example", "phone": "9820044556"}, "shipping_address": shipping_address},
        format="json",
        HTTP_X_CSRF_TOKEN=csrf,
    )
    assert quote.status_code == 200
    assert quote.json()["total_paise"] == 40900

    # Idempotent checkout
    co_payload = {
        "contact": {"email": "consumer@solara.example", "phone": "9820044556"},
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


def test_stores_distance_and_contact_notifications(api_client):
    csrf = _csrf(api_client)
    _login(api_client, csrf, "admin@solara.example", "AdminSolara#2026!")
    created_store = api_client.post(
        "/api/v1/stores",
        {
            "name": "Solara Bandra Flagship",
            "store_type": "flagship",
            "address": "101 Hill Road",
            "city": "Mumbai",
            "state": "Maharashtra",
            "pincode": "400050",
            "latitude": "19.060700",
            "longitude": "72.836200",
        },
        format="json",
        HTTP_X_CSRF_TOKEN=csrf,
    )
    assert created_store.status_code == 201
    stores = api_client.get("/api/v1/stores?city=Mumbai&latitude=19.0760&longitude=72.8777")
    assert stores.status_code == 200
    assert stores.json()[0]["distance_km"] is not None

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


def test_asgi_websocket_order_tracking_consumer(transactional_db):
    from asgiref.sync import async_to_sync

    async def _run():
        communicator = WebsocketCommunicator(application, "/ws/orders/SOL-TEST-123/")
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
