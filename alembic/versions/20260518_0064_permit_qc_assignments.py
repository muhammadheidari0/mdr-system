"""Add permit QC template assignments and control item catalog.

Revision ID: 20260518_0064
Revises: 20260518_0063
Create Date: 2026-05-18 00:00:00
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20260518_0064"
down_revision = "20260518_0063"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "permit_qc_control_items",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("label", sa.String(length=255), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("check_type", sa.String(length=32), nullable=False, server_default="BOOLEAN"),
        sa.Column("is_required", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_by_id", sa.Integer(), nullable=True),
        sa.Column("updated_by_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["created_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["updated_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.UniqueConstraint("code", name="uq_permit_qc_control_items_code"),
    )
    op.create_index("ix_permit_qc_control_items_code", "permit_qc_control_items", ["code"], unique=False)
    op.create_index(
        "ix_permit_qc_control_items_active_sort",
        "permit_qc_control_items",
        ["is_active", "sort_order"],
        unique=False,
    )

    op.create_table(
        "permit_qc_template_assignments",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("template_id", sa.Integer(), nullable=False),
        sa.Column("project_code", sa.String(length=50), nullable=True),
        sa.Column("discipline_code", sa.String(length=20), nullable=True),
        sa.Column("work_package", sa.String(length=64), nullable=True),
        sa.Column("contractor_org_id", sa.Integer(), nullable=True),
        sa.Column("organization_contract_id", sa.Integer(), nullable=True),
        sa.Column("priority", sa.Integer(), nullable=False, server_default="100"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_by_id", sa.Integer(), nullable=True),
        sa.Column("updated_by_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["template_id"], ["permit_qc_templates.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["project_code"], ["projects.code"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["discipline_code"], ["disciplines.code"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["contractor_org_id"], ["organizations.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["organization_contract_id"], ["organization_contracts.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["created_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["updated_by_id"], ["users.id"], ondelete="SET NULL"),
    )
    op.create_index(
        "ix_permit_qc_template_assignments_template_id",
        "permit_qc_template_assignments",
        ["template_id"],
        unique=False,
    )
    op.create_index(
        "ix_permit_qc_template_assignments_project_code",
        "permit_qc_template_assignments",
        ["project_code"],
        unique=False,
    )
    op.create_index(
        "ix_permit_qc_template_assignments_discipline_code",
        "permit_qc_template_assignments",
        ["discipline_code"],
        unique=False,
    )
    op.create_index(
        "ix_permit_qc_template_assignments_work_package",
        "permit_qc_template_assignments",
        ["work_package"],
        unique=False,
    )
    op.create_index(
        "ix_permit_qc_template_assignments_contractor_org_id",
        "permit_qc_template_assignments",
        ["contractor_org_id"],
        unique=False,
    )
    op.create_index(
        "ix_permit_qc_template_assignments_organization_contract_id",
        "permit_qc_template_assignments",
        ["organization_contract_id"],
        unique=False,
    )
    op.create_index(
        "ix_permit_qc_template_assignments_active_priority",
        "permit_qc_template_assignments",
        ["is_active", "priority"],
        unique=False,
    )
    op.create_index(
        "ix_permit_qc_template_assignments_scope",
        "permit_qc_template_assignments",
        ["project_code", "discipline_code", "work_package"],
        unique=False,
    )
    op.create_index(
        "ix_permit_qc_template_assignments_org_contract",
        "permit_qc_template_assignments",
        ["contractor_org_id", "organization_contract_id"],
        unique=False,
    )

    with op.batch_alter_table("permit_qc_template_checks") as batch_op:
        batch_op.add_column(sa.Column("control_item_id", sa.Integer(), nullable=True))
        batch_op.create_index("ix_permit_qc_template_checks_control_item_id", ["control_item_id"])
        batch_op.create_foreign_key(
            "fk_permit_qc_template_checks_control_item",
            "permit_qc_control_items",
            ["control_item_id"],
            ["id"],
            ondelete="SET NULL",
        )

    with op.batch_alter_table("permit_qc_permits") as batch_op:
        batch_op.add_column(sa.Column("template_assignment_id", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("organization_contract_id", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("work_package", sa.String(length=64), nullable=True))
        batch_op.add_column(sa.Column("contract_number", sa.String(length=128), nullable=True))
        batch_op.add_column(sa.Column("contract_subject", sa.String(length=500), nullable=True))
        batch_op.add_column(sa.Column("contract_block", sa.String(length=255), nullable=True))
        batch_op.create_index("ix_permit_qc_permits_template_assignment_id", ["template_assignment_id"])
        batch_op.create_index("ix_permit_qc_permits_organization_contract_id", ["organization_contract_id"])
        batch_op.create_index("ix_permit_qc_permits_work_package", ["work_package"])
        batch_op.create_foreign_key(
            "fk_permit_qc_permits_template_assignment",
            "permit_qc_template_assignments",
            ["template_assignment_id"],
            ["id"],
            ondelete="SET NULL",
        )
        batch_op.create_foreign_key(
            "fk_permit_qc_permits_organization_contract",
            "organization_contracts",
            ["organization_contract_id"],
            ["id"],
            ondelete="SET NULL",
        )

    with op.batch_alter_table("permit_qc_permit_checks") as batch_op:
        batch_op.add_column(sa.Column("control_item_id", sa.Integer(), nullable=True))
        batch_op.create_foreign_key(
            "fk_permit_qc_permit_checks_control_item",
            "permit_qc_control_items",
            ["control_item_id"],
            ["id"],
            ondelete="SET NULL",
        )


def downgrade() -> None:
    with op.batch_alter_table("permit_qc_permit_checks") as batch_op:
        batch_op.drop_constraint("fk_permit_qc_permit_checks_control_item", type_="foreignkey")
        batch_op.drop_column("control_item_id")

    with op.batch_alter_table("permit_qc_permits") as batch_op:
        batch_op.drop_constraint("fk_permit_qc_permits_organization_contract", type_="foreignkey")
        batch_op.drop_constraint("fk_permit_qc_permits_template_assignment", type_="foreignkey")
        batch_op.drop_index("ix_permit_qc_permits_work_package")
        batch_op.drop_index("ix_permit_qc_permits_organization_contract_id")
        batch_op.drop_index("ix_permit_qc_permits_template_assignment_id")
        batch_op.drop_column("contract_block")
        batch_op.drop_column("contract_subject")
        batch_op.drop_column("contract_number")
        batch_op.drop_column("work_package")
        batch_op.drop_column("organization_contract_id")
        batch_op.drop_column("template_assignment_id")

    with op.batch_alter_table("permit_qc_template_checks") as batch_op:
        batch_op.drop_constraint("fk_permit_qc_template_checks_control_item", type_="foreignkey")
        batch_op.drop_index("ix_permit_qc_template_checks_control_item_id")
        batch_op.drop_column("control_item_id")

    op.drop_index("ix_permit_qc_template_assignments_org_contract", table_name="permit_qc_template_assignments")
    op.drop_index("ix_permit_qc_template_assignments_scope", table_name="permit_qc_template_assignments")
    op.drop_index("ix_permit_qc_template_assignments_active_priority", table_name="permit_qc_template_assignments")
    op.drop_index(
        "ix_permit_qc_template_assignments_organization_contract_id",
        table_name="permit_qc_template_assignments",
    )
    op.drop_index("ix_permit_qc_template_assignments_contractor_org_id", table_name="permit_qc_template_assignments")
    op.drop_index("ix_permit_qc_template_assignments_work_package", table_name="permit_qc_template_assignments")
    op.drop_index("ix_permit_qc_template_assignments_discipline_code", table_name="permit_qc_template_assignments")
    op.drop_index("ix_permit_qc_template_assignments_project_code", table_name="permit_qc_template_assignments")
    op.drop_index("ix_permit_qc_template_assignments_template_id", table_name="permit_qc_template_assignments")
    op.drop_table("permit_qc_template_assignments")

    op.drop_index("ix_permit_qc_control_items_active_sort", table_name="permit_qc_control_items")
    op.drop_index("ix_permit_qc_control_items_code", table_name="permit_qc_control_items")
    op.drop_table("permit_qc_control_items")
