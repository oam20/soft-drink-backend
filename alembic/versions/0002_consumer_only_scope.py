"""Enforce consumer-only scope per ADR-0015 (remove B2B tables, columns, roles)."""
from pathlib import Path
from alembic import op

revision = "0002_consumer_only_scope"
down_revision = "0001_phase3_core"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        sql_path = (
            Path(__file__).resolve().parents[2]
            / "supabase"
            / "migrations"
            / "20261214000002_consumer_only_scope.sql"
        )
        op.execute(sql_path.read_text(encoding="utf-8"))


def downgrade() -> None:
    # Intentional one-way domain simplification per ADR-0015
    pass
