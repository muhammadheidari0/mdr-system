"""Add RFI/NCR audience and approval-route applicability.

Revision ID: 20260601_0077
Revises: 20260531_0076
Create Date: 2026-06-01
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20260601_0077"
down_revision = "20260531_0076"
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

    if _table_exists(inspector, "organization_approval_routes") and not _column_exists(
        inspector, "organization_approval_routes", "applies_to_comm_items"
    ):
        with op.batch_alter_table("organization_approval_routes") as batch_op:
            batch_op.add_column(
                sa.Column(
                    "applies_to_comm_items",
                    sa.Boolean(),
                    nullable=False,
                    server_default=sa.true(),
                )
            )

    if _table_exists(inspector, "comm_items") and not _column_exists(inspector, "comm_items", "audience_org_id"):
        with op.batch_alter_table("comm_items") as batch_op:
            batch_op.add_column(sa.Column("audience_org_id", sa.Integer(), nullable=True))
            batch_op.create_foreign_key(
                "fk_comm_items_audience_org_id_organizations",
                "organizations",
                ["audience_org_id"],
                ["id"],
                ondelete="SET NULL",
            )
        op.create_index("ix_comm_items_audience_org_id", "comm_items", ["audience_org_id"], unique=False)
        bind.execute(sa.text("UPDATE comm_items SET audience_org_id = recipient_org_id WHERE audience_org_id IS NULL"))


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if _table_exists(inspector, "comm_items") and _column_exists(inspector, "comm_items", "audience_org_id"):
        indexes = {index["name"] for index in inspector.get_indexes("comm_items")}
        if "ix_comm_items_audience_org_id" in indexes:
            op.drop_index("ix_comm_items_audience_org_id", table_name="comm_items")
        with op.batch_alter_table("comm_items") as batch_op:
            batch_op.drop_column("audience_org_id")

    if _table_exists(inspector, "organization_approval_routes") and _column_exists(
        inspector, "organization_approval_routes", "applies_to_comm_items"
    ):
        with op.batch_alter_table("organization_approval_routes") as batch_op:
            batch_op.drop_column("applies_to_comm_items")
