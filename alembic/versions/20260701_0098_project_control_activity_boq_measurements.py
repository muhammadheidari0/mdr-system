"""Add BOQ-level project control activity measurements."""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20260701_0098"
down_revision = "20260701_0097"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "project_control_activity_boq_measurements",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("project_code", sa.String(length=50), nullable=False),
        sa.Column("discipline_code", sa.String(length=20), nullable=False),
        sa.Column("measurement_key", sa.String(length=255), nullable=False),
        sa.Column("work_package", sa.String(length=64), nullable=True),
        sa.Column("activity_code", sa.String(length=64), nullable=True),
        sa.Column("activity_title", sa.String(length=255), nullable=True),
        sa.Column("payment_contract_item_id", sa.Integer(), nullable=False),
        sa.Column("specialist_approved_quantity", sa.Float(), nullable=True),
        sa.Column("specialist_approved_at", sa.DateTime(), nullable=True),
        sa.Column("specialist_approved_by_user_id", sa.Integer(), nullable=True),
        sa.Column("supervisor_approved_quantity", sa.Float(), nullable=True),
        sa.Column("supervisor_approved_at", sa.DateTime(), nullable=True),
        sa.Column("supervisor_approved_by_user_id", sa.Integer(), nullable=True),
        sa.Column("status_code", sa.String(length=32), nullable=False, server_default="PENDING"),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(
            ["payment_contract_item_id"],
            ["payment_contract_items.id"],
            name="fk_pc_activity_boq_measurements_item",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["specialist_approved_by_user_id"],
            ["users.id"],
            name="fk_pc_activity_boq_measurements_specialist_user",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["supervisor_approved_by_user_id"],
            ["users.id"],
            name="fk_pc_activity_boq_measurements_supervisor_user",
            ondelete="SET NULL",
        ),
        sa.UniqueConstraint(
            "project_code",
            "discipline_code",
            "measurement_key",
            "payment_contract_item_id",
            name="uq_pc_activity_boq_measurement_key_item",
        ),
    )
    op.create_index(
        "ix_pc_activity_boq_measurements_scope",
        "project_control_activity_boq_measurements",
        ["project_code", "discipline_code", "measurement_key"],
    )
    op.create_index(
        "ix_pc_activity_boq_measurements_item",
        "project_control_activity_boq_measurements",
        ["payment_contract_item_id"],
    )
    op.create_index(
        "ix_pc_activity_boq_measurements_status",
        "project_control_activity_boq_measurements",
        ["status_code"],
    )
    op.create_index(
        "ix_pc_activity_boq_measurements_project_code",
        "project_control_activity_boq_measurements",
        ["project_code"],
    )
    op.create_index(
        "ix_pc_activity_boq_measurements_discipline_code",
        "project_control_activity_boq_measurements",
        ["discipline_code"],
    )
    op.create_index(
        "ix_pc_activity_boq_measurements_measurement_key",
        "project_control_activity_boq_measurements",
        ["measurement_key"],
    )
    op.create_index(
        "ix_pc_activity_boq_measurements_work_package",
        "project_control_activity_boq_measurements",
        ["work_package"],
    )
    op.create_index(
        "ix_pc_activity_boq_measurements_activity_code",
        "project_control_activity_boq_measurements",
        ["activity_code"],
    )
    op.create_index(
        "ix_pc_activity_boq_measurements_specialist_approved_by_user_id",
        "project_control_activity_boq_measurements",
        ["specialist_approved_by_user_id"],
    )
    op.create_index(
        "ix_pc_activity_boq_measurements_supervisor_approved_by_user_id",
        "project_control_activity_boq_measurements",
        ["supervisor_approved_by_user_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_pc_activity_boq_measurements_supervisor_approved_by_user_id",
        table_name="project_control_activity_boq_measurements",
    )
    op.drop_index(
        "ix_pc_activity_boq_measurements_specialist_approved_by_user_id",
        table_name="project_control_activity_boq_measurements",
    )
    op.drop_index("ix_pc_activity_boq_measurements_activity_code", table_name="project_control_activity_boq_measurements")
    op.drop_index("ix_pc_activity_boq_measurements_work_package", table_name="project_control_activity_boq_measurements")
    op.drop_index("ix_pc_activity_boq_measurements_measurement_key", table_name="project_control_activity_boq_measurements")
    op.drop_index("ix_pc_activity_boq_measurements_discipline_code", table_name="project_control_activity_boq_measurements")
    op.drop_index("ix_pc_activity_boq_measurements_project_code", table_name="project_control_activity_boq_measurements")
    op.drop_index("ix_pc_activity_boq_measurements_status", table_name="project_control_activity_boq_measurements")
    op.drop_index("ix_pc_activity_boq_measurements_item", table_name="project_control_activity_boq_measurements")
    op.drop_index("ix_pc_activity_boq_measurements_scope", table_name="project_control_activity_boq_measurements")
    op.drop_table("project_control_activity_boq_measurements")
