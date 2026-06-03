"""Add work package to site log activity catalog.

Revision ID: 20260518_0063
Revises: 20260518_0062
Create Date: 2026-05-18 00:00:00
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20260518_0063"
down_revision = "20260518_0062"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("site_log_activity_catalog") as batch_op:
        batch_op.add_column(sa.Column("work_package", sa.String(length=64), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("site_log_activity_catalog") as batch_op:
        batch_op.drop_column("work_package")
