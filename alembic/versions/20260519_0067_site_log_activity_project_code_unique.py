"""Enforce unique site-log activity code per project.

Revision ID: 20260519_0067
Revises: 20260519_0066
Create Date: 2026-05-19
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20260519_0067"
down_revision = "20260519_0066"
branch_labels = None
depends_on = None


OLD_CONSTRAINT = "uq_site_log_activity_catalog_scope_code"
NEW_CONSTRAINT = "uq_site_log_activity_catalog_project_code"
TABLE_NAME = "site_log_activity_catalog"
MAX_ACTIVITY_CODE_LENGTH = 64


def _duplicate_rows(conn: sa.engine.Connection) -> list[sa.Row]:
    if conn.dialect.name == "postgresql":
        sql = """
            SELECT
                project_code,
                UPPER(activity_code) AS activity_code,
                COUNT(*) AS duplicate_count,
                STRING_AGG(CAST(id AS TEXT), ',' ORDER BY id) AS ids
            FROM site_log_activity_catalog
            GROUP BY project_code, UPPER(activity_code)
            HAVING COUNT(*) > 1
            ORDER BY project_code, UPPER(activity_code)
        """
    else:
        sql = """
            SELECT
                project_code,
                UPPER(activity_code) AS activity_code,
                COUNT(*) AS duplicate_count,
                GROUP_CONCAT(CAST(id AS TEXT), ',') AS ids
            FROM site_log_activity_catalog
            GROUP BY project_code, UPPER(activity_code)
            HAVING COUNT(*) > 1
            ORDER BY project_code, UPPER(activity_code)
        """
    return list(conn.execute(sa.text(sql)).fetchall())


def _constraint_names(conn: sa.engine.Connection) -> set[str]:
    inspector = sa.inspect(conn)
    return {
        str(item.get("name") or "")
        for item in inspector.get_unique_constraints(TABLE_NAME)
        if item.get("name")
    }


def _deduped_activity_code(base_code: str, row_id: int, attempt: int = 0) -> str:
    suffix = f"-D{row_id}" if attempt <= 0 else f"-D{row_id}-{attempt}"
    prefix = str(base_code or "ACT").strip() or "ACT"
    return f"{prefix[: max(1, MAX_ACTIVITY_CODE_LENGTH - len(suffix))]}{suffix}"


def _activity_code_exists(
    conn: sa.engine.Connection,
    *,
    project_code: str,
    activity_code: str,
    row_id: int,
) -> bool:
    existing = conn.execute(
        sa.text(
            f"""
            SELECT 1
            FROM {TABLE_NAME}
            WHERE project_code = :project_code
              AND UPPER(activity_code) = UPPER(:activity_code)
              AND id <> :row_id
            LIMIT 1
            """
        ),
        {"project_code": project_code, "activity_code": activity_code, "row_id": row_id},
    ).first()
    return existing is not None


def _dedupe_activity_codes(conn: sa.engine.Connection, duplicates: list[sa.Row]) -> int:
    changed = 0
    for row in duplicates:
        duplicate_ids = [
            int(raw_id)
            for raw_id in str(row.ids or "").split(",")
            if str(raw_id or "").strip().isdigit()
        ]
        # Keep the oldest row as-is and make only the later duplicates unique.
        for row_id in duplicate_ids[1:]:
            attempt = 0
            while True:
                new_code = _deduped_activity_code(str(row.activity_code or ""), row_id, attempt)
                if not _activity_code_exists(
                    conn,
                    project_code=str(row.project_code or ""),
                    activity_code=new_code,
                    row_id=row_id,
                ):
                    break
                attempt += 1
            conn.execute(
                sa.text(f"UPDATE {TABLE_NAME} SET activity_code = :activity_code WHERE id = :row_id"),
                {"activity_code": new_code, "row_id": row_id},
            )
            changed += 1
    return changed


def upgrade() -> None:
    conn = op.get_bind()
    duplicates = _duplicate_rows(conn)
    if duplicates:
        changed = _dedupe_activity_codes(conn, duplicates)
        duplicates = _duplicate_rows(conn)
        if duplicates:
            preview = "; ".join(
                f"project={row.project_code}, code={row.activity_code}, count={row.duplicate_count}, ids={row.ids}"
                for row in duplicates[:20]
            )
            if len(duplicates) > 20:
                preview = f"{preview}; +{len(duplicates) - 20} more"
            raise RuntimeError(
                "Cannot add unique constraint uq_site_log_activity_catalog_project_code. "
                f"Automatically renamed {changed} duplicate activity_code row(s), "
                "but duplicates still remain: "
                f"{preview}"
            )

    names = _constraint_names(conn)
    with op.batch_alter_table(TABLE_NAME) as batch_op:
        if OLD_CONSTRAINT in names:
            batch_op.drop_constraint(OLD_CONSTRAINT, type_="unique")
        if NEW_CONSTRAINT not in names:
            batch_op.create_unique_constraint(NEW_CONSTRAINT, ["project_code", "activity_code"])


def downgrade() -> None:
    conn = op.get_bind()
    names = _constraint_names(conn)
    with op.batch_alter_table(TABLE_NAME) as batch_op:
        if NEW_CONSTRAINT in names:
            batch_op.drop_constraint(NEW_CONSTRAINT, type_="unique")
        if OLD_CONSTRAINT not in names:
            batch_op.create_unique_constraint(
                OLD_CONSTRAINT,
                ["project_code", "organization_id", "organization_contract_id", "activity_code"],
            )
