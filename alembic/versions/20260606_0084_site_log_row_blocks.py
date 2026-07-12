"""Add block fields to site log rows.

Revision ID: 20260606_0084
Revises: 20260606_0083
Create Date: 2026-06-06
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20260606_0084"
down_revision = "20260606_0083"
branch_labels = None
depends_on = None


def _table_exists(inspector: sa.Inspector, table_name: str) -> bool:
    return table_name in inspector.get_table_names()


def _column_exists(inspector: sa.Inspector, table_name: str, column_name: str) -> bool:
    if not _table_exists(inspector, table_name):
        return False
    return column_name in {column["name"] for column in inspector.get_columns(table_name)}


def _add_column_if_missing(inspector: sa.Inspector, table_name: str, column_name: str) -> None:
    if _column_exists(inspector, table_name, column_name):
        return
    with op.batch_alter_table(table_name) as batch_op:
        batch_op.add_column(sa.Column(column_name, sa.String(length=255), nullable=True))


def _drop_column_if_exists(inspector: sa.Inspector, table_name: str, column_name: str) -> None:
    if not _column_exists(inspector, table_name, column_name):
        return
    with op.batch_alter_table(table_name) as batch_op:
        batch_op.drop_column(column_name)


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    _add_column_if_missing(inspector, "site_log_manpower_rows", "work_block")
    _add_column_if_missing(inspector, "site_log_equipment_rows", "work_block")
    _add_column_if_missing(inspector, "site_log_activity_rows", "block")
    _add_column_if_missing(inspector, "site_log_material_rows", "consumption_block")


def downgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    _drop_column_if_exists(inspector, "site_log_material_rows", "consumption_block")
    _drop_column_if_exists(inspector, "site_log_activity_rows", "block")
    _drop_column_if_exists(inspector, "site_log_equipment_rows", "work_block")
    _drop_column_if_exists(inspector, "site_log_manpower_rows", "work_block")
