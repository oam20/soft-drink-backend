# SOLARA Soft-Drink Platform API (Django + DRF Modular Monolith)

Decoupled REST + ASGI WebSocket API backend for the SOLARA soft-drink storefront & operations platform (`oam20/soft-drink`).

## Architecture
- **Modular Monolith:** `config/` + `shared/` + isolated domain apps under `apps/`:
  - `customauth` (Argon2id auth, opaque `HttpOnly` cookie sessions, double-submit CSRF, OTP, password reset)
  - `authorization` (centralized RBAC + fail-closed policy evaluation, audit log, backend-driven capabilities `/api/v1/authz/capabilities`)
  - `customers` (consumer profile & Indian address book)
  - `catalog` (products, variants, Supabase Storage `products` bucket media uploads, pincodes, stores, contact enquiries)
  - `pricing` (tax-inclusive Indian GST CGST/SGST vs IGST math + shipping thresholds in integer paise)
  - `inventory` (stock ledger, 15-min checkout reservations, Celery scheduled reservation expiry)
  - `cart` (guest & user bag + login merge)
  - `checkout` (quote preview `/api/v1/checkout/quote` + idempotent order creation)
  - `payments` (Razorpay signature & webhook verification, test simulator, admin refunds)
  - `orders` (order lifecycle state machine, customer cancel, guest tracking, GST invoice data, WebSocket order updates)
  - `fulfillment` (shipments, AWB dispatch)
  - `notifications` (async Celery email & alert dispatch)
- **ASGI + WebSockets:** Django Channels (`config/asgi.py`) with `InMemoryChannelLayer` locally and `RedisChannelLayer` when `REDIS_URL` is configured.
- **Background Workers:** Celery + Celery Beat (`config/celery.py`) with `CELERY_TASK_ALWAYS_EAGER=True` locally when `REDIS_URL` is unset.

## Local Setup (Free Development Mode — No Redis/Docker Required)

```bash
cp .env.example .env
# Optionally set DATABASE_URL to Supabase Postgres (or leave blank for local SQLite)

python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# Apply migrations & seed launch catalog, starter accounts, and pincodes
python manage.py migrate
python manage.py seed_solara

# Start ASGI server (HTTP + WebSocket on port 8001)
.venv/bin/uvicorn config.asgi:application --host 0.0.0.0 --port 8001 --reload
# (or Daphne: .venv/bin/daphne -b 0.0.0.0 -p 8001 --application-close-timeout 30 config.asgi:application)
```

- OpenAPI schema: `http://localhost:8001/api/v1/schema/`
- Swagger UI: `http://localhost:8001/api/v1/docs/`

## Full Docker Stack (Django/Daphne + Celery Worker + Celery Beat + Redis)

```bash
docker compose up --build
```

## Tests

```bash
DATABASE_URL="" .venv/bin/pytest -v
```
