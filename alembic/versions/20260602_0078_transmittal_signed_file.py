"""Add signed file metadata to transmittals.

Revision ID: 20260602_0078
Revises: 20260601_0077
Create Date: 2026-06-02
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20260602_0078"
down_revision = "20260601_0077"
branch_labels = None
depends_on = None


def _table_exists(inspector: sa.Inspector, table_name: str) -> bool:
    return table_name in inspector.get_table_names()


def _column_exists(inspector: sa.Inspector, table_name: str, column_name: str) -> bool:
    if not _table_exists(inspector, table_name):
        return False
    return column_name in {column["name"] for column in inspector.get_columns(table_name)}


def _foreign_key_exists(inspector: sa.Inspector, table_name: str, constraint_name: str) -> bool:
    if not _table_exists(inspector, table_name):
        return False
    return constraint_name in {item.get("name") for item in inspector.get_foreign_keys(table_name)}


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not _table_exists(inspector, "transmittals"):
        return

    with op.batch_alter_table("transmittals") as batch_op:
        if not _column_exists(inspector, "transmittals", "signed_file_name"):
            batch_op.add_column(sa.Column("signed_file_name", sa.String(length=255), nullable=True))
        if not _column_exists(inspector, "transmittals", "signed_file_path"):
            batch_op.add_column(sa.Column("signed_file_path", sa.String(length=1024), nullable=True))
        if not _column_exists(inspector, "transmittals", "signed_file_mime_type"):
            batch_op.add_column(sa.Column("signed_file_mime_type", sa.String(length=255), nullable=True))
        if not _column_exists(inspector, "transmittals", "signed_file_detected_mime"):
            batch_op.add_column(sa.Column("signed_file_detected_mime", sa.String(length=255), nullable=True))
        if not _column_exists(inspector, "transmittals", "signed_file_sha256"):
            batch_op.add_column(sa.Column("signed_file_sha256", sa.String(length=64), nullable=True))
        if not _column_exists(inspector, "transmittals", "signed_file_size_bytes"):
            batch_op.add_column(sa.Column("signed_file_size_bytes", sa.BigInteger(), nullable=True))
        if not _column_exists(inspector, "transmittals", "signed_file_uploaded_by_id"):
            batch_op.add_column(sa.Column("signed_file_uploaded_by_id", sa.Integer(), nullable=True))
        if not _column_exists(inspector, "transmittals", "signed_file_uploaded_by_name"):
            batch_op.add_column(sa.Column("signed_file_uploaded_by_name", sa.String(length=255), nullable=True))
        if not _column_exists(inspector, "transmittals", "signed_file_uploaded_at"):
            batch_op.add_column(sa.Column("signed_file_uploaded_at", sa.DateTime(), nullable=True))
        if _table_exists(inspector, "users") and not _foreign_key_exists(
            inspector, "transmittals", "fk_transmittals_signed_file_uploaded_by_id_users"
        ):
            batch_op.create_foreign_key(
                "fk_transmittals_signed_file_uploaded_by_id_users",
                "users",
                ["signed_file_uploaded_by_id"],
                ["id"],
                ondelete="SET NULL",
            )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not _table_exists(inspector, "transmittals"):
        return

    columns = [
        "signed_file_uploaded_at",
        "signed_file_uploaded_by_name",
        "signed_file_uploaded_by_id",
        "signed_file_size_bytes",
        "signed_file_sha256",
        "signed_file_detected_mime",
        "signed_file_mime_type",
        "signed_file_path",
        "signed_file_name",
    ]
    with op.batch_alter_table("transmittals") as batch_op:
        if _foreign_key_exists(inspector, "transmittals", "fk_transmittals_signed_file_uploaded_by_id_users"):
            batch_op.drop_constraint("fk_transmittals_signed_file_uploaded_by_id_users", type_="foreignkey")
        for column_name in columns:
            if _column_exists(inspector, "transmittals", column_name):
                batch_op.drop_column(column_name)
