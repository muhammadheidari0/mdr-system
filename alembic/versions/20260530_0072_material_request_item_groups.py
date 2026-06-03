"""Add per-item material grouping fields.

Revision ID: 20260530_0072
Revises: 20260530_0071
Create Date: 2026-05-30
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20260530_0072"
down_revision = "20260530_0071"
branch_labels = None
depends_on = None


def _columns() -> set[str]:
    inspector = sa.inspect(op.get_bind())
    return {str(column.get("name") or "") for column in inspector.get_columns("material_request_items")}


def upgrade() -> None:
    existing = _columns()
    columns = []
    if "category" not in existing:
        columns.append(sa.Column("category", sa.String(length=128), nullable=True))
    if "main_group" not in existing:
        columns.append(sa.Column("main_group", sa.String(length=255), nullable=True))
    if "subgroup" not in existing:
        columns.append(sa.Column("subgroup", sa.String(length=255), nullable=True))
    if columns:
        with op.batch_alter_table("material_request_items") as batch_op:
            for column in columns:
                batch_op.add_column(column)


def downgrade() -> None:
    existing = _columns()
    with op.batch_alter_table("material_request_items") as batch_op:
        if "subgroup" in existing:
            batch_op.drop_column("subgroup")
        if "main_group" in existing:
            batch_op.drop_column("main_group")
        if "category" in existing:
            batch_op.drop_column("category")
