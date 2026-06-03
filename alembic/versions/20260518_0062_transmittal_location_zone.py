"""Add optional location/zone to transmittals.

Revision ID: 20260518_0062
Revises: 20260517_0061
Create Date: 2026-05-18 00:00:00
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20260518_0062"
down_revision = "20260517_0061"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("transmittals") as batch_op:
        batch_op.add_column(sa.Column("location_zone", sa.String(length=255), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("transmittals") as batch_op:
        batch_op.drop_column("location_zone")
