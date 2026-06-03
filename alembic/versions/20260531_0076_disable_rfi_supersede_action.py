"""Disable RFI supersede workflow action.

Revision ID: 20260531_0076
Revises: 20260531_0075
Create Date: 2026-05-31 23:10:00
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20260531_0076"
down_revision = "20260531_0075"
branch_labels = None
depends_on = None


def _table_exists(inspector: sa.Inspector, table_name: str) -> bool:
    return table_name in inspector.get_table_names()


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if _table_exists(inspector, "workflow_transitions"):
        bind.execute(
            sa.text(
                """
                UPDATE workflow_transitions
                SET is_active = false
                WHERE item_type = 'RFI' AND to_status_code = 'SUPERSEDED'
                """
            )
        )
    if _table_exists(inspector, "workflow_statuses"):
        bind.execute(
            sa.text(
                """
                UPDATE workflow_statuses
                SET is_active = false
                WHERE item_type = 'RFI' AND code = 'SUPERSEDED'
                """
            )
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if _table_exists(inspector, "workflow_statuses"):
        bind.execute(
            sa.text(
                """
                UPDATE workflow_statuses
                SET is_active = true
                WHERE item_type = 'RFI' AND code = 'SUPERSEDED'
                """
            )
        )
    if _table_exists(inspector, "workflow_transitions"):
        bind.execute(
            sa.text(
                """
                UPDATE workflow_transitions
                SET is_active = true
                WHERE item_type = 'RFI' AND to_status_code = 'SUPERSEDED'
                """
            )
        )
