"""Add two-stage project control measurement fields."""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20260630_0096"
down_revision = "20260628_0095"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "project_control_activity_measurement_states",
        sa.Column("specialist_approved_quantity", sa.Float(), nullable=True),
    )
    op.add_column(
        "project_control_activity_measurement_states",
        sa.Column("specialist_approved_at", sa.DateTime(), nullable=True),
    )
    op.add_column(
        "project_control_activity_measurement_states",
        sa.Column("specialist_approved_by_user_id", sa.Integer(), nullable=True),
    )
    op.add_column(
        "project_control_activity_measurement_states",
        sa.Column("supervisor_approved_at", sa.DateTime(), nullable=True),
    )
    op.add_column(
        "project_control_activity_measurement_states",
        sa.Column("supervisor_approved_by_user_id", sa.Integer(), nullable=True),
    )
    op.create_foreign_key(
        "fk_pc_activity_measurement_states_specialist_approved_by",
        "project_control_activity_measurement_states",
        "users",
        ["specialist_approved_by_user_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_foreign_key(
        "fk_pc_activity_measurement_states_supervisor_approved_by",
        "project_control_activity_measurement_states",
        "users",
        ["supervisor_approved_by_user_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        "ix_pc_activity_measure_states_specialist_approved_by",
        "project_control_activity_measurement_states",
        ["specialist_approved_by_user_id"],
    )
    op.create_index(
        "ix_pc_activity_measure_states_supervisor_approved_by",
        "project_control_activity_measurement_states",
        ["supervisor_approved_by_user_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_pc_activity_measure_states_supervisor_approved_by",
        table_name="project_control_activity_measurement_states",
    )
    op.drop_index(
        "ix_pc_activity_measure_states_specialist_approved_by",
        table_name="project_control_activity_measurement_states",
    )
    op.drop_constraint(
        "fk_pc_activity_measurement_states_supervisor_approved_by",
        "project_control_activity_measurement_states",
        type_="foreignkey",
    )
    op.drop_constraint(
        "fk_pc_activity_measurement_states_specialist_approved_by",
        "project_control_activity_measurement_states",
        type_="foreignkey",
    )
    op.drop_column("project_control_activity_measurement_states", "supervisor_approved_by_user_id")
    op.drop_column("project_control_activity_measurement_states", "supervisor_approved_at")
    op.drop_column("project_control_activity_measurement_states", "specialist_approved_by_user_id")
    op.drop_column("project_control_activity_measurement_states", "specialist_approved_at")
    op.drop_column("project_control_activity_measurement_states", "specialist_approved_quantity")
