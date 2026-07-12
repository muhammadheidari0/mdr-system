"""Add organization project scopes."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op


revision = "20260623_0091"
down_revision = "20260622_0090"
branch_labels = None
depends_on = None


def _table_exists(inspector: sa.Inspector, table_name: str) -> bool:
    return table_name in set(inspector.get_table_names())


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if _table_exists(inspector, "organization_projects"):
        return

    op.create_table(
        "organization_projects",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("organization_id", sa.Integer(), nullable=False),
        sa.Column("project_code", sa.String(length=50), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(), nullable=True, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_organization_projects_organization_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["project_code"],
            ["projects.code"],
            name=op.f("fk_organization_projects_project_code_projects"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_organization_projects")),
        sa.UniqueConstraint("organization_id", "project_code", name="uq_org_project_scope"),
    )
    op.create_index(
        "ix_org_projects_org_sort",
        "organization_projects",
        ["organization_id", "sort_order"],
        unique=False,
    )
    op.create_index(
        "ix_org_projects_project",
        "organization_projects",
        ["project_code"],
        unique=False,
    )
    op.create_index(
        op.f("ix_organization_projects_organization_id"),
        "organization_projects",
        ["organization_id"],
        unique=False,
    )
    op.alter_column("organization_projects", "sort_order", server_default=None)


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not _table_exists(inspector, "organization_projects"):
        return
    op.drop_index(op.f("ix_organization_projects_organization_id"), table_name="organization_projects")
    op.drop_index("ix_org_projects_project", table_name="organization_projects")
    op.drop_index("ix_org_projects_org_sort", table_name="organization_projects")
    op.drop_table("organization_projects")
