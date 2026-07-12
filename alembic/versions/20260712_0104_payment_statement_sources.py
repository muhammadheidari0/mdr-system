"""Add payment statement source traceability.

Revision ID: 20260712_0104
Revises: 20260710_0104
Create Date: 2026-07-12
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20260712_0104"
down_revision = "20260710_0104"
branch_labels = None
depends_on = None


def _table_exists(inspector: sa.Inspector, name: str) -> bool:
    return name in inspector.get_table_names()


def _column_exists(inspector: sa.Inspector, table: str, column: str) -> bool:
    if not _table_exists(inspector, table):
        return False
    return column in {item["name"] for item in inspector.get_columns(table)}


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    line_columns = [
        ("previous_cumulative_quantity", sa.Column("previous_cumulative_quantity", sa.Float(), nullable=True)),
        ("period_quantity", sa.Column("period_quantity", sa.Float(), nullable=True)),
        ("cumulative_quantity", sa.Column("cumulative_quantity", sa.Float(), nullable=True)),
        ("period_gross_amount", sa.Column("period_gross_amount", sa.Float(), nullable=True)),
        ("cumulative_gross_amount", sa.Column("cumulative_gross_amount", sa.Float(), nullable=True)),
        ("source_count", sa.Column("source_count", sa.Integer(), nullable=False, server_default="0")),
    ]
    for name, column in line_columns:
        if not _column_exists(inspector, "payment_statement_lines", name):
            op.add_column("payment_statement_lines", column)

    if not _table_exists(inspector, "payment_statement_line_sources"):
        op.create_table(
            "payment_statement_line_sources",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column(
                "statement_line_id",
                sa.Integer(),
                sa.ForeignKey("payment_statement_lines.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column(
                "boq_measurement_id",
                sa.Integer(),
                sa.ForeignKey("project_control_activity_boq_measurements.id", ondelete="SET NULL"),
                nullable=True,
            ),
            sa.Column(
                "measurement_state_id",
                sa.Integer(),
                sa.ForeignKey("project_control_activity_measurement_states.id", ondelete="SET NULL"),
                nullable=True,
            ),
            sa.Column("project_code", sa.String(length=50), nullable=False),
            sa.Column("discipline_code", sa.String(length=20), nullable=False),
            sa.Column("measurement_key", sa.String(length=255), nullable=False),
            sa.Column("work_package", sa.String(length=64), nullable=True),
            sa.Column("activity_code", sa.String(length=64), nullable=True),
            sa.Column("activity_title", sa.String(length=255), nullable=True),
            sa.Column(
                "payment_contract_item_id",
                sa.Integer(),
                sa.ForeignKey("payment_contract_items.id", ondelete="SET NULL"),
                nullable=True,
            ),
            sa.Column("supervisor_approved_quantity", sa.Float(), nullable=True),
            sa.Column("unit_rate", sa.Float(), nullable=True),
            sa.Column("gross_amount", sa.Float(), nullable=True),
            sa.Column("verified_at", sa.DateTime(), nullable=True),
            sa.Column("verified_by_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
        )
        op.create_index("ix_payment_statement_line_sources_line", "payment_statement_line_sources", ["statement_line_id"])
        op.create_index(
            "ix_payment_statement_line_sources_source",
            "payment_statement_line_sources",
            ["project_code", "discipline_code", "measurement_key", "payment_contract_item_id"],
        )
        op.create_index(
            "ix_payment_statement_line_sources_boq_measurement",
            "payment_statement_line_sources",
            ["boq_measurement_id"],
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if _table_exists(inspector, "payment_statement_line_sources"):
        op.drop_table("payment_statement_line_sources")

    for column in (
        "source_count",
        "cumulative_gross_amount",
        "period_gross_amount",
        "cumulative_quantity",
        "period_quantity",
        "previous_cumulative_quantity",
    ):
        if _column_exists(inspector, "payment_statement_lines", column):
            op.drop_column("payment_statement_lines", column)
