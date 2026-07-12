"""Add material request item usage block.

Revision ID: 20260606_0083
Revises: 20260606_0082
Create Date: 2026-06-06
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20260606_0083"
down_revision = "20260606_0082"
branch_labels = None
depends_on = None


def _table_exists(inspector: sa.Inspector, table_name: str) -> bool:
    return table_name in inspector.get_table_names()


def _column_exists(inspector: sa.Inspector, table_name: str, column_name: str) -> bool:
    if not _table_exists(inspector, table_name):
        return False
    return column_name in {column["name"] for column in inspector.get_columns(table_name)}


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    table_name = "material_request_items"
    if _column_exists(inspector, table_name, "usage_block"):
        return

    with op.batch_alter_table(table_name) as batch_op:
        batch_op.add_column(sa.Column("usage_block", sa.String(length=255), nullable=True))


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    table_name = "material_request_items"
    if not _column_exists(inspector, table_name, "usage_block"):
        return

    with op.batch_alter_table(table_name) as batch_op:
        batch_op.drop_column("usage_block")
