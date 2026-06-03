"""Add preparer organization fields to MDR documents.

Revision ID: 20260531_0073
Revises: 20260530_0072
Create Date: 2026-05-31
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20260531_0073"
down_revision = "20260530_0072"
branch_labels = None
depends_on = None


def _columns() -> set[str]:
    inspector = sa.inspect(op.get_bind())
    return {str(column.get("name") or "") for column in inspector.get_columns("mdr_documents")}


def _indexes() -> set[str]:
    inspector = sa.inspect(op.get_bind())
    return {str(index.get("name") or "") for index in inspector.get_indexes("mdr_documents")}


def upgrade() -> None:
    existing = _columns()
    with op.batch_alter_table("mdr_documents") as batch_op:
        if "preparer_org_id" not in existing:
            batch_op.add_column(
                sa.Column(
                    "preparer_org_id",
                    sa.Integer(),
                    sa.ForeignKey("organizations.id", ondelete="SET NULL"),
                    nullable=True,
                )
            )
        if "preparer_org_code" not in existing:
            batch_op.add_column(sa.Column("preparer_org_code", sa.String(length=64), nullable=True))

    existing_indexes = _indexes()
    if "ix_mdr_documents_preparer_org_id" not in existing_indexes:
        op.create_index("ix_mdr_documents_preparer_org_id", "mdr_documents", ["preparer_org_id"])
    if "ix_mdr_documents_preparer_org_code" not in existing_indexes:
        op.create_index("ix_mdr_documents_preparer_org_code", "mdr_documents", ["preparer_org_code"])


def downgrade() -> None:
    existing_indexes = _indexes()
    if "ix_mdr_documents_preparer_org_code" in existing_indexes:
        op.drop_index("ix_mdr_documents_preparer_org_code", table_name="mdr_documents")
    if "ix_mdr_documents_preparer_org_id" in existing_indexes:
        op.drop_index("ix_mdr_documents_preparer_org_id", table_name="mdr_documents")

    existing = _columns()
    with op.batch_alter_table("mdr_documents") as batch_op:
        if "preparer_org_code" in existing:
            batch_op.drop_column("preparer_org_code")
        if "preparer_org_id" in existing:
            batch_op.drop_column("preparer_org_id")
