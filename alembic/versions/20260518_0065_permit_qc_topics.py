"""add permit qc topics

Revision ID: 20260518_0065
Revises: 20260518_0064
Create Date: 2026-05-18
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20260518_0065"
down_revision = "20260518_0064"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "permit_qc_topics",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("label", sa.String(length=255), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_by_id", sa.Integer(), nullable=True),
        sa.Column("updated_by_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["created_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["updated_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("code", name="uq_permit_qc_topics_code"),
    )
    op.create_index("ix_permit_qc_topics_code", "permit_qc_topics", ["code"], unique=False)
    op.create_index(
        "ix_permit_qc_topics_active_sort",
        "permit_qc_topics",
        ["is_active", "sort_order"],
        unique=False,
    )

    topics = sa.table(
        "permit_qc_topics",
        sa.column("code", sa.String()),
        sa.column("label", sa.String()),
        sa.column("description", sa.Text()),
        sa.column("sort_order", sa.Integer()),
        sa.column("is_active", sa.Boolean()),
    )
    op.bulk_insert(
        topics,
        [
            {"code": "CIVIL", "label": "Civil", "description": "General civil works", "sort_order": 10, "is_active": True},
            {"code": "CONCRETE", "label": "Concrete", "description": "Concrete works", "sort_order": 20, "is_active": True},
            {"code": "REBAR", "label": "Rebar", "description": "Rebar and reinforcement", "sort_order": 30, "is_active": True},
            {"code": "SAFETY", "label": "Safety", "description": "Safety controls", "sort_order": 40, "is_active": True},
            {"code": "INSTALLATION", "label": "Installation", "description": "Installation works", "sort_order": 50, "is_active": True},
            {"code": "COMMISSIONING", "label": "Commissioning", "description": "Commissioning and handover", "sort_order": 60, "is_active": True},
        ],
    )

    with op.batch_alter_table("permit_qc_templates") as batch_op:
        batch_op.add_column(sa.Column("topic_code", sa.String(length=64), nullable=True))
        batch_op.create_index("ix_permit_qc_templates_topic", ["topic_code"])

    with op.batch_alter_table("permit_qc_template_stations") as batch_op:
        batch_op.add_column(sa.Column("topic_code", sa.String(length=64), nullable=True))
        batch_op.create_index("ix_permit_qc_template_stations_topic_code", ["topic_code"])

    with op.batch_alter_table("permit_qc_control_items") as batch_op:
        batch_op.add_column(sa.Column("topic_code", sa.String(length=64), nullable=True))
        batch_op.create_index("ix_permit_qc_control_items_topic_code", ["topic_code"])

    with op.batch_alter_table("permit_qc_template_assignments") as batch_op:
        batch_op.drop_index("ix_permit_qc_template_assignments_scope")
        batch_op.add_column(sa.Column("topic_code", sa.String(length=64), nullable=True))
        batch_op.create_index("ix_permit_qc_template_assignments_topic_code", ["topic_code"])
        batch_op.create_index(
            "ix_permit_qc_template_assignments_scope",
            ["project_code", "discipline_code", "topic_code", "work_package"],
        )

    with op.batch_alter_table("permit_qc_permits") as batch_op:
        batch_op.add_column(sa.Column("topic_code", sa.String(length=64), nullable=True))
        batch_op.create_index("ix_permit_qc_permits_topic_code", ["topic_code"])


def downgrade() -> None:
    with op.batch_alter_table("permit_qc_permits") as batch_op:
        batch_op.drop_index("ix_permit_qc_permits_topic_code")
        batch_op.drop_column("topic_code")

    with op.batch_alter_table("permit_qc_template_assignments") as batch_op:
        batch_op.drop_index("ix_permit_qc_template_assignments_scope")
        batch_op.drop_index("ix_permit_qc_template_assignments_topic_code")
        batch_op.drop_column("topic_code")
        batch_op.create_index(
            "ix_permit_qc_template_assignments_scope",
            ["project_code", "discipline_code", "work_package"],
        )

    with op.batch_alter_table("permit_qc_control_items") as batch_op:
        batch_op.drop_index("ix_permit_qc_control_items_topic_code")
        batch_op.drop_column("topic_code")

    with op.batch_alter_table("permit_qc_template_stations") as batch_op:
        batch_op.drop_index("ix_permit_qc_template_stations_topic_code")
        batch_op.drop_column("topic_code")

    with op.batch_alter_table("permit_qc_templates") as batch_op:
        batch_op.drop_index("ix_permit_qc_templates_topic")
        batch_op.drop_column("topic_code")

    op.drop_index("ix_permit_qc_topics_active_sort", table_name="permit_qc_topics")
    op.drop_index("ix_permit_qc_topics_code", table_name="permit_qc_topics")
    op.drop_table("permit_qc_topics")
