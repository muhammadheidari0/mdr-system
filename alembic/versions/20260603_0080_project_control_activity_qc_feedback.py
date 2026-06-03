"""Add project control activity QC feedback table.

Revision ID: 20260603_0080
Revises: 20260603_0079
Create Date: 2026-06-03
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20260603_0080"
down_revision = "20260603_0079"
branch_labels = None
depends_on = None


def _table_exists(inspector: sa.Inspector, table_name: str) -> bool:
    return table_name in inspector.get_table_names()


def _index_exists(inspector: sa.Inspector, table_name: str, index_name: str) -> bool:
    if not _table_exists(inspector, table_name):
        return False
    return index_name in {index["name"] for index in inspector.get_indexes(table_name)}


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if _table_exists(inspector, "project_control_activity_qc_feedback"):
        return

    op.create_table(
        "project_control_activity_qc_feedback",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("activity_row_id", sa.Integer(), nullable=False),
        sa.Column("permit_id", sa.Integer(), nullable=False),
        sa.Column("permit_station_id", sa.Integer(), nullable=False),
        sa.Column("project_code", sa.String(length=50), nullable=False),
        sa.Column("discipline_code", sa.String(length=20), nullable=False),
        sa.Column("work_package", sa.String(length=64), nullable=False),
        sa.Column("activity_code", sa.String(length=64), nullable=True),
        sa.Column("activity_title", sa.String(length=255), nullable=True),
        sa.Column("status_code", sa.String(length=32), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("created_by_id", sa.Integer(), nullable=True),
        sa.Column("updated_by_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["activity_row_id"], ["site_log_activity_rows.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["created_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["permit_id"], ["permit_qc_permits.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["permit_station_id"], ["permit_qc_permit_stations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["updated_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "activity_row_id",
            "permit_station_id",
            name="uq_project_control_activity_qc_feedback_row_station",
        ),
    )
    op.create_index(
        "ix_project_control_activity_qc_feedback_activity_row_id",
        "project_control_activity_qc_feedback",
        ["activity_row_id"],
    )
    op.create_index("ix_pc_activity_qc_feedback_permit", "project_control_activity_qc_feedback", ["permit_id"])
    op.create_index("ix_pc_activity_qc_feedback_station", "project_control_activity_qc_feedback", ["permit_station_id"])
    op.create_index(
        "ix_pc_activity_qc_feedback_scope",
        "project_control_activity_qc_feedback",
        ["project_code", "discipline_code", "work_package"],
    )
    op.create_index("ix_pc_activity_qc_feedback_status", "project_control_activity_qc_feedback", ["status_code"])
    op.create_index(
        "ix_project_control_activity_qc_feedback_project_code",
        "project_control_activity_qc_feedback",
        ["project_code"],
    )
    op.create_index(
        "ix_project_control_activity_qc_feedback_discipline_code",
        "project_control_activity_qc_feedback",
        ["discipline_code"],
    )
    op.create_index(
        "ix_project_control_activity_qc_feedback_work_package",
        "project_control_activity_qc_feedback",
        ["work_package"],
    )
    op.create_index(
        "ix_project_control_activity_qc_feedback_activity_code",
        "project_control_activity_qc_feedback",
        ["activity_code"],
    )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    table_name = "project_control_activity_qc_feedback"
    if not _table_exists(inspector, table_name):
        return
    for index_name in [
        "ix_project_control_activity_qc_feedback_activity_code",
        "ix_project_control_activity_qc_feedback_work_package",
        "ix_project_control_activity_qc_feedback_discipline_code",
        "ix_project_control_activity_qc_feedback_project_code",
        "ix_pc_activity_qc_feedback_status",
        "ix_pc_activity_qc_feedback_scope",
        "ix_pc_activity_qc_feedback_station",
        "ix_pc_activity_qc_feedback_permit",
        "ix_project_control_activity_qc_feedback_activity_row_id",
    ]:
        if _index_exists(inspector, table_name, index_name):
            op.drop_index(index_name, table_name=table_name)
    op.drop_table(table_name)
