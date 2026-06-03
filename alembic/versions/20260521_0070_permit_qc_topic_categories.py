"""Add category fields to Permit/QC topics.

Revision ID: 20260521_0070
Revises: 20260520_0069
Create Date: 2026-05-21
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20260521_0070"
down_revision = "20260520_0069"
branch_labels = None
depends_on = None


def upgrade() -> None:
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    columns = {str(column.get("name") or "") for column in inspector.get_columns("permit_qc_topics")}
    indexes = {str(index.get("name") or "") for index in inspector.get_indexes("permit_qc_topics")}

    missing_columns = []
    if "category_code" not in columns:
        missing_columns.append(sa.Column("category_code", sa.String(length=64), nullable=True))
    if "category_label" not in columns:
        missing_columns.append(sa.Column("category_label", sa.String(length=255), nullable=True))
    if missing_columns:
        with op.batch_alter_table("permit_qc_topics") as batch_op:
            for column in missing_columns:
                batch_op.add_column(column)

    op.execute(
        """
        UPDATE permit_qc_topics
        SET
            category_code = CASE
                WHEN UPPER(code) IN ('CIVIL', 'CONCRETE', 'REBAR') THEN 'CIVIL'
                WHEN UPPER(code) = 'SAFETY' THEN 'SAFETY'
                WHEN UPPER(code) = 'INSTALLATION' THEN 'INSTALLATION'
                WHEN UPPER(code) = 'COMMISSIONING' THEN 'COMMISSIONING'
                ELSE 'GENERAL'
            END,
            category_label = CASE
                WHEN UPPER(code) IN ('CIVIL', 'CONCRETE', 'REBAR') THEN 'ابنیه'
                WHEN UPPER(code) = 'SAFETY' THEN 'ایمنی'
                WHEN UPPER(code) = 'INSTALLATION' THEN 'نصب'
                WHEN UPPER(code) = 'COMMISSIONING' THEN 'راه‌اندازی'
                ELSE 'عمومی'
            END
        WHERE category_code IS NULL OR TRIM(category_code) = ''
        """
    )

    with op.batch_alter_table("permit_qc_topics") as batch_op:
        batch_op.alter_column("category_code", existing_type=sa.String(length=64), nullable=False)
        batch_op.alter_column("category_label", existing_type=sa.String(length=255), nullable=False)
        if "ix_permit_qc_topics_category_active_sort" not in indexes:
            batch_op.create_index(
                "ix_permit_qc_topics_category_active_sort",
                ["category_code", "is_active", "sort_order"],
                unique=False,
            )


def downgrade() -> None:
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    columns = {str(column.get("name") or "") for column in inspector.get_columns("permit_qc_topics")}
    indexes = {str(index.get("name") or "") for index in inspector.get_indexes("permit_qc_topics")}
    with op.batch_alter_table("permit_qc_topics") as batch_op:
        if "ix_permit_qc_topics_category_active_sort" in indexes:
            batch_op.drop_index("ix_permit_qc_topics_category_active_sort")
        if "category_label" in columns:
            batch_op.drop_column("category_label")
        if "category_code" in columns:
            batch_op.drop_column("category_code")
