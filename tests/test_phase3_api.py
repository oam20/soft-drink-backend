def _get_csrf(client) -> str:
    resp = client.get("/api/v1/auth/csrf")
    assert resp.status_code == 200
    token = resp.json()["csrf_token"]
    assert token
    return token


def test_health_and_readiness(client):
    assert client.get("/api/v1/healthz").json() == {"status": "ok"}
    assert client.get("/api/v1/readyz").json() == {"status": "ready"}


def test_csrf_required_on_register_and_login_flow(client):
    # Without CSRF token -> 403 problem+json
    r_fail = client.post(
        "/api/v1/auth/register",
        json={
            "email": "newuser@example.com",
            "password": "StrongPassword!1",
            "full_name": "Priya Sharma",
        },
    )
    assert r_fail.status_code == 403
    assert r_fail.json()["code"] == "invalid_csrf"

    csrf = _get_csrf(client)
    r_ok = client.post(
        "/api/v1/auth/register",
        headers={"X-CSRF-Token": csrf},
        json={
            "email": "newuser@example.com",
            "password": "StrongPassword!1",
            "full_name": "Priya Sharma",
            "phone": "9811122334",
        },
    )
    assert r_ok.status_code == 201
    user_data = r_ok.json()
    assert user_data["role"] == "consumer"
    assert "sid" in client.cookies

    # Profile + addresses CRUD
    me = client.get("/api/v1/me")
    assert me.status_code == 200
    assert me.json()["email"] == "newuser@example.com"

    addr_resp = client.post(
        "/api/v1/me/addresses",
        headers={"X-CSRF-Token": csrf},
        json={
            "label": "Home",
            "full_name": "Priya Sharma",
            "phone": "9811122334",
            "line1": "12 Marine Drive",
            "city": "Mumbai",
            "state": "Maharashtra",
            "state_code": "27",
            "pincode": "400001",
            "is_default": True,
        },
    )
    assert addr_resp.status_code == 201
    addr_id = addr_resp.json()["id"]

    addrs = client.get("/api/v1/me/addresses").json()
    assert len(addrs) == 1
    assert addrs[0]["pincode"] == "400001"

    del_resp = client.delete(
        f"/api/v1/me/addresses/{addr_id}",
        headers={"X-CSRF-Token": csrf},
    )
    assert del_resp.status_code == 204

    # Logout revokes session
    out_resp = client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": csrf})
    assert out_resp.status_code == 204
    assert client.get("/api/v1/me").status_code == 401


def test_catalog_visibility_consumer_only(client):
    res = client.get("/api/v1/products")
    assert res.status_code == 200
    products = res.json()["data"]
    assert len(products) == 2
    for p in products:
        for v in p["variants"]:
            assert "tiers" not in v
            assert v["price_paise"] <= v["mrp_paise"]

    detail = client.get("/api/v1/products/citrus-spark")
    assert detail.status_code == 200
    assert len(detail.json()["variants"]) == 3


def test_pincode_lookup(client):
    ok = client.get("/api/v1/pincodes/400051")
    assert ok.status_code == 200
    assert ok.json()["serviceable"] is True
    assert ok.json()["city"] == "Mumbai MMR"

    missing = client.get("/api/v1/pincodes/999999")
    assert missing.status_code == 404


def test_admin_rbac_and_stock_adjustment_audit(client):
    csrf = _get_csrf(client)
    # Consumer cannot access admin endpoints
    client.post(
        "/api/v1/auth/login",
        headers={"X-CSRF-Token": csrf},
        json={"email": "consumer@solara.example", "password": "ConsumerSolara#2026!"},
    )
    assert client.get("/api/v1/admin/dashboard/summary").status_code == 403

    # Admin login
    client.post(
        "/api/v1/auth/login",
        headers={"X-CSRF-Token": csrf},
        json={"email": "admin@solara.example", "password": "AdminSolara#2026!"},
    )
    summary = client.get("/api/v1/admin/dashboard/summary")
    assert summary.status_code == 200
    assert summary.json()["active_products"] == 2
    assert summary.json()["total_variants"] == 6

    # Create a draft product and variant, then adjust stock
    created_prod = client.post(
        "/api/v1/admin/products",
        headers={"X-CSRF-Token": csrf},
        json={
            "slug": "ginger-lime-zing",
            "name": "Ginger Lime Zing",
            "tagline": "Cold-pressed ginger & Gondhoraj lime",
            "hsn_code": "22021010",
            "gst_rate_bps": 1800,
            "status": "draft",
        },
    )
    assert created_prod.status_code == 201
    prod_id = created_prod.json()["id"]

    created_var = client.post(
        f"/api/v1/admin/products/{prod_id}/variants",
        headers={"X-CSRF-Token": csrf},
        json={
            "sku": "SOL-GIN-250-01",
            "label": "250 ml Slim Can",
            "size_ml": 250,
            "pack_qty": 1,
            "mrp_paise": 6000,
            "price_paise": 5500,
            "stock_on_hand": 25,
        },
    )
    assert created_var.status_code == 201
    var_id = created_var.json()["id"]

    adj = client.post(
        f"/api/v1/admin/variants/{var_id}/stock",
        headers={"X-CSRF-Token": csrf},
        json={"delta": 15, "reason": "purchase", "note": "Initial restock"},
    )
    assert adj.status_code == 200
    assert adj.json()["stock_on_hand"] == 40

    # Negative stock prevention -> 409 conflict
    neg = client.post(
        f"/api/v1/admin/variants/{var_id}/stock",
        headers={"X-CSRF-Token": csrf},
        json={"delta": -100, "reason": "adjustment", "note": "Invalid count"},
    )
    assert neg.status_code == 409

    # Audit trail records actions
    audit = client.get("/api/v1/admin/audit")
    assert audit.status_code == 200
    actions = [entry["action"] for entry in audit.json()]
    assert "stock.adjust" in actions
    assert "product.create" in actions


def test_admin_product_image_upload_uses_product_name_bucket(client, monkeypatch):
    from app.core.config import get_settings

    settings = get_settings()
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

    monkeypatch.setattr("app.services.storage_service.httpx.Client", FakeClient)

    csrf = _get_csrf(client)
    login = client.post(
        "/api/v1/auth/login",
        headers={"X-CSRF-Token": csrf},
        json={"email": "admin@solara.example", "password": "AdminSolara#2026!"},
    )
    assert login.status_code == 200

    created = client.post(
        "/api/v1/admin/products",
        headers={"X-CSRF-Token": csrf},
        json={
            "slug": "mango-fizz-spark",
            "name": "Mango Fizz Spark",
            "hsn_code": "22021010",
            "gst_rate_bps": 1800,
            "status": "active",
        },
    )
    assert created.status_code == 201
    prod_id = created.json()["id"]

    upload = client.post(
        f"/api/v1/admin/products/{prod_id}/media/upload",
        headers={"X-CSRF-Token": csrf},
        files={"file": ("random-upload.png", b"\x89PNG\r\n\x1a\nfake", "image/png")},
        data={"replace_primary": "true"},
    )
    assert upload.status_code == 201
    media_list = upload.json()["media"]
    assert len(media_list) == 1
    assert media_list[0]["url"].endswith("/storage/v1/object/public/products/mango-fizz-spark.png")
    assert any(
        m == "POST" and u.endswith("/storage/v1/object/products/mango-fizz-spark.png")
        for m, u in captured
    )

    media_id = media_list[0]["id"]
    deleted = client.delete(
        f"/api/v1/admin/products/{prod_id}/media/{media_id}",
        headers={"X-CSRF-Token": csrf},
    )
    assert deleted.status_code == 200
    assert deleted.json()["media"] == []
    assert any(
        m == "DELETE" and u.endswith("/storage/v1/object/products/mango-fizz-spark.png")
        for m, u in captured
    )
