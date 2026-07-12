"""Demote native primary files when an output file exists."""

from __future__ import annotations

from alembic import op


revision = "20260628_0094"
down_revision = "20260624_0093"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        UPDATE archive_files AS native_file
        SET is_primary = FALSE
        WHERE native_file.deleted_at IS NULL
          AND native_file.is_primary IS TRUE
          AND lower(coalesce(native_file.file_kind, 'pdf')) = 'native'
          AND EXISTS (
              SELECT 1
              FROM archive_files AS output_file
              WHERE output_file.revision_id = native_file.revision_id
                AND output_file.deleted_at IS NULL
                AND lower(coalesce(output_file.file_kind, 'pdf')) <> 'native'
          )
        """
    )


def downgrade() -> None:
    # Restoring the previous duplicate-primary state would be unsafe.
    pass
