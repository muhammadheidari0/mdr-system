"""Allow long payment BOQ item titles.

Revision ID: 20260709_0102
Revises: 20260704_0101
Create Date: 2026-07-09
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20260709_0102"
down_revision = "20260704_0101"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column(
        "payment_contract_items",
        "title",
        existing_type=sa.String(length=255),
        type_=sa.Text(),
        existing_nullable=False,
    )


def downgrade() -> None:
    op.alter_column(
        "payment_contract_items",
        "title",
        existing_type=sa.Text(),
        type_=sa.String(length=255),
        existing_nullable=False,
    )
