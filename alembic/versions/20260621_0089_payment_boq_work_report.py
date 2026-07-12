"""Add payment BOQ work report infrastructure.

Revision ID: 20260621_0089
Revises: 20260615_0088
Create Date: 2026-06-21
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20260621_0089"
down_revision = "20260615_0088"
branch_labels = None
depends_on = None


def _table_exists(inspector: sa.Inspector, table_name: str) -> bool:
    return table_name in inspector.get_table_names()


def _column_exists(inspector: sa.Inspector, table_name: str, column_name: str) -> bool:
    if not _table_exists(inspector, table_name):
        return False
    return column_name in {column["name"] for column in inspector.get_columns(table_name)}


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if not _table_exists(inspector, "payment_contract_items"):
        op.create_table(
            "payment_contract_items",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("project_code", sa.String(length=50), sa.ForeignKey("projects.code", ondelete="CASCADE"), nullable=False),
            sa.Column("organization_id", sa.Integer(), sa.ForeignKey("organizations.id", ondelete="SET NULL"), nullable=True),
            sa.Column("organization_contract_id", sa.Integer(), sa.ForeignKey("organization_contracts.id", ondelete="SET NULL"), nullable=True),
            sa.Column("item_code", sa.String(length=64), nullable=False),
            sa.Column("title", sa.String(length=255), nullable=False),
            sa.Column("description", sa.Text(), nullable=True),
            sa.Column("unit", sa.String(length=64), nullable=True),
            sa.Column("contract_quantity", sa.Float(), nullable=True),
            sa.Column("unit_rate", sa.Float(), nullable=True),
            sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
            sa.UniqueConstraint("project_code", "organization_contract_id", "item_code", name="uq_payment_contract_items_project_contract_code"),
        )
        op.create_index("ix_payment_contract_items_project_contract", "payment_contract_items", ["project_code", "organization_contract_id", "is_active"])
        op.create_index("ix_payment_contract_items_org", "payment_contract_items", ["organization_id"])
        op.create_index("ix_payment_contract_items_code", "payment_contract_items", ["item_code"])

    if not _column_exists(inspector, "site_log_activity_catalog", "payment_contract_item_id"):
        op.add_column("site_log_activity_catalog", sa.Column("payment_contract_item_id", sa.Integer(), nullable=True))
        op.create_foreign_key(
            "fk_site_log_activity_catalog_payment_contract_item_id",
            "site_log_activity_catalog",
            "payment_contract_items",
            ["payment_contract_item_id"],
            ["id"],
            ondelete="SET NULL",
        )
        op.create_index(
            "ix_site_log_activity_catalog_payment_item",
            "site_log_activity_catalog",
            ["payment_contract_item_id"],
        )

    if not _table_exists(inspector, "payment_statements"):
        op.create_table(
            "payment_statements",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("statement_no", sa.String(length=128), nullable=True),
            sa.Column("project_code", sa.String(length=50), sa.ForeignKey("projects.code", ondelete="SET NULL"), nullable=True),
            sa.Column("organization_id", sa.Integer(), sa.ForeignKey("organizations.id", ondelete="SET NULL"), nullable=True),
            sa.Column("organization_contract_id", sa.Integer(), sa.ForeignKey("organization_contracts.id", ondelete="SET NULL"), nullable=True),
            sa.Column("period_from", sa.DateTime(), nullable=True),
            sa.Column("period_to", sa.DateTime(), nullable=True),
            sa.Column("status_code", sa.String(length=32), nullable=False, server_default="RESERVED"),
            sa.Column("contractor_submitted_by_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("submitted_at", sa.DateTime(), nullable=True),
            sa.Column("consultant_reviewed_by_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("consultant_reviewed_at", sa.DateTime(), nullable=True),
            sa.Column("gross_amount", sa.Float(), nullable=True),
            sa.Column("note", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
            sa.UniqueConstraint("statement_no", name="uq_payment_statements_statement_no"),
        )
        op.create_index("ix_payment_statements_statement_no", "payment_statements", ["statement_no"], unique=True)
        op.create_index("ix_payment_statements_scope", "payment_statements", ["project_code", "organization_contract_id", "status_code"])
        op.create_index("ix_payment_statements_org", "payment_statements", ["organization_id"])

    if not _table_exists(inspector, "payment_statement_lines"):
        op.create_table(
            "payment_statement_lines",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("statement_id", sa.Integer(), sa.ForeignKey("payment_statements.id", ondelete="CASCADE"), nullable=False),
            sa.Column("payment_contract_item_id", sa.Integer(), sa.ForeignKey("payment_contract_items.id", ondelete="SET NULL"), nullable=True),
            sa.Column("activity_catalog_id", sa.Integer(), sa.ForeignKey("site_log_activity_catalog.id", ondelete="SET NULL"), nullable=True),
            sa.Column("activity_code", sa.String(length=64), nullable=True),
            sa.Column("activity_title", sa.String(length=255), nullable=True),
            sa.Column("item_code", sa.String(length=64), nullable=True),
            sa.Column("item_title", sa.String(length=255), nullable=True),
            sa.Column("unit", sa.String(length=64), nullable=True),
            sa.Column("contract_quantity", sa.Float(), nullable=True),
            sa.Column("unit_rate", sa.Float(), nullable=True),
            sa.Column("contractor_cumulative_quantity", sa.Float(), nullable=True),
            sa.Column("contractor_period_quantity", sa.Float(), nullable=True),
            sa.Column("consultant_verified_quantity", sa.Float(), nullable=True),
            sa.Column("gross_amount", sa.Float(), nullable=True),
            sa.Column("note", sa.Text(), nullable=True),
            sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
        )
        op.create_index("ix_payment_statement_lines_statement_id", "payment_statement_lines", ["statement_id"])
        op.create_index("ix_payment_statement_lines_statement_sort", "payment_statement_lines", ["statement_id", "sort_order"])
        op.create_index("ix_payment_statement_lines_payment_item", "payment_statement_lines", ["payment_contract_item_id"])
        op.create_index("ix_payment_statement_lines_activity", "payment_statement_lines", ["activity_catalog_id"])


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if _table_exists(inspector, "payment_statement_lines"):
        op.drop_table("payment_statement_lines")
    if _table_exists(inspector, "payment_statements"):
        op.drop_table("payment_statements")
    if _column_exists(inspector, "site_log_activity_catalog", "payment_contract_item_id"):
        op.drop_index("ix_site_log_activity_catalog_payment_item", table_name="site_log_activity_catalog")
        op.drop_constraint(
            "fk_site_log_activity_catalog_payment_contract_item_id",
            "site_log_activity_catalog",
            type_="foreignkey",
        )
        op.drop_column("site_log_activity_catalog", "payment_contract_item_id")
    if _table_exists(inspector, "payment_contract_items"):
        op.drop_table("payment_contract_items")
