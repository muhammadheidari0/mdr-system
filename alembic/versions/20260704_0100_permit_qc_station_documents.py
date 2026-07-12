"""Add Permit/QC station document requirements.

Revision ID: 20260704_0100
Revises: 20260703_0099
Create Date: 2026-07-04
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20260704_0100"
down_revision = "20260703_0099"
branch_labels = None
depends_on = None


def _table_names() -> set[str]:
    return set(sa.inspect(op.get_bind()).get_table_names())


def _column_names(table_name: str) -> set[str]:
    inspector = sa.inspect(op.get_bind())
    if table_name not in inspector.get_table_names():
        return set()
    return {column["name"] for column in inspector.get_columns(table_name)}


def _index_names(table_name: str) -> set[str]:
    inspector = sa.inspect(op.get_bind())
    if table_name not in inspector.get_table_names():
        return set()
    return {index["name"] for index in inspector.get_indexes(table_name)}


def upgrade() -> None:
    tables = _table_names()
    if "permit_qc_template_stations" in tables and "permit_qc_template_station_documents" not in tables:
        op.create_table(
            "permit_qc_template_station_documents",
            sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
            sa.Column("station_id", sa.Integer(), nullable=False),
            sa.Column("document_code", sa.String(length=64), nullable=False),
            sa.Column("document_label", sa.String(length=255), nullable=False),
            sa.Column("is_required", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
            sa.ForeignKeyConstraint(["station_id"], ["permit_qc_template_stations.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint(
                "station_id",
                "document_code",
                name="uq_permit_qc_template_station_document_code",
            ),
        )
        op.create_index(
            "ix_permit_qc_template_station_documents_station_sort",
            "permit_qc_template_station_documents",
            ["station_id", "sort_order"],
        )
        op.create_index(
            "ix_permit_qc_template_station_documents_station_id",
            "permit_qc_template_station_documents",
            ["station_id"],
        )

    tables = _table_names()
    if "permit_qc_permit_stations" in tables and "permit_qc_permit_station_documents" not in tables:
        op.create_table(
            "permit_qc_permit_station_documents",
            sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
            sa.Column("permit_station_id", sa.Integer(), nullable=False),
            sa.Column("template_document_id", sa.Integer(), nullable=True),
            sa.Column("document_code", sa.String(length=64), nullable=False),
            sa.Column("document_label", sa.String(length=255), nullable=False),
            sa.Column("is_required", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
            sa.ForeignKeyConstraint(["permit_station_id"], ["permit_qc_permit_stations.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(
                ["template_document_id"],
                ["permit_qc_template_station_documents.id"],
                ondelete="SET NULL",
            ),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint(
                "permit_station_id",
                "document_code",
                name="uq_permit_qc_permit_station_document_code",
            ),
        )
        op.create_index(
            "ix_permit_qc_permit_station_documents_station_sort",
            "permit_qc_permit_station_documents",
            ["permit_station_id", "sort_order"],
        )
        op.create_index(
            "ix_permit_qc_permit_station_documents_permit_station_id",
            "permit_qc_permit_station_documents",
            ["permit_station_id"],
        )
        op.create_index(
            "ix_permit_qc_permit_station_documents_template_document_id",
            "permit_qc_permit_station_documents",
            ["template_document_id"],
        )

    if "permit_qc_permit_attachments" in _table_names():
        attachment_columns = _column_names("permit_qc_permit_attachments")
        if "station_id" not in attachment_columns:
            op.add_column("permit_qc_permit_attachments", sa.Column("station_id", sa.Integer(), nullable=True))
            op.create_index(
                "ix_permit_qc_permit_attachments_station_id",
                "permit_qc_permit_attachments",
                ["station_id"],
            )
            op.create_foreign_key(
                "fk_permit_qc_permit_attachments_station_id",
                "permit_qc_permit_attachments",
                "permit_qc_permit_stations",
                ["station_id"],
                ["id"],
                ondelete="SET NULL",
            )
        if "station_document_id" not in attachment_columns:
            op.add_column(
                "permit_qc_permit_attachments",
                sa.Column("station_document_id", sa.Integer(), nullable=True),
            )
            op.create_index(
                "ix_permit_qc_permit_attachments_station_document_id",
                "permit_qc_permit_attachments",
                ["station_document_id"],
            )
            op.create_foreign_key(
                "fk_permit_qc_permit_attachments_station_document_id",
                "permit_qc_permit_attachments",
                "permit_qc_permit_station_documents",
                ["station_document_id"],
                ["id"],
                ondelete="SET NULL",
            )


def downgrade() -> None:
    if "permit_qc_permit_attachments" in _table_names():
        attachment_columns = _column_names("permit_qc_permit_attachments")
        indexes = _index_names("permit_qc_permit_attachments")
        if "station_document_id" in attachment_columns:
            op.drop_constraint(
                "fk_permit_qc_permit_attachments_station_document_id",
                "permit_qc_permit_attachments",
                type_="foreignkey",
            )
            if "ix_permit_qc_permit_attachments_station_document_id" in indexes:
                op.drop_index(
                    "ix_permit_qc_permit_attachments_station_document_id",
                    table_name="permit_qc_permit_attachments",
                )
            op.drop_column("permit_qc_permit_attachments", "station_document_id")
        attachment_columns = _column_names("permit_qc_permit_attachments")
        indexes = _index_names("permit_qc_permit_attachments")
        if "station_id" in attachment_columns:
            op.drop_constraint(
                "fk_permit_qc_permit_attachments_station_id",
                "permit_qc_permit_attachments",
                type_="foreignkey",
            )
            if "ix_permit_qc_permit_attachments_station_id" in indexes:
                op.drop_index("ix_permit_qc_permit_attachments_station_id", table_name="permit_qc_permit_attachments")
            op.drop_column("permit_qc_permit_attachments", "station_id")

    if "permit_qc_permit_station_documents" in _table_names():
        op.drop_table("permit_qc_permit_station_documents")

    if "permit_qc_template_station_documents" in _table_names():
        op.drop_table("permit_qc_template_station_documents")
