"""Add PMS unlock rules for payment BOQ items.

Revision ID: 20260728_0107
Revises: 20260714_0106
Create Date: 2026-07-28
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "20260728_0107"
down_revision: Union[str, None] = "20260714_0106"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "payment_contract_item_pms_rules",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("payment_contract_item_id", sa.Integer(), nullable=False),
        sa.Column("pms_template_id", sa.Integer(), nullable=True),
        sa.Column("pms_template_code", sa.String(length=64), nullable=False),
        sa.Column("pms_template_title", sa.String(length=255), nullable=True),
        sa.Column("pms_template_version", sa.Integer(), nullable=True),
        sa.Column("unlock_step_code", sa.String(length=64), nullable=False),
        sa.Column("unlock_step_title", sa.String(length=255), nullable=True),
        sa.Column("unlock_step_sort_order", sa.Integer(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_by_user_id", sa.Integer(), nullable=True),
        sa.Column("updated_by_user_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["payment_contract_item_id"], ["payment_contract_items.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["pms_template_id"], ["site_log_pms_templates.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["updated_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_payment_contract_item_pms_rules_item_active",
        "payment_contract_item_pms_rules",
        ["payment_contract_item_id", "is_active"],
    )
    op.create_index(
        "ix_payment_contract_item_pms_rules_template_step",
        "payment_contract_item_pms_rules",
        ["pms_template_id", "unlock_step_code"],
    )
    op.create_index(
        op.f("ix_payment_contract_item_pms_rules_payment_contract_item_id"),
        "payment_contract_item_pms_rules",
        ["payment_contract_item_id"],
    )
    op.create_index(
        op.f("ix_payment_contract_item_pms_rules_pms_template_id"),
        "payment_contract_item_pms_rules",
        ["pms_template_id"],
    )

    op.add_column("payment_statement_line_sources", sa.Column("pms_rule_id", sa.Integer(), nullable=True))
    op.add_column("payment_statement_line_sources", sa.Column("pms_mapping_id", sa.Integer(), nullable=True))
    op.add_column("payment_statement_line_sources", sa.Column("pms_template_code", sa.String(length=64), nullable=True))
    op.add_column("payment_statement_line_sources", sa.Column("pms_template_title", sa.String(length=255), nullable=True))
    op.add_column("payment_statement_line_sources", sa.Column("pms_template_version", sa.Integer(), nullable=True))
    op.add_column("payment_statement_line_sources", sa.Column("pms_step_code", sa.String(length=64), nullable=True))
    op.add_column("payment_statement_line_sources", sa.Column("pms_step_title", sa.String(length=255), nullable=True))
    op.add_column("payment_statement_line_sources", sa.Column("pms_gate_status", sa.String(length=32), nullable=True))
    op.create_foreign_key(
        "fk_payment_statement_line_sources_pms_rule_id",
        "payment_statement_line_sources",
        "payment_contract_item_pms_rules",
        ["pms_rule_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_foreign_key(
        "fk_payment_statement_line_sources_pms_mapping_id",
        "payment_statement_line_sources",
        "site_log_activity_pms_mappings",
        ["pms_mapping_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        op.f("ix_payment_statement_line_sources_pms_rule_id"),
        "payment_statement_line_sources",
        ["pms_rule_id"],
    )
    op.create_index(
        op.f("ix_payment_statement_line_sources_pms_mapping_id"),
        "payment_statement_line_sources",
        ["pms_mapping_id"],
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_payment_statement_line_sources_pms_mapping_id"), table_name="payment_statement_line_sources")
    op.drop_index(op.f("ix_payment_statement_line_sources_pms_rule_id"), table_name="payment_statement_line_sources")
    op.drop_constraint(
        "fk_payment_statement_line_sources_pms_mapping_id",
        "payment_statement_line_sources",
        type_="foreignkey",
    )
    op.drop_constraint(
        "fk_payment_statement_line_sources_pms_rule_id",
        "payment_statement_line_sources",
        type_="foreignkey",
    )
    op.drop_column("payment_statement_line_sources", "pms_gate_status")
    op.drop_column("payment_statement_line_sources", "pms_step_title")
    op.drop_column("payment_statement_line_sources", "pms_step_code")
    op.drop_column("payment_statement_line_sources", "pms_template_version")
    op.drop_column("payment_statement_line_sources", "pms_template_title")
    op.drop_column("payment_statement_line_sources", "pms_template_code")
    op.drop_column("payment_statement_line_sources", "pms_mapping_id")
    op.drop_column("payment_statement_line_sources", "pms_rule_id")

    op.drop_index(op.f("ix_payment_contract_item_pms_rules_pms_template_id"), table_name="payment_contract_item_pms_rules")
    op.drop_index(
        op.f("ix_payment_contract_item_pms_rules_payment_contract_item_id"),
        table_name="payment_contract_item_pms_rules",
    )
    op.drop_index("ix_payment_contract_item_pms_rules_template_step", table_name="payment_contract_item_pms_rules")
    op.drop_index("ix_payment_contract_item_pms_rules_item_active", table_name="payment_contract_item_pms_rules")
    op.drop_table("payment_contract_item_pms_rules")
