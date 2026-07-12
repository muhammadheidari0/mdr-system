"""Add dimensional inputs for project control BOQ measurements.

Revision ID: 20260709_0103
Revises: 20260709_0102
Create Date: 2026-07-09
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20260709_0103"
down_revision = "20260709_0102"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "project_control_activity_boq_measurements",
        sa.Column("measurement_count", sa.Float(), nullable=True, server_default="1"),
    )
    op.add_column(
        "project_control_activity_boq_measurements",
        sa.Column("measurement_length", sa.Float(), nullable=True),
    )
    op.add_column(
        "project_control_activity_boq_measurements",
        sa.Column("measurement_width", sa.Float(), nullable=True),
    )
    op.add_column(
        "project_control_activity_boq_measurements",
        sa.Column("measurement_height", sa.Float(), nullable=True),
    )
    op.add_column(
        "project_control_activity_boq_measurements",
        sa.Column("measurement_unit_weight", sa.Float(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("project_control_activity_boq_measurements", "measurement_unit_weight")
    op.drop_column("project_control_activity_boq_measurements", "measurement_height")
    op.drop_column("project_control_activity_boq_measurements", "measurement_width")
    op.drop_column("project_control_activity_boq_measurements", "measurement_length")
    op.drop_column("project_control_activity_boq_measurements", "measurement_count")
