def _csrf(client) -> str:
    return client.get("/api/v1/auth/csrf").json()["csrf_token"]


def _admin_login(client, csrf: str) -> None:
    response = client.post(
        "/api/v1/auth/login",
        headers={"X-CSRF-Token": csrf},
        json={"email": "admin@solara.example", "password": "AdminSolara#2026!"},
    )
    assert response.status_code == 200


def test_contact_submission_and_admin_status_workflow(client):
    csrf = _csrf(client)
    response = client.post(
        "/api/v1/contact",
        headers={"X-CSRF-Token": csrf},
        json={
            "name": "Meera Buyer",
            "email": "meera@example.com",
            "phone": "9820011223",
            "topic": "order_support",
            "message": "I need help with my delivery.",
        },
    )
    assert response.status_code == 201
    message_id = response.json()["id"]
    assert response.json()["status"] == "new"

    _admin_login(client, csrf)
    messages = client.get("/api/v1/contact/admin/messages").json()
    assert len(messages) == 1
    assert messages[0]["email"] == "meera@example.com"

    updated = client.patch(
        f"/api/v1/contact/admin/messages/{message_id}",
        headers={"X-CSRF-Token": csrf},
        json={"status": "in_progress"},
    )
    assert updated.status_code == 200
    assert updated.json()["status"] == "in_progress"


def test_store_search_and_distance_sorting(client):
    csrf = _csrf(client)
    _admin_login(client, csrf)
    created = client.post(
        "/api/v1/stores",
        headers={"X-CSRF-Token": csrf},
        json={
            "name": "Solara Bandra Stockist",
            "store_type": "shop",
            "address": "101 Hill Road",
            "city": "Mumbai",
            "state": "Maharashtra",
            "pincode": "400050",
            "latitude": 19.0607,
            "longitude": 72.8362,
            "phone": "9820011223",
            "hours": "10:00–22:00",
            "directions_url": "https://maps.google.com/",
        },
    )
    assert created.status_code == 201

    results = client.get("/api/v1/stores?city=Mumbai&latitude=19.0760&longitude=72.8777")
    assert results.status_code == 200
    assert results.json()[0]["name"] == "Solara Bandra Stockist"
    assert results.json()[0]["distance_km"] is not None
