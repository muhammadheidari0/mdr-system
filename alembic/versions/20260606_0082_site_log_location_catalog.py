"""Add project-scoped site log location catalog.

Revision ID: 20260606_0082
Revises: 20260603_0081
Create Date: 2026-06-06
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20260606_0082"
down_revision = "20260603_0081"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "site_log_location_catalog" in inspector.get_table_names():
        return

    op.create_table(
        "site_log_location_catalog",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("project_code", sa.String(length=50), nullable=False),
        sa.Column("code", sa.String(length=32), nullable=False),
        sa.Column("label", sa.String(length=255), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.ForeignKeyConstraint(["project_code"], ["projects.code"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_code", "code", name="uq_site_log_location_catalog_project_code"),
    )
    op.create_index("ix_site_log_location_catalog_project", "site_log_location_catalog", ["project_code"])
    op.create_index("ix_site_log_location_catalog_code", "site_log_location_catalog", ["code"])


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "site_log_location_catalog" in inspector.get_table_names():
        op.drop_table("site_log_location_catalog")
