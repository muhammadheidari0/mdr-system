"""Add supervisor PMS step fields to site log activity rows.

Revision ID: 20260603_0079
Revises: 20260602_0078
Create Date: 2026-06-03
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20260603_0079"
down_revision = "20260602_0078"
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
    if not _table_exists(inspector, "site_log_activity_rows"):
        return

    with op.batch_alter_table("site_log_activity_rows") as batch_op:
        if not _column_exists(inspector, "site_log_activity_rows", "supervisor_pms_step_code"):
            batch_op.add_column(sa.Column("supervisor_pms_step_code", sa.String(length=64), nullable=True))
        if not _column_exists(inspector, "site_log_activity_rows", "supervisor_pms_step_title"):
            batch_op.add_column(sa.Column("supervisor_pms_step_title", sa.String(length=255), nullable=True))
        if not _column_exists(inspector, "site_log_activity_rows", "supervisor_pms_step_weight_pct"):
            batch_op.add_column(sa.Column("supervisor_pms_step_weight_pct", sa.Float(), nullable=True))


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not _table_exists(inspector, "site_log_activity_rows"):
        return

    with op.batch_alter_table("site_log_activity_rows") as batch_op:
        if _column_exists(inspector, "site_log_activity_rows", "supervisor_pms_step_weight_pct"):
            batch_op.drop_column("supervisor_pms_step_weight_pct")
        if _column_exists(inspector, "site_log_activity_rows", "supervisor_pms_step_title"):
            batch_op.drop_column("supervisor_pms_step_title")
        if _column_exists(inspector, "site_log_activity_rows", "supervisor_pms_step_code"):
            batch_op.drop_column("supervisor_pms_step_code")
