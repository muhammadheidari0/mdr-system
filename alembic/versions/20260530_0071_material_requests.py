"""Add contractor material request workflow.

Revision ID: 20260530_0071
Revises: 20260521_0070
Create Date: 2026-05-30
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20260530_0071"
down_revision = "20260521_0070"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "material_request_sequences",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("project_code", sa.String(length=50), nullable=False),
        sa.Column("request_kind", sa.String(length=64), nullable=False),
        sa.Column("request_date", sa.DateTime(), nullable=False),
        sa.Column("next_value", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint(
            "project_code",
            "request_kind",
            "request_date",
            name="uq_material_request_sequence_scope",
        ),
    )
    op.create_index("ix_material_request_sequences_project_code", "material_request_sequences", ["project_code"])
    op.create_index("ix_material_request_sequences_request_kind", "material_request_sequences", ["request_kind"])
    op.create_index("ix_material_request_sequences_request_date", "material_request_sequences", ["request_date"])

    op.create_table(
        "material_requests",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("request_no", sa.String(length=128), nullable=False),
        sa.Column("request_kind", sa.String(length=64), nullable=False, server_default="ISSUE_TO_CONTRACTOR"),
        sa.Column("status_code", sa.String(length=32), nullable=False, server_default="DRAFT"),
        sa.Column("review_result_code", sa.String(length=32), nullable=True),
        sa.Column("priority", sa.String(length=32), nullable=False, server_default="NORMAL"),
        sa.Column("request_date", sa.DateTime(), nullable=False),
        sa.Column("project_code", sa.String(length=50), nullable=False),
        sa.Column("discipline_code", sa.String(length=20), nullable=True),
        sa.Column("organization_id", sa.Integer(), nullable=False),
        sa.Column("organization_contract_id", sa.Integer(), nullable=True),
        sa.Column("contract_number", sa.String(length=128), nullable=True),
        sa.Column("contract_subject", sa.String(length=500), nullable=True),
        sa.Column("contract_block", sa.String(length=255), nullable=True),
        sa.Column("approver_org_id", sa.Integer(), nullable=True),
        sa.Column("recipient_org_id", sa.Integer(), nullable=True),
        sa.Column("warehouse_name", sa.String(length=255), nullable=True),
        sa.Column("site_block", sa.String(length=255), nullable=True),
        sa.Column("category", sa.String(length=128), nullable=True),
        sa.Column("main_group", sa.String(length=255), nullable=True),
        sa.Column("subgroup", sa.String(length=255), nullable=True),
        sa.Column("contractor_note", sa.Text(), nullable=True),
        sa.Column("reviewer_note", sa.Text(), nullable=True),
        sa.Column("attachment_checks_json", sa.Text(), nullable=True),
        sa.Column("signatures_json", sa.Text(), nullable=True),
        sa.Column("created_by_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("submitted_by_id", sa.Integer(), nullable=True),
        sa.Column("submitted_at", sa.DateTime(), nullable=True),
        sa.Column("responded_by_id", sa.Integer(), nullable=True),
        sa.Column("responded_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["approver_org_id"], ["organizations.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["created_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["discipline_code"], ["disciplines.code"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["organization_contract_id"], ["organization_contracts.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["project_code"], ["projects.code"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["recipient_org_id"], ["organizations.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["responded_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["review_result_code"], ["review_results.code"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["submitted_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.UniqueConstraint("request_no", name="uq_material_requests_request_no"),
    )
    op.create_index("ix_material_requests_request_no", "material_requests", ["request_no"])
    op.create_index("ix_material_requests_status_code", "material_requests", ["status_code"])
    op.create_index("ix_material_requests_project_code", "material_requests", ["project_code"])
    op.create_index("ix_material_requests_discipline_code", "material_requests", ["discipline_code"])
    op.create_index("ix_material_requests_organization_id", "material_requests", ["organization_id"])
    op.create_index("ix_material_requests_organization_contract_id", "material_requests", ["organization_contract_id"])
    op.create_index("ix_material_requests_approver_org_id", "material_requests", ["approver_org_id"])
    op.create_index("ix_material_requests_recipient_org_id", "material_requests", ["recipient_org_id"])
    op.create_index("ix_material_requests_project_status", "material_requests", ["project_code", "status_code"])
    op.create_index("ix_material_requests_org_status", "material_requests", ["organization_id", "status_code"])
    op.create_index("ix_material_requests_approver_status", "material_requests", ["approver_org_id", "status_code"])
    op.create_index("ix_material_requests_kind_status", "material_requests", ["request_kind", "status_code"])
    op.create_index("ix_material_requests_date", "material_requests", ["request_date"])

    op.create_table(
        "material_request_items",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("request_id", sa.Integer(), nullable=False),
        sa.Column("material_code", sa.String(length=64), nullable=True),
        sa.Column("standard_description", sa.Text(), nullable=True),
        sa.Column("technical_specs", sa.Text(), nullable=True),
        sa.Column("unit", sa.String(length=64), nullable=True),
        sa.Column("requested_quantity", sa.Float(), nullable=True),
        sa.Column("approved_quantity", sa.Float(), nullable=True),
        sa.Column("need_by_date", sa.DateTime(), nullable=True),
        sa.Column("usage_location", sa.String(length=255), nullable=True),
        sa.Column("work_package", sa.String(length=128), nullable=True),
        sa.Column("review_result_code", sa.String(length=32), nullable=True),
        sa.Column("review_note", sa.Text(), nullable=True),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.ForeignKeyConstraint(["request_id"], ["material_requests.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["review_result_code"], ["review_results.code"], ondelete="SET NULL"),
    )
    op.create_index("ix_material_request_items_request_id", "material_request_items", ["request_id"])
    op.create_index("ix_material_request_items_request_sort", "material_request_items", ["request_id", "sort_order"])
    op.create_index("ix_material_request_items_material_code", "material_request_items", ["material_code"])

    op.create_table(
        "material_request_attachments",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("request_id", sa.Integer(), nullable=False),
        sa.Column("file_name", sa.String(length=255), nullable=False),
        sa.Column("stored_path", sa.String(length=1024), nullable=False),
        sa.Column("file_kind", sa.String(length=20), nullable=False, server_default="attachment"),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("mime_type", sa.String(length=128), nullable=True),
        sa.Column("detected_mime", sa.String(length=128), nullable=True),
        sa.Column("validation_status", sa.String(length=32), nullable=True),
        sa.Column("sha256", sa.String(length=64), nullable=True),
        sa.Column("size_bytes", sa.Integer(), nullable=True),
        sa.Column("uploaded_by_id", sa.Integer(), nullable=True),
        sa.Column("uploaded_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["request_id"], ["material_requests.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["uploaded_by_id"], ["users.id"], ondelete="SET NULL"),
    )
    op.create_index("ix_material_request_attachments_request_id", "material_request_attachments", ["request_id"])
    op.create_index(
        "ix_material_request_attachments_request_uploaded_at",
        "material_request_attachments",
        ["request_id", "uploaded_at"],
    )
    op.create_index("ix_material_request_attachments_validation_status", "material_request_attachments", ["validation_status"])
    op.create_index("ix_material_request_attachments_sha256", "material_request_attachments", ["sha256"])

    op.create_table(
        "material_request_comments",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("request_id", sa.Integer(), nullable=False),
        sa.Column("comment_text", sa.Text(), nullable=False),
        sa.Column("comment_type", sa.String(length=32), nullable=False, server_default="comment"),
        sa.Column("created_by_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["created_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["request_id"], ["material_requests.id"], ondelete="CASCADE"),
    )
    op.create_index("ix_material_request_comments_request_id", "material_request_comments", ["request_id"])
    op.create_index(
        "ix_material_request_comments_request_created_at",
        "material_request_comments",
        ["request_id", "created_at"],
    )

    op.create_table(
        "material_request_status_logs",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("request_id", sa.Integer(), nullable=False),
        sa.Column("from_status", sa.String(length=32), nullable=True),
        sa.Column("to_status", sa.String(length=32), nullable=False),
        sa.Column("changed_by_id", sa.Integer(), nullable=True),
        sa.Column("changed_at", sa.DateTime(), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(["changed_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["request_id"], ["material_requests.id"], ondelete="CASCADE"),
    )
    op.create_index("ix_material_request_status_logs_request_id", "material_request_status_logs", ["request_id"])
    op.create_index(
        "ix_material_request_status_logs_request_changed_at",
        "material_request_status_logs",
        ["request_id", "changed_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_material_request_status_logs_request_changed_at", table_name="material_request_status_logs")
    op.drop_index("ix_material_request_status_logs_request_id", table_name="material_request_status_logs")
    op.drop_table("material_request_status_logs")

    op.drop_index("ix_material_request_comments_request_created_at", table_name="material_request_comments")
    op.drop_index("ix_material_request_comments_request_id", table_name="material_request_comments")
    op.drop_table("material_request_comments")

    op.drop_index("ix_material_request_attachments_sha256", table_name="material_request_attachments")
    op.drop_index("ix_material_request_attachments_validation_status", table_name="material_request_attachments")
    op.drop_index("ix_material_request_attachments_request_uploaded_at", table_name="material_request_attachments")
    op.drop_index("ix_material_request_attachments_request_id", table_name="material_request_attachments")
    op.drop_table("material_request_attachments")

    op.drop_index("ix_material_request_items_material_code", table_name="material_request_items")
    op.drop_index("ix_material_request_items_request_sort", table_name="material_request_items")
    op.drop_index("ix_material_request_items_request_id", table_name="material_request_items")
    op.drop_table("material_request_items")

    op.drop_index("ix_material_requests_date", table_name="material_requests")
    op.drop_index("ix_material_requests_kind_status", table_name="material_requests")
    op.drop_index("ix_material_requests_approver_status", table_name="material_requests")
    op.drop_index("ix_material_requests_org_status", table_name="material_requests")
    op.drop_index("ix_material_requests_project_status", table_name="material_requests")
    op.drop_index("ix_material_requests_recipient_org_id", table_name="material_requests")
    op.drop_index("ix_material_requests_approver_org_id", table_name="material_requests")
    op.drop_index("ix_material_requests_organization_contract_id", table_name="material_requests")
    op.drop_index("ix_material_requests_organization_id", table_name="material_requests")
    op.drop_index("ix_material_requests_discipline_code", table_name="material_requests")
    op.drop_index("ix_material_requests_project_code", table_name="material_requests")
    op.drop_index("ix_material_requests_status_code", table_name="material_requests")
    op.drop_index("ix_material_requests_request_no", table_name="material_requests")
    op.drop_table("material_requests")

    op.drop_index("ix_material_request_sequences_request_date", table_name="material_request_sequences")
    op.drop_index("ix_material_request_sequences_request_kind", table_name="material_request_sequences")
    op.drop_index("ix_material_request_sequences_project_code", table_name="material_request_sequences")
    op.drop_table("material_request_sequences")
