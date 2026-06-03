"""Add consultant review fields to site log issue rows.

Revision ID: 20260519_0066
Revises: 20260518_0065
Create Date: 2026-05-19 07:00:00
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20260519_0066"
down_revision = "20260518_0065"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("site_log_issue_rows") as batch_op:
        batch_op.add_column(sa.Column("review_status", sa.String(length=32), nullable=True))
        batch_op.add_column(sa.Column("review_note", sa.Text(), nullable=True))
        batch_op.add_column(sa.Column("reviewed_by_user_id", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("reviewed_at", sa.DateTime(), nullable=True))
        batch_op.create_foreign_key(
            "fk_site_log_issue_rows_reviewed_by_user",
            "users",
            ["reviewed_by_user_id"],
            ["id"],
            ondelete="SET NULL",
        )
        batch_op.create_index("ix_site_log_issue_rows_reviewed_by_user_id", ["reviewed_by_user_id"], unique=False)
        batch_op.create_index("ix_site_log_issue_rows_review", ["site_log_id", "review_status"], unique=False)


def downgrade() -> None:
    with op.batch_alter_table("site_log_issue_rows") as batch_op:
        batch_op.drop_index("ix_site_log_issue_rows_review")
        batch_op.drop_index("ix_site_log_issue_rows_reviewed_by_user_id")
        batch_op.drop_constraint("fk_site_log_issue_rows_reviewed_by_user", type_="foreignkey")
        batch_op.drop_column("reviewed_at")
        batch_op.drop_column("reviewed_by_user_id")
        batch_op.drop_column("review_note")
        batch_op.drop_column("review_status")
