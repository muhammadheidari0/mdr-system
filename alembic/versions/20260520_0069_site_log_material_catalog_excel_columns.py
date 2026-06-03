"""Add Excel-style metadata columns to site log material catalog.

Revision ID: 20260520_0069
Revises: 20260520_0068
Create Date: 2026-05-20
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20260520_0069"
down_revision = "20260520_0068"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("site_log_material_catalog") as batch_op:
        batch_op.add_column(sa.Column("category", sa.String(length=128), nullable=True))
        batch_op.add_column(sa.Column("main_group", sa.String(length=255), nullable=True))
        batch_op.add_column(sa.Column("subgroup", sa.String(length=255), nullable=True))
        batch_op.add_column(sa.Column("unit", sa.String(length=64), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("site_log_material_catalog") as batch_op:
        batch_op.drop_column("unit")
        batch_op.drop_column("subgroup")
        batch_op.drop_column("main_group")
        batch_op.drop_column("category")
