# SOLARA Soft-Drink Platform API (FastAPI + Supabase PostgreSQL)

Decoupled REST/JSON API backend for the SOLARA soft-drink showcase & India e-commerce platform (`oam20/soft-drink`).

## Architecture Highlights
- **Framework:** FastAPI + SQLAlchemy 2 + Pydantic v2 + Alembic
- **Database:** Supabase PostgreSQL (`psycopg` driver with PgBouncer/transaction pooler compatibility)
- **Auth & Security:** Opaque `HttpOnly; SameSite=Lax` session cookie (`sid`), SHA-256 hashed session lookup, `argon2id` passwords, double-submit `X-CSRF-Token`, auth rate limiting, and RFC 7807 `application/problem+json` errors
- **Money & GST:** Integer **paise** and **basis points** (GST rate data per product)

## Local Setup

```bash
cp .env.example .env
# Set DATABASE_URL to your Supabase PostgreSQL URI (or local Postgres)

python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# Apply migrations & seed catalog, pincodes, and starter users
alembic upgrade head
python -m app.scripts.seed

# Start development server
uvicorn app.main:app --reload --port 8000
```

> **Supabase SQL Editor alternative:** You can also execute `supabase/migrations/20261214000001_phase3_core.sql` directly inside the Supabase SQL Editor, then run `python -m app.scripts.seed`.

## Tests

```bash
.venv/bin/python -m pytest -v
```
