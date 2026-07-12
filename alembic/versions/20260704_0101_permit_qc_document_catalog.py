"""Add Permit/QC document catalog settings.

Revision ID: 20260704_0101
Revises: 20260704_0100
Create Date: 2026-07-04
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20260704_0101"
down_revision = "20260704_0100"
branch_labels = None
depends_on = None


def _table_names() -> set[str]:
    return set(sa.inspect(op.get_bind()).get_table_names())


def upgrade() -> None:
    if "permit_qc_document_catalog_items" in _table_names():
        return
    op.create_table(
        "permit_qc_document_catalog_items",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("label", sa.String(length=255), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_by_id", sa.Integer(), nullable=True),
        sa.Column("updated_by_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["created_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["updated_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("code", name="uq_permit_qc_document_catalog_items_code"),
    )
    op.create_index(
        "ix_permit_qc_document_catalog_items_code",
        "permit_qc_document_catalog_items",
        ["code"],
    )
    op.create_index(
        "ix_permit_qc_document_catalog_items_active_sort",
        "permit_qc_document_catalog_items",
        ["is_active", "sort_order"],
    )
    op.create_index(
        "ix_permit_qc_document_catalog_items_created_by_id",
        "permit_qc_document_catalog_items",
        ["created_by_id"],
    )
    op.create_index(
        "ix_permit_qc_document_catalog_items_updated_by_id",
        "permit_qc_document_catalog_items",
        ["updated_by_id"],
    )


def downgrade() -> None:
    if "permit_qc_document_catalog_items" not in _table_names():
        return
    op.drop_table("permit_qc_document_catalog_items")
