"""Add floor link to site log location catalog.

Revision ID: 20260703_0099
Revises: 20260701_0098
Create Date: 2026-07-03
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20260703_0099"
down_revision = "20260701_0098"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "site_log_location_catalog" not in inspector.get_table_names():
        return

    columns = {column["name"] for column in inspector.get_columns("site_log_location_catalog")}
    if "floor_code" not in columns:
        op.add_column("site_log_location_catalog", sa.Column("floor_code", sa.String(length=20), nullable=True))
        op.create_index("ix_site_log_location_catalog_floor", "site_log_location_catalog", ["floor_code"])
        op.create_foreign_key(
            "fk_site_log_location_catalog_floor_code",
            "site_log_location_catalog",
            "levels",
            ["floor_code"],
            ["code"],
            ondelete="SET NULL",
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "site_log_location_catalog" not in inspector.get_table_names():
        return

    columns = {column["name"] for column in inspector.get_columns("site_log_location_catalog")}
    if "floor_code" in columns:
        op.drop_constraint("fk_site_log_location_catalog_floor_code", "site_log_location_catalog", type_="foreignkey")
        op.drop_index("ix_site_log_location_catalog_floor", table_name="site_log_location_catalog")
        op.drop_column("site_log_location_catalog", "floor_code")
