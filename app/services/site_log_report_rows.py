from __future__ import annotations

from datetime import datetime
from typing import Any

from app.services.site_log_report_table import normalize_report_section

LOG_TYPE_LABELS = {"DAILY": "روزانه", "WEEKLY": "هفتگی", "SAFETY_INCIDENT": "حادثه ایمنی"}
STATUS_LABELS = {"DRAFT": "پیش‌نویس", "SUBMITTED": "ارسال‌شده", "RETURNED": "برگشت‌شده", "VERIFIED": "تاییدشده"}
WORK_STATUSES = {"ACTIVE", "HOLIDAY", "INACTIVE"}
WORK_STATUS_LABELS = {"ACTIVE": "فعال", "HOLIDAY": "تعطیل", "INACTIVE": "غیرفعال"}


def _norm(value: Any) -> str:
    return str(value or "").strip()


def _upper(value: Any) -> str:
    return _norm(value).upper()


def _to_iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _to_int(value: Any) -> int | None:
    if value is None:
        return None
    try:
        parsed = int(value)
    except Exception:
        return None
    return parsed if parsed >= 0 else None


def _safe_work_status(value: str | None, default: str = "ACTIVE") -> str:
    code = _upper(value) or _upper(default)
    if code in WORK_STATUSES:
        return code
    fallback = _upper(default)
    return fallback if fallback in WORK_STATUSES else "ACTIVE"


def _choice_label(labels: dict[str, dict[str, Any]] | None, catalog_type: str, code: Any) -> str | None:
    value = _upper(code)
    if not value:
        return None
    return (labels or {}).get(catalog_type, {}).get(value) or value


def _material_metadata(labels: dict[str, dict[str, Any]] | None, code: Any) -> dict[str, Any]:
    value = _upper(code)
    if not value:
        return {}
    metadata = (labels or {}).get("material_meta", {}).get(value)
    return metadata if isinstance(metadata, dict) else {}


def _sum_number(rows: list[Any], attr: str) -> float:
    return round(sum(float(getattr(row, attr, None) or 0) for row in rows), 2)


def _avg_number(values: list[float]) -> float | None:
    return round(sum(values) / len(values), 2) if values else None


def site_log_report_base_fields(row: Any, catalog_labels: dict[str, dict[str, Any]] | None = None) -> dict[str, Any]:
    log_type_code = _upper(row.log_type)
    status_code = _upper(row.status_code)
    work_status_code = _safe_work_status(row.work_status)
    return {
        "log_id": row.id,
        "log_no": row.log_no,
        "log_type": log_type_code,
        "log_type_label": LOG_TYPE_LABELS.get(log_type_code, log_type_code),
        "work_status": work_status_code,
        "work_status_label": WORK_STATUS_LABELS.get(work_status_code, work_status_code),
        "project_code": row.project_code,
        "discipline_code": row.discipline_code,
        "organization_id": row.organization_id,
        "organization_name": row.organization.name if row.organization else None,
        "organization_contract_id": row.organization_contract_id,
        "contract_number": row.contract_number,
        "contract_subject": row.contract_subject,
        "contract_block": row.contract_block,
        "log_date": _to_iso(row.log_date),
        "shift": row.shift,
        "shift_label": _choice_label(catalog_labels, "shift", row.shift),
        "status_code": status_code,
        "status_label": STATUS_LABELS.get(status_code, status_code),
        "created_at": _to_iso(row.created_at),
        "updated_at": _to_iso(row.updated_at),
    }


def site_log_attachment_count_index(row: Any) -> dict[tuple[str, int], int]:
    attachments_by_section_row_id: dict[tuple[str, int], int] = {}
    for attachment in row.attachments or []:
        section = _upper(attachment.section_code)
        row_id = _to_int(attachment.row_id)
        if not row_id:
            continue
        attachments_by_section_row_id[(section, row_id)] = attachments_by_section_row_id.get((section, row_id), 0) + 1
    return attachments_by_section_row_id


def indexed_site_log_row_attachment_count(
    attachments_by_section_row_id: dict[tuple[str, int], int],
    section_code: str,
    sort_order: Any,
    db_row_id: Any = None,
) -> int:
    target_ids: list[int] = []
    stable_id = _to_int(db_row_id)
    if stable_id:
        target_ids.append(int(stable_id))
    ordinal_id = int(_to_int(sort_order) or 0) + 1
    if ordinal_id not in target_ids:
        target_ids.append(ordinal_id)
    section = _upper(section_code)
    return sum(attachments_by_section_row_id.get((section, row_id), 0) for row_id in target_ids)


def site_log_row_attachment_count(row: Any, section_code: str, sort_order: Any, db_row_id: Any = None) -> int:
    return indexed_site_log_row_attachment_count(
        site_log_attachment_count_index(row),
        section_code,
        sort_order,
        db_row_id,
    )


def site_log_report_row(row: Any, catalog_labels: dict[str, dict[str, Any]] | None = None) -> dict[str, Any]:
    manpower_rows = list(row.manpower_rows or [])
    equipment_rows = list(row.equipment_rows or [])
    activity_rows = list(row.activity_rows or [])
    claimed_progress_values = [float(x.claimed_progress_pct) for x in activity_rows if x.claimed_progress_pct is not None]
    verified_progress_values = [float(x.verified_progress_pct) for x in activity_rows if x.verified_progress_pct is not None]
    claimed_progress = _avg_number(claimed_progress_values)
    verified_progress = _avg_number(verified_progress_values)
    claimed_manpower_count = _sum_number(manpower_rows, "claimed_count")
    verified_manpower_count = _sum_number(manpower_rows, "verified_count")
    claimed_manpower_hours = _sum_number(manpower_rows, "claimed_hours")
    verified_manpower_hours = _sum_number(manpower_rows, "verified_hours")
    claimed_equipment_count = _sum_number(equipment_rows, "claimed_count")
    verified_equipment_count = _sum_number(equipment_rows, "verified_count")
    claimed_equipment_hours = _sum_number(equipment_rows, "claimed_hours")
    verified_equipment_hours = _sum_number(equipment_rows, "verified_hours")
    return {
        **site_log_report_base_fields(row, catalog_labels),
        "claimed_manpower_count": claimed_manpower_count,
        "verified_manpower_count": verified_manpower_count,
        "manpower_count_delta": round(verified_manpower_count - claimed_manpower_count, 2),
        "claimed_manpower_hours": claimed_manpower_hours,
        "verified_manpower_hours": verified_manpower_hours,
        "manpower_hours_delta": round(verified_manpower_hours - claimed_manpower_hours, 2),
        "claimed_equipment_count": claimed_equipment_count,
        "verified_equipment_count": verified_equipment_count,
        "equipment_count_delta": round(verified_equipment_count - claimed_equipment_count, 2),
        "claimed_equipment_hours": claimed_equipment_hours,
        "verified_equipment_hours": verified_equipment_hours,
        "equipment_hours_delta": round(verified_equipment_hours - claimed_equipment_hours, 2),
        "activity_count": len(activity_rows),
        "claimed_avg_progress_pct": claimed_progress,
        "verified_avg_progress_pct": verified_progress,
        "progress_delta_pct": (
            round((verified_progress or 0.0) - (claimed_progress or 0.0), 2)
            if claimed_progress is not None or verified_progress is not None
            else None
        ),
        "qc_test_count": int(row.qc_test_count or 0),
        "qc_inspection_count": int(row.qc_inspection_count or 0),
        "qc_open_ncr_count": int(row.qc_open_ncr_count or 0),
        "qc_open_punch_count": int(row.qc_open_punch_count or 0),
        "issue_count": len(row.issue_rows or []),
        "attachment_row_count": len(row.attachment_rows or []),
        "attachment_count": len(row.attachments or []),
    }


def site_log_report_section_rows(
    row: Any,
    report_section: str,
    catalog_labels: dict[str, dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    section = normalize_report_section(report_section)
    if section == "general":
        return [site_log_report_row(row, catalog_labels)]

    base = site_log_report_base_fields(row, catalog_labels)
    attachment_counts = site_log_attachment_count_index(row)
    rows: list[dict[str, Any]] = []
    if section == "manpower":
        for item in sorted(row.manpower_rows or [], key=lambda v: (v.sort_order or 0, v.id or 0)):
            claimed_count = float(item.claimed_count or 0)
            verified_count = float(item.verified_count or 0)
            claimed_hours = float(item.claimed_hours or 0)
            verified_hours = float(item.verified_hours or 0)
            rows.append(
                {
                    **base,
                    "row_id": item.id,
                    "row_sort_order": item.sort_order,
                    "work_section_label": item.work_section_label,
                    "work_block": getattr(item, "work_block", None),
                    "work_location": item.work_location,
                    "work_floor": item.work_floor,
                    "role_code": item.role_code,
                    "role_label": item.role_label,
                    "claimed_count": round(claimed_count, 2),
                    "verified_count": round(verified_count, 2),
                    "count_delta": round(verified_count - claimed_count, 2),
                    "claimed_hours": round(claimed_hours, 2),
                    "verified_hours": round(verified_hours, 2),
                    "hours_delta": round(verified_hours - claimed_hours, 2),
                    "note": item.note,
                    "row_attachment_count": indexed_site_log_row_attachment_count(
                        attachment_counts, "MANPOWER", item.sort_order, item.id
                    ),
                }
            )
        return rows

    if section == "equipment":
        for item in sorted(row.equipment_rows or [], key=lambda v: (v.sort_order or 0, v.id or 0)):
            claimed_count = float(item.claimed_count or 0)
            verified_count = float(item.verified_count or 0)
            claimed_hours = float(item.claimed_hours or 0)
            verified_hours = float(item.verified_hours or 0)
            rows.append(
                {
                    **base,
                    "row_id": item.id,
                    "row_sort_order": item.sort_order,
                    "equipment_code": item.equipment_code,
                    "equipment_label": item.equipment_label,
                    "work_block": getattr(item, "work_block", None),
                    "work_location": item.work_location,
                    "work_floor": item.work_floor,
                    "claimed_count": round(claimed_count, 2),
                    "verified_count": round(verified_count, 2),
                    "count_delta": round(verified_count - claimed_count, 2),
                    "claimed_status": item.claimed_status,
                    "verified_status": item.verified_status,
                    "claimed_hours": round(claimed_hours, 2),
                    "verified_hours": round(verified_hours, 2),
                    "hours_delta": round(verified_hours - claimed_hours, 2),
                    "note": item.note,
                    "row_attachment_count": indexed_site_log_row_attachment_count(
                        attachment_counts, "EQUIPMENT", item.sort_order, item.id
                    ),
                }
            )
        return rows

    if section == "material":
        for item in sorted(row.material_rows or [], key=lambda v: (v.sort_order or 0, v.id or 0)):
            material_meta = _material_metadata(catalog_labels, item.material_code)
            rows.append(
                {
                    **base,
                    "row_id": item.id,
                    "row_sort_order": item.sort_order,
                    "material_code": item.material_code,
                    "material_title": item.title,
                    "category": material_meta.get("category"),
                    "main_group": material_meta.get("main_group"),
                    "technical_specs": material_meta.get("technical_specs"),
                    "consumption_block": getattr(item, "consumption_block", None),
                    "consumption_location": item.consumption_location,
                    "consumption_floor": item.consumption_floor,
                    "unit": item.unit,
                    "consumed_quantity": round(float(item.consumed_quantity or 0), 2),
                    "cumulative_quantity": round(float(item.cumulative_quantity or 0), 2),
                    "note": item.note,
                    "row_attachment_count": indexed_site_log_row_attachment_count(
                        attachment_counts, "MATERIAL", item.sort_order, item.id
                    ),
                }
            )
        return rows

    if section == "activity":
        for item in sorted(row.activity_rows or [], key=lambda v: (v.sort_order or 0, v.id or 0)):
            claimed = float(item.claimed_progress_pct) if item.claimed_progress_pct is not None else None
            verified = float(item.verified_progress_pct) if item.verified_progress_pct is not None else None
            rows.append(
                {
                    **base,
                    "row_id": item.id,
                    "row_sort_order": item.sort_order,
                    "activity_code": item.activity_code,
                    "activity_title": item.activity_title,
                    "pms_step_title": item.pms_step_title,
                    "block": getattr(item, "block", None),
                    "floor": item.floor,
                    "unit": item.unit,
                    "today_quantity": round(float(item.today_quantity or 0), 2),
                    "cumulative_quantity": round(float(item.cumulative_quantity or 0), 2),
                    "personnel_count": int(item.personnel_count or 0),
                    "claimed_progress_pct": round(claimed, 2) if claimed is not None else None,
                    "verified_progress_pct": round(verified, 2) if verified is not None else None,
                    "progress_delta_pct": (
                        round((verified or 0.0) - (claimed or 0.0), 2)
                        if claimed is not None or verified is not None
                        else None
                    ),
                    "activity_status": item.activity_status,
                    "stop_reason": item.stop_reason,
                    "note": item.note,
                    "row_attachment_count": indexed_site_log_row_attachment_count(
                        attachment_counts, "ACTIVITY", item.sort_order, item.id
                    ),
                }
            )
        return rows
    if section == "issue":
        for item in sorted(row.issue_rows or [], key=lambda v: (v.sort_order or 0, v.id or 0)):
            reviewed_by = getattr(item, "reviewed_by_user", None)
            rows.append(
                {
                    **base,
                    "row_id": item.id,
                    "row_sort_order": item.sort_order,
                    "issue_type": item.issue_type,
                    "issue_type_label": _choice_label(catalog_labels, "issue_type", item.issue_type),
                    "description": item.description,
                    "responsible_party": item.responsible_party,
                    "due_date": _to_iso(item.due_date),
                    "status": item.status,
                    "note": item.note,
                    "review_note": item.review_note,
                    "reviewed_by_name": getattr(reviewed_by, "full_name", None)
                    or getattr(reviewed_by, "username", None),
                    "reviewed_at": _to_iso(item.reviewed_at),
                    "row_attachment_count": indexed_site_log_row_attachment_count(
                        attachment_counts, "ISSUE", item.sort_order, item.id
                    ),
                }
            )
        return rows
    return []
