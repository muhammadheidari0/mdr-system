"""Allow multiple payment BOQ items per activity catalog row."""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20260701_0097"
down_revision = "20260630_0096"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "site_log_activity_payment_items",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("activity_catalog_id", sa.Integer(), nullable=False),
        sa.Column("payment_contract_item_id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(
            ["activity_catalog_id"],
            ["site_log_activity_catalog.id"],
            name="fk_site_log_activity_payment_items_activity",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["payment_contract_item_id"],
            ["payment_contract_items.id"],
            name="fk_site_log_activity_payment_items_item",
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint(
            "activity_catalog_id",
            "payment_contract_item_id",
            name="uq_site_log_activity_payment_items_activity_item",
        ),
    )
    op.create_index(
        "ix_site_log_activity_payment_items_activity",
        "site_log_activity_payment_items",
        ["activity_catalog_id"],
    )
    op.create_index(
        "ix_site_log_activity_payment_items_item",
        "site_log_activity_payment_items",
        ["payment_contract_item_id"],
    )
    op.execute(
        """
        INSERT INTO site_log_activity_payment_items (activity_catalog_id, payment_contract_item_id)
        SELECT id, payment_contract_item_id
        FROM site_log_activity_catalog
        WHERE payment_contract_item_id IS NOT NULL
        ON CONFLICT (activity_catalog_id, payment_contract_item_id) DO NOTHING
        """
    )


def downgrade() -> None:
    op.drop_index("ix_site_log_activity_payment_items_item", table_name="site_log_activity_payment_items")
    op.drop_index("ix_site_log_activity_payment_items_activity", table_name="site_log_activity_payment_items")
    op.drop_table("site_log_activity_payment_items")
