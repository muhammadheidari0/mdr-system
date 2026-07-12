"""Seed Permit/QC station workflow permissions.

Station status cleanup is intentionally not performed here because Permit/QC
has no operational production data yet. Use the dev/test-only normalization
tool for old seed databases.
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20260610_0087"
down_revision = "20260609_0086"
branch_labels = None
depends_on = None


NEW_PERMISSION_SOURCES: tuple[tuple[str, str], ...] = (
    ("permit_qc:save_contractor_qc", "permit_qc:update"),
    ("permit_qc:request_inspection", "permit_qc:submit"),
    ("permit_qc:reject", "permit_qc:review"),
)


def _has_table(table_name: str) -> bool:
    return bool(sa.inspect(op.get_bind()).has_table(table_name))


def _seed_permission_from_source(table_name: str, new_permission: str, source_permission: str) -> None:
    if not _has_table(table_name):
        return
    bind = op.get_bind()
    if table_name == "role_permissions":
        bind.execute(
            sa.text(
                """
                INSERT INTO role_permissions (role, permission, allowed)
                SELECT src.role, :new_permission, src.allowed
                FROM role_permissions src
                WHERE src.permission = :source_permission
                  AND NOT EXISTS (
                    SELECT 1 FROM role_permissions dst
                    WHERE dst.role = src.role AND dst.permission = :new_permission
                  )
                """
            ).bindparams(
                sa.bindparam("new_permission", type_=sa.String(64)),
                sa.bindparam("source_permission", type_=sa.String(64)),
            ),
            {"new_permission": new_permission, "source_permission": source_permission},
        )
        return
    bind.execute(
        sa.text(
            """
            INSERT INTO role_category_permissions (category, role, permission, allowed)
            SELECT src.category, src.role, :new_permission, src.allowed
            FROM role_category_permissions src
            WHERE src.permission = :source_permission
              AND NOT EXISTS (
                SELECT 1 FROM role_category_permissions dst
                WHERE dst.category = src.category
                  AND dst.role = src.role
                  AND dst.permission = :new_permission
              )
            """
        ).bindparams(
            sa.bindparam("new_permission", type_=sa.String(64)),
            sa.bindparam("source_permission", type_=sa.String(64)),
        ),
        {"new_permission": new_permission, "source_permission": source_permission},
    )


def upgrade() -> None:
    for new_permission, source_permission in NEW_PERMISSION_SOURCES:
        _seed_permission_from_source("role_permissions", new_permission, source_permission)
        _seed_permission_from_source("role_category_permissions", new_permission, source_permission)


def downgrade() -> None:
    bind = op.get_bind()
    for table_name in ("role_category_permissions", "role_permissions"):
        if not _has_table(table_name):
            continue
        bind.execute(
            sa.text(f"DELETE FROM {table_name} WHERE permission IN :permissions").bindparams(
                sa.bindparam("permissions", expanding=True)
            ),
            {"permissions": [permission for permission, _ in NEW_PERMISSION_SOURCES]},
        )
