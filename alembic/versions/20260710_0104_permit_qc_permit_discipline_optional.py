"""Make permit QC permit discipline optional.

Revision ID: 20260710_0104
Revises: 20260709_0103
Create Date: 2026-07-10
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20260710_0104"
down_revision = "20260709_0103"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column(
        "permit_qc_permits",
        "discipline_code",
        existing_type=sa.String(length=20),
        nullable=True,
        existing_nullable=False,
    )


def downgrade() -> None:
    op.alter_column(
        "permit_qc_permits",
        "discipline_code",
        existing_type=sa.String(length=20),
        nullable=False,
        existing_nullable=True,
    )
