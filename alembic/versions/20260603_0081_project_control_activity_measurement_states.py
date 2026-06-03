"""Add project control aggregate activity measurement states.

Revision ID: 20260603_0081
Revises: 20260603_0080
Create Date: 2026-06-03
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20260603_0081"
down_revision = "20260603_0080"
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
    table_name = "project_control_activity_measurement_states"
    if _table_exists(inspector, table_name):
        return

    op.create_table(
        table_name,
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("project_code", sa.String(length=50), nullable=False),
        sa.Column("discipline_code", sa.String(length=20), nullable=False),
        sa.Column("measurement_key", sa.String(length=255), nullable=False),
        sa.Column("work_package", sa.String(length=64), nullable=True),
        sa.Column("activity_code", sa.String(length=64), nullable=True),
        sa.Column("activity_title", sa.String(length=255), nullable=True),
        sa.Column("supervisor_unit", sa.String(length=64), nullable=True),
        sa.Column("supervisor_today_quantity", sa.Float(), nullable=True),
        sa.Column("supervisor_cumulative_quantity", sa.Float(), nullable=True),
        sa.Column("supervisor_approved_quantity", sa.Float(), nullable=True),
        sa.Column("supervisor_pms_step_code", sa.String(length=64), nullable=True),
        sa.Column("supervisor_pms_step_title", sa.String(length=255), nullable=True),
        sa.Column("supervisor_pms_step_weight_pct", sa.Float(), nullable=True),
        sa.Column("verified_progress_pct", sa.Float(), nullable=True),
        sa.Column("qc_status", sa.String(length=32), nullable=True),
        sa.Column("qc_at", sa.DateTime(), nullable=True),
        sa.Column("qc_by_user_id", sa.Integer(), nullable=True),
        sa.Column("qc_note", sa.Text(), nullable=True),
        sa.Column("measurement_status", sa.String(length=32), nullable=True),
        sa.Column("measurement_updated_at", sa.DateTime(), nullable=True),
        sa.Column("measurement_updated_by_user_id", sa.Integer(), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["measurement_updated_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["qc_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "project_code",
            "discipline_code",
            "measurement_key",
            name="uq_project_control_activity_measurement_state_key",
        ),
    )
    op.create_index("ix_project_control_activity_measurement_states_project_code", table_name, ["project_code"])
    op.create_index("ix_project_control_activity_measurement_states_discipline_code", table_name, ["discipline_code"])
    op.create_index("ix_project_control_activity_measurement_states_measurement_key", table_name, ["measurement_key"])
    op.create_index("ix_project_control_activity_measurement_states_work_package", table_name, ["work_package"])
    op.create_index("ix_project_control_activity_measurement_states_activity_code", table_name, ["activity_code"])
    op.create_index("ix_project_control_activity_measurement_states_qc_by_user_id", table_name, ["qc_by_user_id"])
    op.create_index(
        "ix_project_control_activity_measurement_states_measurement_updated_by_user_id",
        table_name,
        ["measurement_updated_by_user_id"],
    )
    op.create_index("ix_pc_activity_measurement_states_scope", table_name, ["project_code", "discipline_code", "work_package"])
    op.create_index("ix_pc_activity_measurement_states_activity", table_name, ["activity_code"])
    op.create_index("ix_pc_activity_measurement_states_status", table_name, ["measurement_status", "qc_status"])


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    table_name = "project_control_activity_measurement_states"
    if not _table_exists(inspector, table_name):
        return
    for index_name in [
        "ix_pc_activity_measurement_states_status",
        "ix_pc_activity_measurement_states_activity",
        "ix_pc_activity_measurement_states_scope",
        "ix_project_control_activity_measurement_states_measurement_updated_by_user_id",
        "ix_project_control_activity_measurement_states_qc_by_user_id",
        "ix_project_control_activity_measurement_states_activity_code",
        "ix_project_control_activity_measurement_states_work_package",
        "ix_project_control_activity_measurement_states_measurement_key",
        "ix_project_control_activity_measurement_states_discipline_code",
        "ix_project_control_activity_measurement_states_project_code",
    ]:
        if _index_exists(inspector, table_name, index_name):
            op.drop_index(index_name, table_name=table_name)
    op.drop_table(table_name)
