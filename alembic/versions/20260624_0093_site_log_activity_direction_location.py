"""Add direction/location to site log activity catalog."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op


revision = "20260624_0093"
down_revision = "20260623_0092"
branch_labels = None
depends_on = None


def _column_exists(inspector: sa.Inspector, table_name: str, column_name: str) -> bool:
    return column_name in {column["name"] for column in inspector.get_columns(table_name)}


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not _column_exists(inspector, "site_log_activity_catalog", "direction_location"):
        op.add_column(
            "site_log_activity_catalog",
            sa.Column("direction_location", sa.String(length=255), nullable=True),
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if _column_exists(inspector, "site_log_activity_catalog", "direction_location"):
        op.drop_column("site_log_activity_catalog", "direction_location")
