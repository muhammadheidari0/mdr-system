"""Add material request receipt confirmation fields."""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20260628_0095"
down_revision = "20260628_0094"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("material_requests", sa.Column("receipt_note", sa.Text(), nullable=True))
    op.add_column("material_requests", sa.Column("receipt_review_note", sa.Text(), nullable=True))
    op.add_column("material_requests", sa.Column("receipt_submitted_by_id", sa.Integer(), nullable=True))
    op.add_column("material_requests", sa.Column("receipt_submitted_at", sa.DateTime(), nullable=True))
    op.add_column("material_requests", sa.Column("receipt_confirmed_by_id", sa.Integer(), nullable=True))
    op.add_column("material_requests", sa.Column("receipt_confirmed_at", sa.DateTime(), nullable=True))
    op.create_foreign_key(
        "fk_material_requests_receipt_submitted_by_id_users",
        "material_requests",
        "users",
        ["receipt_submitted_by_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_foreign_key(
        "fk_material_requests_receipt_confirmed_by_id_users",
        "material_requests",
        "users",
        ["receipt_confirmed_by_id"],
        ["id"],
        ondelete="SET NULL",
    )

    op.add_column("material_request_items", sa.Column("received_quantity", sa.Float(), nullable=True))
    op.add_column("material_request_items", sa.Column("received_note", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("material_request_items", "received_note")
    op.drop_column("material_request_items", "received_quantity")

    op.drop_constraint("fk_material_requests_receipt_confirmed_by_id_users", "material_requests", type_="foreignkey")
    op.drop_constraint("fk_material_requests_receipt_submitted_by_id_users", "material_requests", type_="foreignkey")
    op.drop_column("material_requests", "receipt_confirmed_at")
    op.drop_column("material_requests", "receipt_confirmed_by_id")
    op.drop_column("material_requests", "receipt_submitted_at")
    op.drop_column("material_requests", "receipt_submitted_by_id")
    op.drop_column("material_requests", "receipt_review_note")
    op.drop_column("material_requests", "receipt_note")
