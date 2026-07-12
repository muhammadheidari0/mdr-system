"""Add independent site log unit catalog.

Revision ID: 20260622_0090
Revises: 20260621_0089
Create Date: 2026-06-22 10:30:00
"""
from __future__ import annotations

import re

from alembic import op
import sqlalchemy as sa


revision = "20260622_0090"
down_revision = "20260621_0089"
branch_labels = None
depends_on = None


UNIT_TABLE = "site_log_unit_catalog"


COMMON_UNITS = [
    ("EA", "عدد"),
    ("KG", "کیلوگرم"),
    ("TON", "تن"),
    ("M", "متر"),
    ("LM", "متر طول"),
    ("M2", "متر مربع"),
    ("M3", "مترمکعب"),
    ("L", "لیتر"),
    ("BAG", "کیسه"),
    ("PACK", "بسته"),
    ("SHEET", "برگ"),
    ("ROLL", "رول"),
    ("BRANCH", "شاخه"),
    ("DEVICE", "دستگاه"),
    ("FRAME", "قاب"),
    ("CAN", "قوطی"),
]


def _unit_table() -> sa.Table:
    return sa.table(
        UNIT_TABLE,
        sa.column("code", sa.String()),
        sa.column("label", sa.String()),
        sa.column("sort_order", sa.Integer()),
        sa.column("is_active", sa.Boolean()),
    )


def _code_from_label(label: str, index: int, used_codes: set[str]) -> str:
    base = re.sub(r"[^A-Za-z0-9]+", "_", label.upper()).strip("_")[:24]
    if not base:
        base = f"UNIT{index:04d}"
    code = base[:32]
    suffix = 1
    while code in used_codes:
        suffix_text = f"_{suffix}"
        code = f"{base[: 32 - len(suffix_text)]}{suffix_text}"
        suffix += 1
    used_codes.add(code)
    return code


def upgrade() -> None:
    op.create_table(
        UNIT_TABLE,
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("code", sa.String(length=32), nullable=False),
        sa.Column("label", sa.String(length=255), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.UniqueConstraint("code", name="uq_site_log_unit_catalog_code"),
    )
    op.create_index("ix_site_log_unit_catalog_code", UNIT_TABLE, ["code"])

    seed_rows = [
        {"code": code, "label": label, "sort_order": (index + 1) * 10, "is_active": True}
        for index, (code, label) in enumerate(COMMON_UNITS)
    ]
    op.bulk_insert(_unit_table(), seed_rows)

    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table("site_log_material_catalog"):
        return

    existing_labels = {label for _, label in COMMON_UNITS}
    used_codes = {code for code, _ in COMMON_UNITS}
    material_units = bind.execute(
        sa.text(
            """
            SELECT DISTINCT TRIM(unit) AS unit
            FROM site_log_material_catalog
            WHERE unit IS NOT NULL AND TRIM(unit) <> ''
            ORDER BY TRIM(unit)
            """
        )
    ).fetchall()
    backfill_rows = []
    for index, row in enumerate(material_units, start=1):
        label = str(row[0] or "").strip()
        if not label or label in existing_labels:
            continue
        existing_labels.add(label)
        backfill_rows.append(
            {
                "code": _code_from_label(label, index, used_codes),
                "label": label,
                "sort_order": 1000 + index * 10,
                "is_active": True,
            }
        )
    if backfill_rows:
        op.bulk_insert(_unit_table(), backfill_rows)


def downgrade() -> None:
    op.drop_index("ix_site_log_unit_catalog_code", table_name=UNIT_TABLE)
    op.drop_table(UNIT_TABLE)
