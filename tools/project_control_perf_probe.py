"""Measure Project Control read endpoints through the public API.

The probe is intentionally read-only. It measures wall-clock API latency and
response size so backend timing logs can be compared before adding indexes or
building a read model.
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


DEFAULT_QUICK_FILTERS = (
    "all",
    "no_boq",
    "pending",
    "supervisor_done",
    "ready",
    "verified",
    "warning",
    "qc_failed",
)

CRITICAL_QUICK_FILTERS = (
    "all",
    "warning",
    "qc_failed",
)

API_PREFIX = "/api/v1/project-control"


def split_csv(values: list[str] | None) -> list[str]:
    parts: list[str] = []
    for value in values or []:
        for part in str(value).split(","):
            cleaned = part.strip()
            if cleaned:
                parts.append(cleaned)
    return parts


def bool_query(value: bool) -> str:
    return "true" if value else "false"


def build_query(params: dict[str, Any]) -> str:
    cleaned: dict[str, Any] = {}
    for key, value in params.items():
        if value is None or value == "":
            continue
        if isinstance(value, bool):
            cleaned[key] = bool_query(value)
        elif isinstance(value, (list, tuple)):
            items = [item for item in value if item not in (None, "")]
            if items:
                cleaned[key] = items
        else:
            cleaned[key] = value
    return urlencode(cleaned, doseq=True)


def endpoint_url(base_url: str, path: str, params: dict[str, Any]) -> str:
    base = base_url.rstrip("/")
    query = build_query(params)
    return f"{base}{path}?{query}" if query else f"{base}{path}"


def response_rows(payload: Any) -> int | None:
    if isinstance(payload, dict):
        data = payload.get("data")
        if isinstance(data, list):
            return len(data)
        if isinstance(data, dict):
            items = data.get("boq_items")
            if isinstance(items, list):
                return len(items)
    return None


def response_total(payload: Any) -> int | None:
    if not isinstance(payload, dict):
        return None
    pagination = payload.get("pagination")
    if isinstance(pagination, dict):
        value = pagination.get("total")
        if isinstance(value, (int, float)):
            return int(value)
    summary = payload.get("summary")
    if isinstance(summary, dict):
        value = summary.get("total")
        if isinstance(value, (int, float)):
            return int(value)
    return None


def first_row_id(payload: Any) -> int | None:
    if not isinstance(payload, dict):
        return None
    rows = payload.get("data")
    if not isinstance(rows, list):
        return None
    for row in rows:
        if not isinstance(row, dict):
            continue
        value = row.get("row_id") or row.get("id")
        try:
            row_id = int(value)
        except (TypeError, ValueError):
            continue
        if row_id > 0:
            return row_id
    return None


def make_request(url: str, token: str | None, timeout: float) -> dict[str, Any]:
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = Request(url, headers=headers)
    started = time.perf_counter()
    body = b""
    status_code = 0
    error: str | None = None
    payload: Any = None
    try:
        with urlopen(request, timeout=timeout) as response:
            status_code = int(response.status)
            body = response.read()
    except HTTPError as exc:
        status_code = int(exc.code)
        body = exc.read()
        error = str(exc)
    except URLError as exc:
        error = str(exc.reason)
    except TimeoutError as exc:
        error = str(exc)
    elapsed_ms = round((time.perf_counter() - started) * 1000, 2)
    if body:
        try:
            payload = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            payload = None
    if error is None and status_code >= 400:
        error = f"HTTP {status_code}"
    return {
        "status_code": status_code,
        "elapsed_ms": elapsed_ms,
        "response_bytes": len(body),
        "ok": 200 <= status_code < 300,
        "error": error,
        "row_count": response_rows(payload),
        "total": response_total(payload),
        "payload": payload,
    }


def measurement_record(
    *,
    name: str,
    url: str,
    token: str | None,
    timeout: float,
    quick_filter: str | None = None,
    repeat_index: int = 1,
) -> dict[str, Any]:
    result = make_request(url, token, timeout)
    payload = result.pop("payload", None)
    row_id = first_row_id(payload)
    return {
        "name": name,
        "quick_filter": quick_filter,
        "repeat": repeat_index,
        "url": url,
        "first_row_id": row_id,
        **result,
    }


def summarize_measurements(measurements: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for item in measurements:
        key = item.get("name") or "unknown"
        quick_filter = item.get("quick_filter")
        if quick_filter:
            key = f"{key}:{quick_filter}"
        grouped.setdefault(str(key), []).append(item)

    summary: dict[str, dict[str, Any]] = {}
    for key, items in grouped.items():
        elapsed = [float(item["elapsed_ms"]) for item in items if item.get("elapsed_ms") is not None]
        response_sizes = [int(item["response_bytes"]) for item in items if item.get("response_bytes") is not None]
        totals = [item.get("total") for item in items if item.get("total") is not None]
        row_counts = [item.get("row_count") for item in items if item.get("row_count") is not None]
        summary[key] = {
            "runs": len(items),
            "ok_runs": sum(1 for item in items if item.get("ok")),
            "elapsed_ms_min": round(min(elapsed), 2) if elapsed else None,
            "elapsed_ms_avg": round(statistics.fmean(elapsed), 2) if elapsed else None,
            "elapsed_ms_max": round(max(elapsed), 2) if elapsed else None,
            "response_bytes_avg": round(statistics.fmean(response_sizes), 2) if response_sizes else None,
            "last_total": totals[-1] if totals else None,
            "last_row_count": row_counts[-1] if row_counts else None,
        }
    return summary


def base_filter_params(args: argparse.Namespace) -> dict[str, Any]:
    organization_ids = split_csv(args.organization_ids or [])
    organization_ids.extend(str(value) for value in args.organization_id or [])
    organization_ids = list(dict.fromkeys(organization_ids))
    return {
        "project_code": args.project_code,
        "discipline_code": args.discipline_code,
        "organization_id": organization_ids[0] if len(organization_ids) == 1 else None,
        "organization_ids": ",".join(organization_ids) if len(organization_ids) > 1 else None,
        "organization_contract_id": args.organization_contract_id,
        "work_package": args.work_package,
        "activity_code": args.activity_code,
        "pms_template_code": args.pms_template_code,
        "qc_status": args.qc_status,
        "measurement_status": args.measurement_status,
        "date_from": args.date_from,
        "date_to": args.date_to,
        "search": args.search,
    }


def run_probe(args: argparse.Namespace) -> dict[str, Any]:
    token = args.token or os.getenv("PROJECT_CONTROL_PROBE_TOKEN") or os.getenv("API_TOKEN")
    filters = base_filter_params(args)
    default_quick_filters = CRITICAL_QUICK_FILTERS if args.critical_filters_only else DEFAULT_QUICK_FILTERS
    quick_filters = split_csv(args.quick_filter) or list(default_quick_filters)
    measurements: list[dict[str, Any]] = []
    first_detail_row_id: int | None = None

    for repeat_index in range(1, args.repeat + 1):
        for quick_filter in quick_filters:
            params = {
                **filters,
                "quick_filter": quick_filter,
                "page": args.page,
                "page_size": args.page_size,
                "include_summary": args.include_summary,
                "include_boq_items": args.include_boq_items,
                "include_qc": args.include_qc,
            }
            table_url = endpoint_url(args.base_url, f"{API_PREFIX}/payment-work-activities", params)
            record = measurement_record(
                name="payment_work_activities",
                url=table_url,
                token=token,
                timeout=args.timeout,
                quick_filter=quick_filter,
                repeat_index=repeat_index,
            )
            if first_detail_row_id is None and record.get("first_row_id"):
                first_detail_row_id = int(record["first_row_id"])
            measurements.append(record)

            if args.summary:
                summary_params = {**filters, "quick_filter": quick_filter}
                summary_url = endpoint_url(args.base_url, f"{API_PREFIX}/payment-work-activities/summary", summary_params)
                measurements.append(
                    measurement_record(
                        name="payment_work_activities_summary",
                        url=summary_url,
                        token=token,
                        timeout=args.timeout,
                        quick_filter=quick_filter,
                        repeat_index=repeat_index,
                    )
                )

        if args.payment_summary:
            for include_empty_boq in (False, True):
                payment_params = {
                    **filters,
                    "group_by": "boq_item",
                    "include_empty_boq": include_empty_boq,
                    "page": args.page,
                    "page_size": args.page_size,
                }
                payment_url = endpoint_url(args.base_url, f"{API_PREFIX}/payment-work-report", payment_params)
                measurements.append(
                    measurement_record(
                        name=f"payment_work_report_boq_items_include_empty_{bool_query(include_empty_boq)}",
                        url=payment_url,
                        token=token,
                        timeout=args.timeout,
                        repeat_index=repeat_index,
                    )
                )

        if args.probe_boq_detail and first_detail_row_id:
            detail_url = endpoint_url(
                args.base_url,
                f"{API_PREFIX}/payment-work-activities/{first_detail_row_id}/boq",
                {},
            )
            measurements.append(
                measurement_record(
                    name="payment_work_activity_boq_detail",
                    url=detail_url,
                    token=token,
                    timeout=args.timeout,
                    repeat_index=repeat_index,
                )
            )

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "base_url": args.base_url,
        "filters": filters,
        "page": args.page,
        "page_size": args.page_size,
        "quick_filters": quick_filters,
        "include_summary": args.include_summary,
        "include_boq_items": args.include_boq_items,
        "include_qc": args.include_qc,
        "repeat": args.repeat,
        "measurements": measurements,
        "summary": summarize_measurements(measurements),
    }


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8010")
    parser.add_argument("--token", default=None, help="Bearer token. Defaults to PROJECT_CONTROL_PROBE_TOKEN or API_TOKEN.")
    parser.add_argument("--project-code")
    parser.add_argument("--discipline-code")
    parser.add_argument("--organization-id", action="append", type=int, default=[])
    parser.add_argument("--organization-ids", action="append", default=[])
    parser.add_argument("--organization-contract-id", type=int)
    parser.add_argument("--work-package")
    parser.add_argument("--activity-code")
    parser.add_argument("--pms-template-code")
    parser.add_argument("--qc-status")
    parser.add_argument("--measurement-status")
    parser.add_argument("--date-from")
    parser.add_argument("--date-to")
    parser.add_argument("--search")
    parser.add_argument("--page", type=int, default=1)
    parser.add_argument("--page-size", type=int, default=50)
    parser.add_argument("--quick-filter", action="append", default=[])
    parser.add_argument(
        "--critical-filters-only",
        action="store_true",
        help="Measure only all/warning/qc_failed when no --quick-filter is provided.",
    )
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--timeout", type=float, default=60.0)
    parser.add_argument("--summary", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument("--include-summary", action=argparse.BooleanOptionalAction, default=False)
    parser.add_argument("--include-boq-items", action=argparse.BooleanOptionalAction, default=False)
    parser.add_argument(
        "--include-qc",
        action=argparse.BooleanOptionalAction,
        default=False,
        help="Include QC payload in table rows. Defaults to false to match the Project Control UI fast path.",
    )
    parser.add_argument("--probe-boq-detail", action="store_true")
    parser.add_argument("--payment-summary", action="store_true")
    parser.add_argument("--out")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv or sys.argv[1:])
    if args.repeat < 1:
        raise SystemExit("--repeat must be at least 1.")
    if args.page < 1:
        raise SystemExit("--page must be at least 1.")
    if args.page_size < 1:
        raise SystemExit("--page-size must be at least 1.")
    result = run_probe(args)
    text = json.dumps(result, ensure_ascii=False, indent=2)
    print(text)
    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(text + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
