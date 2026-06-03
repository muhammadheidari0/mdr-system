"""Separate permit QC contractor and consultant routing.

Revision ID: 20260520_0068
Revises: 20260519_0067
Create Date: 2026-05-20
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20260520_0068"
down_revision = "20260519_0067"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "organization_approval_routes",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("contractor_org_id", sa.Integer(), nullable=False),
        sa.Column("approver_org_id", sa.Integer(), nullable=False),
        sa.Column("project_code", sa.String(length=50), nullable=True),
        sa.Column("organization_contract_id", sa.Integer(), nullable=True),
        sa.Column("applies_to_permit_qc", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("applies_to_site_log", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("is_default", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["contractor_org_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["approver_org_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["project_code"], ["projects.code"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["organization_contract_id"], ["organization_contracts.id"], ondelete="SET NULL"),
        sa.UniqueConstraint(
            "contractor_org_id",
            "approver_org_id",
            "project_code",
            "organization_contract_id",
            name="uq_org_approval_route_scope",
        ),
    )
    op.create_index(
        "ix_org_approval_routes_contractor",
        "organization_approval_routes",
        ["contractor_org_id", "is_active", "sort_order"],
        unique=False,
    )
    op.create_index(
        "ix_org_approval_routes_approver",
        "organization_approval_routes",
        ["approver_org_id", "is_active"],
        unique=False,
    )
    op.create_index("ix_org_approval_routes_project", "organization_approval_routes", ["project_code"], unique=False)
    op.create_index(
        "ix_org_approval_routes_contract",
        "organization_approval_routes",
        ["organization_contract_id"],
        unique=False,
    )

    op.create_table(
        "permit_qc_sequences",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("project_code", sa.String(length=50), nullable=False),
        sa.Column("sequence_date", sa.Date(), nullable=False),
        sa.Column("next_value", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["project_code"], ["projects.code"], ondelete="CASCADE"),
        sa.UniqueConstraint("project_code", "sequence_date", name="uq_permit_qc_sequences_project_date"),
    )
    op.create_index(
        "ix_permit_qc_sequences_project_date",
        "permit_qc_sequences",
        ["project_code", "sequence_date"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_permit_qc_sequences_project_date", table_name="permit_qc_sequences")
    op.drop_table("permit_qc_sequences")

    op.drop_index("ix_org_approval_routes_contract", table_name="organization_approval_routes")
    op.drop_index("ix_org_approval_routes_project", table_name="organization_approval_routes")
    op.drop_index("ix_org_approval_routes_approver", table_name="organization_approval_routes")
    op.drop_index("ix_org_approval_routes_contractor", table_name="organization_approval_routes")
    op.drop_table("organization_approval_routes")
