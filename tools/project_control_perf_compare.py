"""Compare two Project Control performance probe JSON files."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any


def load_report(path: str | Path) -> dict[str, Any]:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    return None


def percent_delta(before: float | None, after: float | None) -> float | None:
    if before is None or after is None:
        return None
    if before == 0:
        return 0.0 if after == 0 else None
    return ((after - before) / before) * 100


def compare_reports(
    before: dict[str, Any],
    after: dict[str, Any],
    *,
    regression_threshold_pct: float = 10.0,
) -> list[dict[str, Any]]:
    before_summary = before.get("summary") if isinstance(before.get("summary"), dict) else {}
    after_summary = after.get("summary") if isinstance(after.get("summary"), dict) else {}
    keys = sorted(set(before_summary) | set(after_summary))
    rows: list[dict[str, Any]] = []
    for key in keys:
        before_item = before_summary.get(key) if isinstance(before_summary.get(key), dict) else {}
        after_item = after_summary.get(key) if isinstance(after_summary.get(key), dict) else {}
        before_ms = _number(before_item.get("elapsed_ms_avg"))
        after_ms = _number(after_item.get("elapsed_ms_avg"))
        before_bytes = _number(before_item.get("response_bytes_avg"))
        after_bytes = _number(after_item.get("response_bytes_avg"))
        delta_ms = None if before_ms is None or after_ms is None else round(after_ms - before_ms, 2)
        delta_pct = percent_delta(before_ms, after_ms)
        byte_delta_pct = percent_delta(before_bytes, after_bytes)
        status = "missing"
        if before_ms is not None and after_ms is not None:
            if delta_pct is not None and delta_pct > regression_threshold_pct:
                status = "regressed"
            elif delta_pct is not None and delta_pct < -1:
                status = "improved"
            else:
                status = "stable"
        elif before_ms is None and after_ms is not None:
            status = "new"
        elif before_ms is not None and after_ms is None:
            status = "removed"
        rows.append(
            {
                "endpoint": key,
                "status": status,
                "before_ms_avg": before_ms,
                "after_ms_avg": after_ms,
                "delta_ms": delta_ms,
                "delta_pct": round(delta_pct, 2) if delta_pct is not None else None,
                "before_response_bytes_avg": before_bytes,
                "after_response_bytes_avg": after_bytes,
                "response_bytes_delta_pct": round(byte_delta_pct, 2) if byte_delta_pct is not None else None,
                "before_total": before_item.get("last_total"),
                "after_total": after_item.get("last_total"),
                "before_ok_runs": before_item.get("ok_runs"),
                "after_ok_runs": after_item.get("ok_runs"),
            }
        )
    return rows


def format_markdown(rows: list[dict[str, Any]]) -> str:
    lines = [
        "| Endpoint | Status | Before ms | After ms | Delta ms | Delta % | Bytes % | Total before/after |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | --- |",
    ]
    for row in rows:
        lines.append(
            "| {endpoint} | {status} | {before_ms} | {after_ms} | {delta_ms} | {delta_pct} | {bytes_pct} | {totals} |".format(
                endpoint=row["endpoint"],
                status=row["status"],
                before_ms=_display(row.get("before_ms_avg")),
                after_ms=_display(row.get("after_ms_avg")),
                delta_ms=_display(row.get("delta_ms")),
                delta_pct=_display(row.get("delta_pct")),
                bytes_pct=_display(row.get("response_bytes_delta_pct")),
                totals=f"{_display(row.get('before_total'))}/{_display(row.get('after_total'))}",
            )
        )
    return "\n".join(lines)


def _display(value: Any) -> str:
    if value is None:
        return "-"
    if isinstance(value, float):
        if value.is_integer():
            return str(int(value))
        return f"{value:.2f}"
    return str(value)


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before")
    parser.add_argument("after")
    parser.add_argument("--format", choices=("json", "markdown"), default="markdown")
    parser.add_argument("--max-regression-pct", type=float, default=10.0)
    parser.add_argument("--fail-on-regression", action="store_true")
    parser.add_argument("--out")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv or sys.argv[1:])
    rows = compare_reports(
        load_report(args.before),
        load_report(args.after),
        regression_threshold_pct=args.max_regression_pct,
    )
    text = json.dumps(rows, ensure_ascii=False, indent=2) if args.format == "json" else format_markdown(rows)
    print(text)
    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(text + "\n", encoding="utf-8")
    if args.fail_on_regression and any(row.get("status") == "regressed" for row in rows):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
