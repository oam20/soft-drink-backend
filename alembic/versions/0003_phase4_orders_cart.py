"""Phase 4 commerce tables (carts, orders, payments, refunds, webhooks, shipments)."""
from pathlib import Path
from alembic import op
from app.core.database import Base
import app.models  # noqa: F401

revision = "0003_phase4_orders_cart"
down_revision = "0002_consumer_only_scope"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        sql_path = (
            Path(__file__).resolve().parents[2]
            / "supabase"
            / "migrations"
            / "20261214000003_phase4_orders_cart.sql"
        )
        op.execute(sql_path.read_text(encoding="utf-8"))
    else:
        Base.metadata.create_all(bind=bind)


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        for tbl in [
            "email_log",
            "shipments",
            "order_events",
            "webhook_events",
            "refunds",
            "payments",
            "order_items",
            "orders",
            "cart_items",
            "carts",
        ]:
            op.execute(f"DROP TABLE IF EXISTS {tbl} CASCADE")
        op.execute("DROP FUNCTION IF EXISTS generate_order_no(text)")
        op.execute("DROP SEQUENCE IF EXISTS order_no_seq")
