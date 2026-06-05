from __future__ import annotations

from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SITE_LOG_TEXT_PATTERNS = (
    "docs/site_logs_*.md",
    "app/api/v1/routers/site_logs.py",
    "frontend/src/lib/site_logs_*.ts",
    "tests/site_logs_helpers.py",
    "tests/test_site_log_catalogs_api.py",
    "tests/test_site_logs_*.py",
    "tests/e2e/site_log_catalogs.spec.ts",
    "tests/e2e/reports_center.spec.ts",
    "tests/e2e/project_control_activity.spec.ts",
)

MOJIBAKE_MARKERS = ("\u00d8", "\u00d9", "\u00db", "\u00da", "\u00e2\u20ac", "\u00c3", "\u00c2", "\ufffd")


def _site_log_text_files() -> list[Path]:
    paths: set[Path] = set()
    for pattern in SITE_LOG_TEXT_PATTERNS:
        paths.update(path for path in ROOT.glob(pattern) if path.is_file())
    return sorted(paths)


def test_site_log_text_files_do_not_contain_mojibake_markers() -> None:
    failures: list[str] = []
    for path in _site_log_text_files():
        text = path.read_text(encoding="utf-8")
        for line_no, line in enumerate(text.splitlines(), start=1):
            if any(marker in line for marker in MOJIBAKE_MARKERS):
                relative = path.relative_to(ROOT).as_posix()
                failures.append(f"{relative}:{line_no}: {line.strip()[:160]}")

    assert not failures, "Mojibake-like text markers found:\n" + "\n".join(failures[:50])
