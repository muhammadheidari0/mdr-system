"""Add material estimates.

Revision ID: 20260615_0088
Revises: 20260610_0087
Create Date: 2026-06-15
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20260615_0088"
down_revision = "20260610_0087"
branch_labels = None
depends_on = None


def _table_exists(inspector: sa.Inspector, table_name: str) -> bool:
    return table_name in inspector.get_table_names()


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if not _table_exists(inspector, "material_estimate_sequences"):
        op.create_table(
            "material_estimate_sequences",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("project_code", sa.String(length=50), nullable=False),
            sa.Column("estimate_date", sa.DateTime(), nullable=False),
            sa.Column("next_value", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
            sa.UniqueConstraint("project_code", "estimate_date", name="uq_material_estimate_sequence_scope"),
        )
        op.create_index("ix_material_estimate_sequences_project_code", "material_estimate_sequences", ["project_code"])
        op.create_index("ix_material_estimate_sequences_estimate_date", "material_estimate_sequences", ["estimate_date"])

    if not _table_exists(inspector, "material_estimates"):
        op.create_table(
            "material_estimates",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("estimate_no", sa.String(length=128), nullable=False),
            sa.Column("status_code", sa.String(length=32), nullable=False, server_default="DRAFT"),
            sa.Column("priority", sa.String(length=32), nullable=False, server_default="NORMAL"),
            sa.Column("estimate_date", sa.DateTime(), nullable=False),
            sa.Column("project_code", sa.String(length=50), sa.ForeignKey("projects.code", ondelete="CASCADE"), nullable=False),
            sa.Column("organization_id", sa.Integer(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
            sa.Column("organization_contract_id", sa.Integer(), sa.ForeignKey("organization_contracts.id", ondelete="SET NULL"), nullable=True),
            sa.Column("contract_number", sa.String(length=128), nullable=True),
            sa.Column("contract_subject", sa.String(length=500), nullable=True),
            sa.Column("contract_block", sa.String(length=255), nullable=True),
            sa.Column("approver_org_id", sa.Integer(), sa.ForeignKey("organizations.id", ondelete="SET NULL"), nullable=True),
            sa.Column("contractor_note", sa.Text(), nullable=True),
            sa.Column("reviewer_note", sa.Text(), nullable=True),
            sa.Column("created_by_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
            sa.Column("submitted_by_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("submitted_at", sa.DateTime(), nullable=True),
            sa.Column("approved_by_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("approved_at", sa.DateTime(), nullable=True),
            sa.UniqueConstraint("estimate_no", name="uq_material_estimates_estimate_no"),
        )
        op.create_index("ix_material_estimates_estimate_no", "material_estimates", ["estimate_no"], unique=True)
        op.create_index("ix_material_estimates_project_status", "material_estimates", ["project_code", "status_code"])
        op.create_index("ix_material_estimates_org_status", "material_estimates", ["organization_id", "status_code"])
        op.create_index("ix_material_estimates_approver_status", "material_estimates", ["approver_org_id", "status_code"])
        op.create_index("ix_material_estimates_date", "material_estimates", ["estimate_date"])

    if not _table_exists(inspector, "material_estimate_items"):
        op.create_table(
            "material_estimate_items",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("estimate_id", sa.Integer(), sa.ForeignKey("material_estimates.id", ondelete="CASCADE"), nullable=False),
            sa.Column("material_code", sa.String(length=64), nullable=True),
            sa.Column("category", sa.String(length=128), nullable=True),
            sa.Column("main_group", sa.String(length=255), nullable=True),
            sa.Column("technical_specs", sa.Text(), nullable=True),
            sa.Column("unit", sa.String(length=64), nullable=True),
            sa.Column("estimated_quantity", sa.Float(), nullable=True),
            sa.Column("approved_quantity", sa.Float(), nullable=True),
            sa.Column("need_by_date", sa.DateTime(), nullable=True),
            sa.Column("usage_block", sa.String(length=255), nullable=True),
            sa.Column("usage_location", sa.String(length=255), nullable=True),
            sa.Column("work_package", sa.String(length=128), nullable=True),
            sa.Column("review_note", sa.Text(), nullable=True),
            sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        )
        op.create_index("ix_material_estimate_items_estimate_id", "material_estimate_items", ["estimate_id"])
        op.create_index("ix_material_estimate_items_estimate_sort", "material_estimate_items", ["estimate_id", "sort_order"])
        op.create_index("ix_material_estimate_items_material_code", "material_estimate_items", ["material_code"])

    if not _table_exists(inspector, "material_estimate_comments"):
        op.create_table(
            "material_estimate_comments",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("estimate_id", sa.Integer(), sa.ForeignKey("material_estimates.id", ondelete="CASCADE"), nullable=False),
            sa.Column("comment_text", sa.Text(), nullable=False),
            sa.Column("comment_type", sa.String(length=32), nullable=False, server_default="comment"),
            sa.Column("created_by_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
        )
        op.create_index("ix_material_estimate_comments_estimate_id", "material_estimate_comments", ["estimate_id"])
        op.create_index("ix_material_estimate_comments_estimate_created_at", "material_estimate_comments", ["estimate_id", "created_at"])

    if not _table_exists(inspector, "material_estimate_attachments"):
        op.create_table(
            "material_estimate_attachments",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("estimate_id", sa.Integer(), sa.ForeignKey("material_estimates.id", ondelete="CASCADE"), nullable=False),
            sa.Column("file_name", sa.String(length=255), nullable=False),
            sa.Column("stored_path", sa.String(length=1024), nullable=False),
            sa.Column("file_kind", sa.String(length=20), nullable=False, server_default="attachment"),
            sa.Column("note", sa.Text(), nullable=True),
            sa.Column("mime_type", sa.String(length=128), nullable=True),
            sa.Column("detected_mime", sa.String(length=128), nullable=True),
            sa.Column("validation_status", sa.String(length=32), nullable=True),
            sa.Column("sha256", sa.String(length=64), nullable=True),
            sa.Column("size_bytes", sa.Integer(), nullable=True),
            sa.Column("uploaded_by_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("uploaded_at", sa.DateTime(), nullable=False),
        )
        op.create_index("ix_material_estimate_attachments_estimate_id", "material_estimate_attachments", ["estimate_id"])
        op.create_index("ix_material_estimate_attachments_estimate_uploaded_at", "material_estimate_attachments", ["estimate_id", "uploaded_at"])
        op.create_index("ix_material_estimate_attachments_validation_status", "material_estimate_attachments", ["validation_status"])
        op.create_index("ix_material_estimate_attachments_sha256", "material_estimate_attachments", ["sha256"])

    if not _table_exists(inspector, "material_estimate_status_logs"):
        op.create_table(
            "material_estimate_status_logs",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("estimate_id", sa.Integer(), sa.ForeignKey("material_estimates.id", ondelete="CASCADE"), nullable=False),
            sa.Column("from_status", sa.String(length=32), nullable=True),
            sa.Column("to_status", sa.String(length=32), nullable=False),
            sa.Column("changed_by_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("changed_at", sa.DateTime(), nullable=False),
            sa.Column("note", sa.Text(), nullable=True),
        )
        op.create_index("ix_material_estimate_status_logs_estimate_id", "material_estimate_status_logs", ["estimate_id"])
        op.create_index("ix_material_estimate_status_logs_estimate_changed_at", "material_estimate_status_logs", ["estimate_id", "changed_at"])


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    for table_name in (
        "material_estimate_status_logs",
        "material_estimate_attachments",
        "material_estimate_comments",
        "material_estimate_items",
        "material_estimates",
        "material_estimate_sequences",
    ):
        if _table_exists(inspector, table_name):
            op.drop_table(table_name)
