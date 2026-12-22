"""Store locator and contact enquiry domains."""
from pathlib import Path
from alembic import op
from app.core.database import Base
import app.models  # noqa: F401

revision = "0004_stores_contact"
down_revision = "0003_phase4_orders_cart"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        sql_path = Path(__file__).resolve().parents[2] / "supabase" / "migrations" / "20261222000004_stores_contact.sql"
        op.execute(sql_path.read_text(encoding="utf-8"))
    else:
        Base.metadata.create_all(bind=bind)


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute("DROP TABLE IF EXISTS contact_messages CASCADE")
        op.execute("DROP TABLE IF EXISTS topic_routes CASCADE")
        op.execute("DROP TABLE IF EXISTS stores CASCADE")
