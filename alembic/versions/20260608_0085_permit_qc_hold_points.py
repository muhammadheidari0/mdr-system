"""Add Hold Point fields to Permit/QC stations.

Revision ID: 20260608_0085
Revises: 20260606_0084
Create Date: 2026-06-08
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20260608_0085"
down_revision = "20260606_0084"
branch_labels = None
depends_on = None


def _table_exists(inspector: sa.Inspector, table_name: str) -> bool:
    return table_name in inspector.get_table_names()


def _column_exists(inspector: sa.Inspector, table_name: str, column_name: str) -> bool:
    if not _table_exists(inspector, table_name):
        return False
    return column_name in {column["name"] for column in inspector.get_columns(table_name)}


def _add_hold_columns(inspector: sa.Inspector, table_name: str) -> None:
    with op.batch_alter_table(table_name) as batch_op:
        if not _column_exists(inspector, table_name, "is_hold_point"):
            batch_op.add_column(
                sa.Column(
                    "is_hold_point",
                    sa.Boolean(),
                    nullable=False,
                    server_default=sa.false(),
                )
            )
        if not _column_exists(inspector, table_name, "hold_point_note"):
            batch_op.add_column(sa.Column("hold_point_note", sa.Text(), nullable=True))


def _drop_column_if_exists(inspector: sa.Inspector, table_name: str, column_name: str) -> None:
    if not _column_exists(inspector, table_name, column_name):
        return
    with op.batch_alter_table(table_name) as batch_op:
        batch_op.drop_column(column_name)


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    _add_hold_columns(inspector, "permit_qc_template_stations")
    inspector = sa.inspect(op.get_bind())
    _add_hold_columns(inspector, "permit_qc_permit_stations")


def downgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    _drop_column_if_exists(inspector, "permit_qc_permit_stations", "hold_point_note")
    _drop_column_if_exists(inspector, "permit_qc_permit_stations", "is_hold_point")
    _drop_column_if_exists(inspector, "permit_qc_template_stations", "hold_point_note")
    _drop_column_if_exists(inspector, "permit_qc_template_stations", "is_hold_point")
