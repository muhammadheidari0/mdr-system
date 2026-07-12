from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from typing import Iterable

import sqlalchemy as sa
from sqlalchemy import create_engine, inspect, text

ROOT_DIR = Path(__file__).resolve().parents[1]
ENV_FILE = ROOT_DIR / ".env"


ALLOWED_ENVS = {"dev", "development", "local", "test", "testing", "pytest"}
STATUS_MAP = {
    "APPROVED": "APPROVED_LOCKED",
    "RETURNED": "RETURNED_TO_CONTRACTOR",
    "PENDING": "CONTRACTOR_DRAFT",
}


def _dotenv_value(key: str) -> str:
    if not ENV_FILE.exists():
        return ""
    for raw_line in ENV_FILE.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, value = line.split("=", 1)
        if name.strip() == key:
            return value.strip().strip('"').strip("'")
    return ""


def _setting(key: str, default: str = "") -> str:
    return str(os.getenv(key) or _dotenv_value(key) or default).strip()


def _env_name() -> str:
    return _setting("APP_ENV", "development").lower()


def _ensure_dev_like() -> None:
    env = _env_name()
    if env not in ALLOWED_ENVS:
        raise SystemExit(
            f"Refusing to normalize Permit/QC seed data for APP_ENV={_setting('APP_ENV', 'development')!r}. "
            f"Allowed values: {', '.join(sorted(ALLOWED_ENVS))}."
        )


def _has_tables(connection: sa.Connection, names: Iterable[str]) -> bool:
    inspector = inspect(connection)
    return all(inspector.has_table(name) for name in names)


def _legacy_counts(connection: sa.Connection) -> dict[str, int]:
    if not _has_tables(connection, ("permit_qc_permit_stations",)):
        return {}
    rows = connection.execute(
        text(
            """
            SELECT status_code, COUNT(*) AS count
            FROM permit_qc_permit_stations
            WHERE status_code IN :statuses
            GROUP BY status_code
            ORDER BY status_code
            """
        ).bindparams(sa.bindparam("statuses", expanding=True)),
        {"statuses": list(STATUS_MAP.keys())},
    ).all()
    return {str(status or ""): int(count or 0) for status, count in rows}


def _print_counts(label: str, counts: dict[str, int]) -> None:
    print(label)
    if not counts:
        print("  no legacy Permit/QC station statuses found")
        return
    for status, count in counts.items():
        print(f"  {status}: {count}")


def _apply_normalization(connection: sa.Connection) -> None:
    for old_status, new_status in STATUS_MAP.items():
        connection.execute(
            text(
                """
                UPDATE permit_qc_permit_stations
                SET status_code = :new_status
                WHERE status_code = :old_status
                """
            ),
            {"old_status": old_status, "new_status": new_status},
        )


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Normalize legacy Permit/QC station statuses in dev/test seed databases only."
    )
    parser.add_argument("--apply", action="store_true", help="Apply updates. Without this flag the command is dry-run.")
    args = parser.parse_args()

    _ensure_dev_like()
    database_url = _setting("DATABASE_URL", "postgresql+psycopg://mdr:mdr@localhost:5432/mdr_app")
    engine = create_engine(database_url, pool_pre_ping=True)
    with engine.begin() as connection:
        before = _legacy_counts(connection)
        _print_counts("Before:", before)
        if not args.apply:
            print("Dry-run only. Re-run with --apply to update dev/test seed data.")
            return 0
        _apply_normalization(connection)
        after = _legacy_counts(connection)
        _print_counts("After:", after)
    return 0


if __name__ == "__main__":
    sys.exit(main())
