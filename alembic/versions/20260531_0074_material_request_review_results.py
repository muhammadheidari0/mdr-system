"""Ensure material request review result values exist.

Revision ID: 20260531_0074
Revises: 20260531_0073
Create Date: 2026-05-31
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20260531_0074"
down_revision = "20260531_0073"
branch_labels = None
depends_on = None


MATERIAL_REVIEW_RESULTS = (
    ("APPROVED", "تایید", 10),
    ("APPROVED_AS_NOTED", "تایید مشروط", 20),
    ("REJECTED", "رد / اصلاح شود", 40),
)


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table("review_results"):
        return

    for code, label, sort_order in MATERIAL_REVIEW_RESULTS:
        exists = bind.execute(
            sa.text("SELECT 1 FROM review_results WHERE code = :code LIMIT 1"),
            {"code": code},
        ).first()
        if exists:
            bind.execute(
                sa.text(
                    """
                    UPDATE review_results
                    SET label = COALESCE(NULLIF(label, ''), :label),
                        sort_order = CASE WHEN sort_order IS NULL THEN :sort_order ELSE sort_order END,
                        is_active = :is_active
                    WHERE code = :code
                    """
                ),
                {"code": code, "label": label, "sort_order": int(sort_order), "is_active": True},
            )
            continue
        bind.execute(
            sa.text(
                """
                INSERT INTO review_results (code, label, sort_order, is_active)
                VALUES (:code, :label, :sort_order, :is_active)
                """
            ),
            {"code": code, "label": label, "sort_order": int(sort_order), "is_active": True},
        )


def downgrade() -> None:
    # Shared reference values are used by multiple modules; keep them in place.
    return
