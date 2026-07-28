"""Add permit QC activity scope selections.

Revision ID: 20260713_0105
Revises: 20260712_0104
Create Date: 2026-07-13
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20260713_0105"
down_revision = "20260712_0104"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "permit_qc_permit_activity_scopes",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("permit_id", sa.Integer(), nullable=False),
        sa.Column("activity_catalog_id", sa.Integer(), nullable=True),
        sa.Column("activity_code", sa.String(length=64), nullable=False),
        sa.Column("activity_title", sa.String(length=255), nullable=True),
        sa.Column("project_code", sa.String(length=50), nullable=True),
        sa.Column("organization_id", sa.Integer(), nullable=True),
        sa.Column("organization_contract_id", sa.Integer(), nullable=True),
        sa.Column("work_package", sa.String(length=64), nullable=True),
        sa.Column("block_label", sa.String(length=255), nullable=True),
        sa.Column("floor_label", sa.String(length=64), nullable=True),
        sa.Column("default_unit", sa.String(length=64), nullable=True),
        sa.Column("default_quantity", sa.Float(), nullable=True),
        sa.Column("default_location", sa.String(length=255), nullable=True),
        sa.Column("direction_location", sa.String(length=255), nullable=True),
        sa.Column("contractor_selected", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("consultant_selected", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("contractor_selected_by_id", sa.Integer(), nullable=True),
        sa.Column("contractor_selected_at", sa.DateTime(), nullable=True),
        sa.Column("consultant_selected_by_id", sa.Integer(), nullable=True),
        sa.Column("consultant_selected_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["activity_catalog_id"], ["site_log_activity_catalog.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["consultant_selected_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["contractor_selected_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["organization_contract_id"], ["organization_contracts.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["permit_id"], ["permit_qc_permits.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("permit_id", "activity_catalog_id", name="uq_permit_qc_activity_scope_permit_catalog"),
    )
    op.create_index("ix_permit_qc_activity_scope_catalog", "permit_qc_permit_activity_scopes", ["activity_catalog_id"])
    op.create_index("ix_permit_qc_activity_scope_permit", "permit_qc_permit_activity_scopes", ["permit_id"])
    op.create_index(
        "ix_permit_qc_activity_scope_work",
        "permit_qc_permit_activity_scopes",
        ["project_code", "work_package", "floor_label"],
    )
    op.create_index(
        "ix_permit_qc_activity_scope_org",
        "permit_qc_permit_activity_scopes",
        ["organization_id", "organization_contract_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_permit_qc_activity_scope_org", table_name="permit_qc_permit_activity_scopes")
    op.drop_index("ix_permit_qc_activity_scope_work", table_name="permit_qc_permit_activity_scopes")
    op.drop_index("ix_permit_qc_activity_scope_permit", table_name="permit_qc_permit_activity_scopes")
    op.drop_index("ix_permit_qc_activity_scope_catalog", table_name="permit_qc_permit_activity_scopes")
    op.drop_table("permit_qc_permit_activity_scopes")
