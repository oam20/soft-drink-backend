"""Phase 3 core schema migration (Postgres / SQLite compatible)."""
from pathlib import Path
from alembic import op
from app.core.database import Base
import app.models  # noqa: F401

revision = "0001_phase3_core"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        sql_path = (
            Path(__file__).resolve().parents[2]
            / "supabase"
            / "migrations"
            / "20261214000001_phase3_core.sql"
        )
        op.execute(sql_path.read_text(encoding="utf-8"))
    else:
        Base.metadata.create_all(bind=bind)


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute("DROP VIEW IF EXISTS variant_availability")
        for tbl in [
            "audit_log",
            "pincodes",
            "stock_movements",
            "stock_reservations",
            "media",
            "price_tiers",
            "product_variants",
            "products",
            "addresses",
            "auth_tokens",
            "sessions",
            "users",
            "settings",
        ]:
            op.execute(f"DROP TABLE IF EXISTS {tbl} CASCADE")
    else:
        Base.metadata.drop_all(bind=bind)
