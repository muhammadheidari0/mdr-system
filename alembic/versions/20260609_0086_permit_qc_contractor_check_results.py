"""Add contractor QC result fields to Permit/QC permit checks."""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20260609_0086"
down_revision = "20260608_0085"
branch_labels = None
depends_on = None


def _column_exists(table_name: str, column_name: str) -> bool:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    return any(column["name"] == column_name for column in inspector.get_columns(table_name))


def upgrade() -> None:
    columns = [
        ("contractor_value_text", sa.Text(), True),
        ("contractor_value_bool", sa.Boolean(), True),
        ("contractor_value_number", sa.Float(), True),
        ("contractor_value_date", sa.DateTime(), True),
        ("contractor_note", sa.Text(), True),
    ]
    with op.batch_alter_table("permit_qc_permit_checks") as batch:
        for name, column_type, nullable in columns:
            if not _column_exists("permit_qc_permit_checks", name):
                batch.add_column(sa.Column(name, column_type, nullable=nullable))


def downgrade() -> None:
    for name in [
        "contractor_note",
        "contractor_value_date",
        "contractor_value_number",
        "contractor_value_bool",
        "contractor_value_text",
    ]:
        if _column_exists("permit_qc_permit_checks", name):
            with op.batch_alter_table("permit_qc_permit_checks") as batch:
                batch.drop_column(name)
