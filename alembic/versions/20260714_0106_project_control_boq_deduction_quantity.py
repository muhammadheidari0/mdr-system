"""Add deduction quantity to project control BOQ measurements

Revision ID: 20260714_0106
Revises: 20260713_0105
Create Date: 2026-07-14
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "20260714_0106"
down_revision: Union[str, None] = "20260713_0105"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "project_control_activity_boq_measurements",
        sa.Column("deduction_quantity", sa.Float(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("project_control_activity_boq_measurements", "deduction_quantity")
