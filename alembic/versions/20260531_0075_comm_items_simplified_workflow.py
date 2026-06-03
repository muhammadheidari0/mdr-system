"""Simplify RFI/NCR communication item workflow.

Revision ID: 20260531_0075
Revises: 20260531_0074
Create Date: 2026-05-31 22:30:00
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20260531_0075"
down_revision = "20260531_0074"
branch_labels = None
depends_on = None


def _table_exists(inspector: sa.Inspector, table_name: str) -> bool:
    return table_name in inspector.get_table_names()


def _upsert_status(bind, *, item_type: str, code: str, label: str, is_terminal: bool, sort_order: int) -> None:
    exists = bind.execute(
        sa.text(
            """
            SELECT 1
            FROM workflow_statuses
            WHERE item_type = :item_type AND code = :code
            LIMIT 1
            """
        ),
        {"item_type": item_type, "code": code},
    ).first()
    if exists:
        bind.execute(
            sa.text(
                """
                UPDATE workflow_statuses
                SET label = :label,
                    is_terminal = :is_terminal,
                    sort_order = :sort_order,
                    is_active = true
                WHERE item_type = :item_type AND code = :code
                """
            ),
            {
                "item_type": item_type,
                "code": code,
                "label": label,
                "is_terminal": bool(is_terminal),
                "sort_order": int(sort_order),
            },
        )
        return
    bind.execute(
        sa.text(
            """
            INSERT INTO workflow_statuses (item_type, code, label, is_terminal, sort_order, is_active)
            VALUES (:item_type, :code, :label, :is_terminal, :sort_order, true)
            """
        ),
        {
            "item_type": item_type,
            "code": code,
            "label": label,
            "is_terminal": bool(is_terminal),
            "sort_order": int(sort_order),
        },
    )


def _upsert_transition(
    bind,
    *,
    item_type: str,
    from_status_code: str,
    to_status_code: str,
    requires_note: bool,
) -> None:
    exists = bind.execute(
        sa.text(
            """
            SELECT 1
            FROM workflow_transitions
            WHERE item_type = :item_type
              AND from_status_code = :from_status_code
              AND to_status_code = :to_status_code
            LIMIT 1
            """
        ),
        {
            "item_type": item_type,
            "from_status_code": from_status_code,
            "to_status_code": to_status_code,
        },
    ).first()
    if exists:
        bind.execute(
            sa.text(
                """
                UPDATE workflow_transitions
                SET requires_note = :requires_note,
                    is_active = true
                WHERE item_type = :item_type
                  AND from_status_code = :from_status_code
                  AND to_status_code = :to_status_code
                """
            ),
            {
                "item_type": item_type,
                "from_status_code": from_status_code,
                "to_status_code": to_status_code,
                "requires_note": bool(requires_note),
            },
        )
        return
    bind.execute(
        sa.text(
            """
            INSERT INTO workflow_transitions (
                item_type, from_status_code, to_status_code, requires_note, is_active
            ) VALUES (
                :item_type, :from_status_code, :to_status_code, :requires_note, true
            )
            """
        ),
        {
            "item_type": item_type,
            "from_status_code": from_status_code,
            "to_status_code": to_status_code,
            "requires_note": bool(requires_note),
        },
    )


def _remap_status_logs(bind) -> None:
    rows = bind.execute(
        sa.text(
            """
            SELECT l.id, i.item_type, l.from_status_code, l.to_status_code
            FROM item_status_logs l
            JOIN comm_items i ON i.id = l.item_id
            WHERE i.item_type IN ('RFI', 'NCR')
            """
        )
    ).mappings()
    mappings = {
        "RFI": {
            "OPEN": "SUBMITTED",
            "IN_REVIEW": "SUBMITTED",
            "ANSWERED": "RESPONDED",
        },
        "NCR": {
            "ISSUED": "SUBMITTED",
            "CONTRACTOR_REPLY": "RESPONDED",
            "ACCEPTED": "RESPONDED",
            "REJECTED": "RESPONDED",
            "RECTIFIED": "RESPONDED",
            "VERIFIED": "RESPONDED",
            "REOPENED": "RESPONDED",
        },
    }
    for row in rows:
        mapping = mappings.get(str(row["item_type"] or "").upper(), {})
        from_status = mapping.get(row["from_status_code"], row["from_status_code"])
        to_status = mapping.get(row["to_status_code"], row["to_status_code"])
        if from_status == row["from_status_code"] and to_status == row["to_status_code"]:
            continue
        bind.execute(
            sa.text(
                """
                UPDATE item_status_logs
                SET from_status_code = :from_status_code,
                    to_status_code = :to_status_code
                WHERE id = :id
                """
            ),
            {
                "id": row["id"],
                "from_status_code": from_status,
                "to_status_code": to_status,
            },
        )


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not _table_exists(inspector, "workflow_statuses") or not _table_exists(inspector, "workflow_transitions"):
        return

    status_rows = [
        ("RFI", "DRAFT", "\u067e\u06cc\u0634\u200c\u0646\u0648\u06cc\u0633", False, 10),
        ("RFI", "SUBMITTED", "\u0627\u0631\u0633\u0627\u0644\u200c\u0634\u062f\u0647", False, 20),
        ("RFI", "RETURNED", "\u0628\u0631\u06af\u0634\u062a\u200c\u0634\u062f\u0647", False, 30),
        ("RFI", "RESPONDED", "\u067e\u0627\u0633\u062e\u200c\u062f\u0627\u062f\u0647\u200c\u0634\u062f\u0647", False, 40),
        ("RFI", "CLOSED", "\u0628\u0633\u062a\u0647\u200c\u0634\u062f\u0647", True, 50),
        ("RFI", "SUPERSEDED", "\u062c\u0627\u06cc\u06af\u0632\u06cc\u0646\u200c\u0634\u062f\u0647", True, 60),
        ("NCR", "DRAFT", "\u067e\u06cc\u0634\u200c\u0646\u0648\u06cc\u0633", False, 10),
        ("NCR", "SUBMITTED", "\u0627\u0631\u0633\u0627\u0644\u200c\u0634\u062f\u0647", False, 20),
        ("NCR", "RETURNED", "\u0628\u0631\u06af\u0634\u062a\u200c\u0634\u062f\u0647", False, 30),
        ("NCR", "RESPONDED", "\u067e\u0627\u0633\u062e\u200c\u062f\u0627\u062f\u0647\u200c\u0634\u062f\u0647", False, 40),
        ("NCR", "CLOSED", "\u0628\u0633\u062a\u0647\u200c\u0634\u062f\u0647", True, 50),
    ]
    active_statuses = {(item_type, code) for item_type, code, *_ in status_rows}
    bind.execute(sa.text("UPDATE workflow_statuses SET is_active = false WHERE item_type IN ('RFI', 'NCR')"))
    for item_type, code, label, is_terminal, sort_order in status_rows:
        _upsert_status(
            bind,
            item_type=item_type,
            code=code,
            label=label,
            is_terminal=is_terminal,
            sort_order=sort_order,
        )
    for item_type, code in active_statuses:
        bind.execute(
            sa.text(
                """
                UPDATE workflow_statuses
                SET is_active = true
                WHERE item_type = :item_type AND code = :code
                """
            ),
            {"item_type": item_type, "code": code},
        )

    transition_rows = [
        ("RFI", "DRAFT", "SUBMITTED", False),
        ("RFI", "RETURNED", "SUBMITTED", False),
        ("RFI", "SUBMITTED", "RETURNED", True),
        ("RFI", "SUBMITTED", "RESPONDED", False),
        ("RFI", "RESPONDED", "RETURNED", True),
        ("RFI", "RESPONDED", "CLOSED", False),
        ("RFI", "DRAFT", "SUPERSEDED", False),
        ("RFI", "SUBMITTED", "SUPERSEDED", False),
        ("RFI", "RETURNED", "SUPERSEDED", False),
        ("RFI", "RESPONDED", "SUPERSEDED", False),
        ("NCR", "DRAFT", "SUBMITTED", False),
        ("NCR", "RETURNED", "SUBMITTED", False),
        ("NCR", "SUBMITTED", "RETURNED", True),
        ("NCR", "SUBMITTED", "RESPONDED", False),
        ("NCR", "RESPONDED", "RETURNED", True),
        ("NCR", "RESPONDED", "CLOSED", False),
    ]
    bind.execute(sa.text("UPDATE workflow_transitions SET is_active = false WHERE item_type IN ('RFI', 'NCR')"))
    for item_type, from_status, to_status, requires_note in transition_rows:
        _upsert_transition(
            bind,
            item_type=item_type,
            from_status_code=from_status,
            to_status_code=to_status,
            requires_note=requires_note,
        )

    if _table_exists(inspector, "comm_items"):
        bind.execute(
            sa.text(
                """
                UPDATE comm_items
                SET status_code = 'SUBMITTED'
                WHERE item_type = 'RFI' AND status_code IN ('OPEN', 'IN_REVIEW')
                """
            )
        )
        bind.execute(
            sa.text(
                """
                UPDATE comm_items
                SET status_code = 'RESPONDED'
                WHERE item_type = 'RFI' AND status_code = 'ANSWERED'
                """
            )
        )
        if _table_exists(inspector, "item_status_logs"):
            _remap_status_logs(bind)
        bind.execute(
            sa.text(
                """
                UPDATE comm_items
                SET status_code = 'SUBMITTED'
                WHERE item_type = 'NCR' AND status_code = 'ISSUED'
                """
            )
        )
        bind.execute(
            sa.text(
                """
                UPDATE comm_items
                SET status_code = 'RESPONDED'
                WHERE item_type = 'NCR'
                  AND status_code IN ('CONTRACTOR_REPLY', 'ACCEPTED', 'REJECTED', 'RECTIFIED', 'VERIFIED', 'REOPENED')
                """
            )
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not _table_exists(inspector, "workflow_statuses") or not _table_exists(inspector, "workflow_transitions"):
        return

    legacy_status_rows = [
        ("RFI", "DRAFT", "Draft", False, 10),
        ("RFI", "SUBMITTED", "Submitted", False, 20),
        ("RFI", "IN_REVIEW", "In Review", False, 30),
        ("RFI", "RETURNED", "Returned", False, 40),
        ("RFI", "ANSWERED", "Answered", False, 50),
        ("RFI", "CLOSED", "Closed", True, 60),
        ("RFI", "SUPERSEDED", "Superseded", True, 70),
        ("NCR", "ISSUED", "Issued", False, 10),
        ("NCR", "CONTRACTOR_REPLY", "Contractor Reply", False, 20),
        ("NCR", "ACCEPTED", "Accepted", False, 30),
        ("NCR", "REJECTED", "Rejected", False, 40),
        ("NCR", "RECTIFIED", "Rectified", False, 50),
        ("NCR", "VERIFIED", "Verified", False, 60),
        ("NCR", "CLOSED", "Closed", True, 70),
        ("NCR", "REOPENED", "Reopened", False, 80),
    ]
    bind.execute(sa.text("UPDATE workflow_statuses SET is_active = false WHERE item_type IN ('RFI', 'NCR')"))
    for item_type, code, label, is_terminal, sort_order in legacy_status_rows:
        _upsert_status(
            bind,
            item_type=item_type,
            code=code,
            label=label,
            is_terminal=is_terminal,
            sort_order=sort_order,
        )

    legacy_transition_rows = [
        ("RFI", "DRAFT", "SUBMITTED", False),
        ("RFI", "SUBMITTED", "IN_REVIEW", False),
        ("RFI", "IN_REVIEW", "RETURNED", False),
        ("RFI", "RETURNED", "SUBMITTED", False),
        ("RFI", "IN_REVIEW", "ANSWERED", False),
        ("RFI", "ANSWERED", "CLOSED", False),
        ("RFI", "ANSWERED", "SUPERSEDED", False),
        ("NCR", "ISSUED", "CONTRACTOR_REPLY", False),
        ("NCR", "CONTRACTOR_REPLY", "ACCEPTED", False),
        ("NCR", "CONTRACTOR_REPLY", "REJECTED", False),
        ("NCR", "REJECTED", "CONTRACTOR_REPLY", False),
        ("NCR", "ACCEPTED", "RECTIFIED", False),
        ("NCR", "RECTIFIED", "VERIFIED", False),
        ("NCR", "VERIFIED", "CLOSED", False),
        ("NCR", "CLOSED", "REOPENED", True),
        ("NCR", "REOPENED", "CONTRACTOR_REPLY", False),
    ]
    bind.execute(sa.text("UPDATE workflow_transitions SET is_active = false WHERE item_type IN ('RFI', 'NCR')"))
    for item_type, from_status, to_status, requires_note in legacy_transition_rows:
        _upsert_transition(
            bind,
            item_type=item_type,
            from_status_code=from_status,
            to_status_code=to_status,
            requires_note=requires_note,
        )
