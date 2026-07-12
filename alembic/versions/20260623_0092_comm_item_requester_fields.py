"""Add manual requester fields to comm items."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op


revision = "20260623_0092"
down_revision = "20260623_0091"
branch_labels = None
depends_on = None


def _column_exists(inspector: sa.Inspector, table_name: str, column_name: str) -> bool:
    return column_name in {column["name"] for column in inspector.get_columns(table_name)}


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not _column_exists(inspector, "comm_items", "requester_name"):
        op.add_column("comm_items", sa.Column("requester_name", sa.String(length=128), nullable=True))
    if not _column_exists(inspector, "comm_items", "requester_phone"):
        op.add_column("comm_items", sa.Column("requester_phone", sa.String(length=64), nullable=True))


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if _column_exists(inspector, "comm_items", "requester_phone"):
        op.drop_column("comm_items", "requester_phone")
    if _column_exists(inspector, "comm_items", "requester_name"):
        op.drop_column("comm_items", "requester_name")
