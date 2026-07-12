from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.db.models import (
    SiteLog,
    SiteLogActivityRow,
    SiteLogAttachmentRow,
    SiteLogEquipmentRow,
    SiteLogIssueRow,
    SiteLogManpowerRow,
    SiteLogMaterialRow,
)

WORK_STATUSES = {"ACTIVE", "HOLIDAY", "INACTIVE"}
WORK_STATUS_LABELS = {
    "ACTIVE": "\u0641\u0639\u0627\u0644",
    "HOLIDAY": "\u062a\u0639\u0637\u06cc\u0644",
    "INACTIVE": "\u063a\u06cc\u0631\u0641\u0639\u0627\u0644",
}


def _norm(value: Any) -> str:
    return str(value or "").strip()


def _upper(value: Any) -> str:
    return _norm(value).upper()


def _to_iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _safe_work_status(value: str | None, default: str = "ACTIVE") -> str:
    code = _upper(value) or _upper(default)
    if code in WORK_STATUSES:
        return code
    fallback = _upper(default)
    return fallback if fallback in WORK_STATUSES else "ACTIVE"


def _choice_label(labels: dict[str, dict[str, str]] | None, catalog_type: str, code: Any) -> str | None:
    value = _upper(code)
    if not value:
        return None
    return (labels or {}).get(catalog_type, {}).get(value) or value


def site_log_list_counts(db: Session, site_log_ids: list[int]) -> dict[int, dict[str, int]]:
    ids = [int(value) for value in site_log_ids if int(value or 0) > 0]
    counts: dict[int, dict[str, int]] = {site_log_id: {} for site_log_id in ids}
    if not ids:
        return counts

    count_specs = (
        ("manpower_count", SiteLogManpowerRow),
        ("equipment_count", SiteLogEquipmentRow),
        ("activity_count", SiteLogActivityRow),
        ("material_count", SiteLogMaterialRow),
        ("issue_count", SiteLogIssueRow),
        ("attachment_row_count", SiteLogAttachmentRow),
    )
    for key, model in count_specs:
        rows = (
            db.query(model.site_log_id, func.count(model.id))
            .filter(model.site_log_id.in_(ids))
            .group_by(model.site_log_id)
            .all()
        )
        for site_log_id, count in rows:
            counts.setdefault(int(site_log_id), {})[key] = int(count or 0)
    return counts


def serialize_site_log_list_row(
    row: SiteLog,
    counts: dict[str, int] | None = None,
    catalog_labels: dict[str, dict[str, str]] | None = None,
) -> dict[str, Any]:
    count_values = counts or {}
    work_status = _safe_work_status(row.work_status)
    return {
        "id": row.id,
        "log_no": row.log_no,
        "log_type": row.log_type,
        "project_code": row.project_code,
        "discipline_code": row.discipline_code,
        "organization_id": row.organization_id,
        "organization_name": row.organization.name if row.organization else None,
        "organization_contract_id": row.organization_contract_id,
        "log_date": _to_iso(row.log_date),
        "work_status": work_status,
        "work_status_label": WORK_STATUS_LABELS.get(work_status, row.work_status),
        "shift": row.shift,
        "shift_label": _choice_label(catalog_labels, "shift", row.shift),
        "contract_number": row.contract_number,
        "contract_subject": row.contract_subject,
        "contract_block": row.contract_block,
        "qc_test_count": row.qc_test_count,
        "qc_inspection_count": row.qc_inspection_count,
        "qc_open_ncr_count": row.qc_open_ncr_count,
        "qc_open_punch_count": row.qc_open_punch_count,
        "qc_summary_note": row.qc_summary_note,
        "qc_snapshot_at": _to_iso(row.qc_snapshot_at),
        "weather": row.weather,
        "weather_label": _choice_label(catalog_labels, "weather", row.weather),
        "summary": row.summary,
        "current_work_summary": row.current_work_summary,
        "next_plan_summary": row.next_plan_summary,
        "status_code": row.status_code,
        "created_by_id": row.created_by_id,
        "created_by_name": row.created_by.full_name if row.created_by else None,
        "submitted_by_id": row.submitted_by_id,
        "submitted_by_name": row.submitted_by.full_name if row.submitted_by else None,
        "submitted_at": _to_iso(row.submitted_at),
        "verified_by_id": row.verified_by_id,
        "verified_by_name": row.verified_by.full_name if row.verified_by else None,
        "verified_at": _to_iso(row.verified_at),
        "created_at": _to_iso(row.created_at),
        "updated_at": _to_iso(row.updated_at),
        "manpower_count": int(count_values.get("manpower_count", 0)),
        "equipment_count": int(count_values.get("equipment_count", 0)),
        "activity_count": int(count_values.get("activity_count", 0)),
        "material_count": int(count_values.get("material_count", 0)),
        "issue_count": int(count_values.get("issue_count", 0)),
        "attachment_row_count": int(count_values.get("attachment_row_count", 0)),
    }
