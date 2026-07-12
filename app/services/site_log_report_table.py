from __future__ import annotations

import csv
from datetime import date, datetime
from io import StringIO
from typing import Any
from urllib.parse import quote

SITE_LOG_REPORT_SECTIONS = {"general", "manpower", "equipment", "material", "activity", "issue"}
SITE_LOG_REPORT_SECTION_LABELS = {
    "general": "عمومی",
    "manpower": "نفرات",
    "equipment": "تجهیزات",
    "material": "مصالح",
    "activity": "فعالیت",
    "issue": "موانع / ریسک‌ها",
}
CSV_FORMATS = {"standard", "bi", "powerbi", "power_bi"}

_ASCII_DIGIT_TRANSLATION = str.maketrans(
    {
        "۰": "0",
        "۱": "1",
        "۲": "2",
        "۳": "3",
        "۴": "4",
        "۵": "5",
        "۶": "6",
        "۷": "7",
        "۸": "8",
        "۹": "9",
        "٠": "0",
        "١": "1",
        "٢": "2",
        "٣": "3",
        "٤": "4",
        "٥": "5",
        "٦": "6",
        "٧": "7",
        "٨": "8",
        "٩": "9",
    }
)


def _norm(value: Any) -> str:
    return str(value or "").strip()


def _upper(value: Any) -> str:
    return _norm(value).upper()


def _normalize_ascii_text(value: Any) -> str:
    return str(value or "").strip().translate(_ASCII_DIGIT_TRANSLATION)


def _csv_number_cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, (int, float)):
        return f"{float(value):.15g}"
    raw = _normalize_ascii_text(value)
    if not raw or raw in {"-", "—"}:
        return ""
    cleaned = (
        raw.replace("%", "")
        .replace(" ", "")
        .replace("\u00a0", "")
        .replace("٫", ".")
        .replace("٬", "")
        .replace("،", "")
    )
    if "/" in cleaned and cleaned.count("/") == 1 and all(part.replace("-", "", 1).isdigit() for part in cleaned.split("/")):
        cleaned = cleaned.replace("/", ".")
    if "," in cleaned:
        if "." not in cleaned and cleaned.count(",") == 1:
            cleaned = cleaned.replace(",", ".")
        else:
            cleaned = cleaned.replace(",", "")
    try:
        return f"{float(cleaned):.15g}"
    except Exception:
        return cleaned


def _csv_date_cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    raw = _normalize_ascii_text(value)
    if not raw or raw in {"-", "—"}:
        return ""
    try:
        normalized = raw.replace("Z", "+00:00")
        parsed = datetime.fromisoformat(normalized)
        return parsed.date().isoformat()
    except Exception:
        return raw[:10] if len(raw) >= 10 and raw[4:5] == "-" and raw[7:8] == "-" else raw


def _csv_cell(value: Any, column_type: str | None = None, *, for_power_bi: bool = False) -> Any:
    if value is None:
        return ""
    if not for_power_bi:
        if isinstance(value, (datetime, date)):
            return value.isoformat()
        return value
    if column_type in {"number", "percent"}:
        return _csv_number_cell(value)
    if column_type == "date":
        return _csv_date_cell(value)
    return _normalize_ascii_text(value)


def _avg_number(values: list[float]) -> float | None:
    return round(sum(values) / len(values), 2) if values else None


def normalize_report_section(value: str | None) -> str:
    section = str(value or "general").strip().lower()
    if section not in SITE_LOG_REPORT_SECTIONS:
        raise ValueError(f"Unsupported report_section: {value}")
    return section


def _site_log_common_report_columns() -> list[dict[str, Any]]:
    return [
        {"key": "log_no", "label": "شماره گزارش", "type": "text"},
        {"key": "log_date", "label": "تاریخ", "type": "date"},
        {"key": "project_code", "label": "پروژه", "type": "text"},
        {"key": "discipline_code", "label": "دیسپلین", "type": "text"},
        {"key": "organization_name", "label": "سازمان", "type": "text"},
        {"key": "contract_number", "label": "قرارداد", "type": "text"},
        {"key": "contract_subject", "label": "موضوع قرارداد", "type": "text"},
        {"key": "contract_block", "label": "بلوک", "type": "text"},
        {"key": "log_type_label", "label": "نوع گزارش", "type": "text"},
        {"key": "work_status_label", "label": "وضعیت کارگاه", "type": "text"},
        {"key": "shift_label", "label": "شیفت", "type": "text"},
        {"key": "status_label", "label": "وضعیت", "type": "text"},
    ]


def site_log_report_columns(report_section: str = "general") -> list[dict[str, Any]]:
    common = _site_log_common_report_columns()
    section = normalize_report_section(report_section)
    if section == "manpower":
        return common + [
            {"key": "work_section_label", "label": "واحد / بخش کاری", "type": "text"},
            {"key": "work_location", "label": "محل", "type": "text"},
            {"key": "work_floor", "label": "طبقه", "type": "text"},
            {"key": "role_code", "label": "کد نقش", "type": "text"},
            {"key": "role_label", "label": "عنوان نقش", "type": "text"},
            {"key": "claimed_count", "label": "تعداد اعلامی", "type": "number"},
            {"key": "verified_count", "label": "تعداد تاییدی", "type": "number"},
            {"key": "count_delta", "label": "اختلاف تعداد", "type": "number"},
            {"key": "claimed_hours", "label": "ساعت اعلامی", "type": "number"},
            {"key": "verified_hours", "label": "ساعت تاییدی", "type": "number"},
            {"key": "hours_delta", "label": "اختلاف ساعت", "type": "number"},
            {"key": "note", "label": "توضیحات", "type": "text"},
            {"key": "row_attachment_count", "label": "پیوست ردیف", "type": "number"},
            {"key": "log_id", "label": "شناسه گزارش", "type": "number"},
            {"key": "row_id", "label": "شناسه ردیف", "type": "number"},
        ]
    if section == "equipment":
        return common + [
            {"key": "equipment_code", "label": "کد تجهیز", "type": "text"},
            {"key": "equipment_label", "label": "عنوان تجهیز", "type": "text"},
            {"key": "work_location", "label": "محل کارکرد", "type": "text"},
            {"key": "work_floor", "label": "طبقه کارکرد", "type": "text"},
            {"key": "claimed_count", "label": "تعداد اعلامی", "type": "number"},
            {"key": "verified_count", "label": "تعداد تاییدی", "type": "number"},
            {"key": "count_delta", "label": "اختلاف تعداد", "type": "number"},
            {"key": "claimed_status", "label": "وضعیت اعلامی", "type": "text"},
            {"key": "verified_status", "label": "وضعیت تاییدی", "type": "text"},
            {"key": "claimed_hours", "label": "ساعت اعلامی", "type": "number"},
            {"key": "verified_hours", "label": "ساعت تاییدی", "type": "number"},
            {"key": "hours_delta", "label": "اختلاف ساعت", "type": "number"},
            {"key": "note", "label": "توضیحات", "type": "text"},
            {"key": "row_attachment_count", "label": "پیوست ردیف", "type": "number"},
            {"key": "log_id", "label": "شناسه گزارش", "type": "number"},
            {"key": "row_id", "label": "شناسه ردیف", "type": "number"},
        ]
    if section == "material":
        return common + [
            {"key": "material_code", "label": "کد مصالح", "type": "text"},
            {"key": "material_title", "label": "مصالح", "type": "text"},
            {"key": "category", "label": "رشته", "type": "text"},
            {"key": "main_group", "label": "گروه اصلی", "type": "text"},
            {"key": "technical_specs", "label": "مشخصات", "type": "text"},
            {"key": "consumption_location", "label": "محل مصرف", "type": "text"},
            {"key": "consumption_floor", "label": "طبقه مصرف", "type": "text"},
            {"key": "unit", "label": "واحد", "type": "text"},
            {"key": "consumed_quantity", "label": "مصرفی", "type": "number"},
            {"key": "cumulative_quantity", "label": "تجمعی", "type": "number"},
            {"key": "note", "label": "توضیحات", "type": "text"},
            {"key": "row_attachment_count", "label": "پیوست ردیف", "type": "number"},
            {"key": "log_id", "label": "شناسه گزارش", "type": "number"},
            {"key": "row_id", "label": "شناسه ردیف", "type": "number"},
        ]
    if section == "activity":
        return common + [
            {"key": "block", "label": "بلوک", "type": "text"},
            {"key": "floor", "label": "طبقه", "type": "text"},
            {"key": "activity_code", "label": "کد فعالیت", "type": "text"},
            {"key": "activity_title", "label": "عنوان فعالیت", "type": "text"},
            {"key": "pms_step_title", "label": "مرحله PMS", "type": "text"},
            {"key": "unit", "label": "واحد", "type": "text"},
            {"key": "today_quantity", "label": "امروز", "type": "number"},
            {"key": "cumulative_quantity", "label": "تجمعی", "type": "number"},
            {"key": "personnel_count", "label": "تعداد نفرات", "type": "number"},
            {"key": "claimed_progress_pct", "label": "پیشرفت اعلامی", "type": "percent"},
            {"key": "verified_progress_pct", "label": "پیشرفت تاییدی", "type": "percent"},
            {"key": "progress_delta_pct", "label": "اختلاف پیشرفت", "type": "percent"},
            {"key": "activity_status", "label": "وضعیت", "type": "text"},
            {"key": "stop_reason", "label": "دلیل توقف", "type": "text"},
            {"key": "note", "label": "توضیحات", "type": "text"},
            {"key": "row_attachment_count", "label": "پیوست ردیف", "type": "number"},
            {"key": "log_id", "label": "شناسه گزارش", "type": "number"},
            {"key": "row_id", "label": "شناسه ردیف", "type": "number"},
        ]
    if section == "issue":
        return common + [
            {"key": "issue_type", "label": "نوع", "type": "text"},
            {"key": "issue_type_label", "label": "نوع مانع", "type": "text"},
            {"key": "description", "label": "شرح مانع / ریسک", "type": "text"},
            {"key": "responsible_party", "label": "مسئول", "type": "text"},
            {"key": "due_date", "label": "موعد", "type": "date"},
            {"key": "status", "label": "وضعیت", "type": "text"},
            {"key": "note", "label": "توضیح پیمانکار", "type": "text"},
            {"key": "review_note", "label": "نظر مشاور", "type": "text"},
            {"key": "reviewed_by_name", "label": "ثبت‌کننده نظر", "type": "text"},
            {"key": "reviewed_at", "label": "تاریخ نظر", "type": "date"},
            {"key": "row_attachment_count", "label": "پیوست ردیف", "type": "number"},
            {"key": "log_id", "label": "شناسه گزارش", "type": "number"},
            {"key": "row_id", "label": "شناسه ردیف", "type": "number"},
        ]
    return common + [
        {"key": "claimed_manpower_count", "label": "نفرات اعلامی", "type": "number"},
        {"key": "verified_manpower_count", "label": "نفرات تاییدی", "type": "number"},
        {"key": "manpower_count_delta", "label": "اختلاف نفرات", "type": "number"},
        {"key": "claimed_manpower_hours", "label": "ساعت نفرات اعلامی", "type": "number"},
        {"key": "verified_manpower_hours", "label": "ساعت نفرات تاییدی", "type": "number"},
        {"key": "manpower_hours_delta", "label": "اختلاف ساعت نفرات", "type": "number"},
        {"key": "claimed_equipment_count", "label": "تجهیزات اعلامی", "type": "number"},
        {"key": "verified_equipment_count", "label": "تجهیزات تاییدی", "type": "number"},
        {"key": "equipment_count_delta", "label": "اختلاف تجهیزات", "type": "number"},
        {"key": "claimed_equipment_hours", "label": "ساعت تجهیزات اعلامی", "type": "number"},
        {"key": "verified_equipment_hours", "label": "ساعت تجهیزات تاییدی", "type": "number"},
        {"key": "equipment_hours_delta", "label": "اختلاف ساعت تجهیزات", "type": "number"},
        {"key": "activity_count", "label": "تعداد فعالیت", "type": "number"},
        {"key": "claimed_avg_progress_pct", "label": "پیشرفت اعلامی", "type": "percent"},
        {"key": "verified_avg_progress_pct", "label": "پیشرفت تاییدی", "type": "percent"},
        {"key": "progress_delta_pct", "label": "اختلاف پیشرفت", "type": "percent"},
        {"key": "qc_test_count", "label": "QC Test", "type": "number"},
        {"key": "qc_inspection_count", "label": "Inspection", "type": "number"},
        {"key": "qc_open_ncr_count", "label": "NCR باز", "type": "number"},
        {"key": "qc_open_punch_count", "label": "Punch باز", "type": "number"},
        {"key": "issue_count", "label": "موانع", "type": "number"},
        {"key": "attachment_count", "label": "پیوست", "type": "number"},
        {"key": "log_id", "label": "شناسه", "type": "number"},
    ]




def sort_site_log_report_rows(
    rows: list[dict[str, Any]],
    sort_by: str,
    sort_dir: str,
    report_section: str = "general",
) -> list[dict[str, Any]]:
    allowed = {col["key"] for col in site_log_report_columns(report_section)} | {
        "log_type",
        "status_code",
        "created_at",
        "updated_at",
        "organization_id",
        "organization_contract_id",
        "row_sort_order",
    }
    key = sort_by if sort_by in allowed else "log_date"
    reverse = _norm(sort_dir).lower() == "desc"

    def value(row: dict[str, Any]) -> Any:
        current = row.get(key)
        if isinstance(current, (int, float)):
            return current
        return str(current or "").lower()

    present = [row for row in rows if row.get(key) is not None]
    missing = [row for row in rows if row.get(key) is None]
    present.sort(key=value, reverse=reverse)
    return present + missing


def site_log_table_summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    by_status: dict[str, int] = {}
    by_type: dict[str, int] = {}
    claimed_progress = [
        float(row.get("claimed_avg_progress_pct") if row.get("claimed_avg_progress_pct") is not None else row.get("claimed_progress_pct"))
        for row in rows
        if row.get("claimed_avg_progress_pct") is not None or row.get("claimed_progress_pct") is not None
    ]
    verified_progress = [
        float(row.get("verified_avg_progress_pct") if row.get("verified_avg_progress_pct") is not None else row.get("verified_progress_pct"))
        for row in rows
        if row.get("verified_avg_progress_pct") is not None or row.get("verified_progress_pct") is not None
    ]
    for row in rows:
        status = _upper(row.get("status_code"))
        log_type = _upper(row.get("log_type"))
        if status:
            by_status[status] = by_status.get(status, 0) + 1
        if log_type:
            by_type[log_type] = by_type.get(log_type, 0) + 1
    claimed_avg = _avg_number(claimed_progress)
    verified_avg = _avg_number(verified_progress)
    return {
        "total": len(rows),
        "by_status": by_status,
        "by_type": by_type,
        "draft": by_status.get("DRAFT", 0),
        "submitted": by_status.get("SUBMITTED", 0),
        "returned": by_status.get("RETURNED", 0),
        "verified": by_status.get("VERIFIED", 0),
        "claimed_manpower_count": round(sum(float(row.get("claimed_manpower_count") or 0) for row in rows), 2),
        "verified_manpower_count": round(sum(float(row.get("verified_manpower_count") or 0) for row in rows), 2),
        "claimed_manpower_hours": round(sum(float(row.get("claimed_manpower_hours") or 0) for row in rows), 2),
        "verified_manpower_hours": round(sum(float(row.get("verified_manpower_hours") or 0) for row in rows), 2),
        "claimed_equipment_count": round(sum(float(row.get("claimed_equipment_count") or 0) for row in rows), 2),
        "verified_equipment_count": round(sum(float(row.get("verified_equipment_count") or 0) for row in rows), 2),
        "claimed_equipment_hours": round(sum(float(row.get("claimed_equipment_hours") or 0) for row in rows), 2),
        "verified_equipment_hours": round(sum(float(row.get("verified_equipment_hours") or 0) for row in rows), 2),
        "claimed_count": round(sum(float(row.get("claimed_count") or 0) for row in rows), 2),
        "verified_count": round(sum(float(row.get("verified_count") or 0) for row in rows), 2),
        "count_delta": round(sum(float(row.get("count_delta") or 0) for row in rows), 2),
        "claimed_hours": round(sum(float(row.get("claimed_hours") or 0) for row in rows), 2),
        "verified_hours": round(sum(float(row.get("verified_hours") or 0) for row in rows), 2),
        "hours_delta": round(sum(float(row.get("hours_delta") or 0) for row in rows), 2),
        "consumed_quantity": round(sum(float(row.get("consumed_quantity") or 0) for row in rows), 2),
        "cumulative_quantity": round(sum(float(row.get("cumulative_quantity") or 0) for row in rows), 2),
        "personnel_count": sum(int(row.get("personnel_count") or 0) for row in rows),
        "row_attachment_count": sum(int(row.get("row_attachment_count") or 0) for row in rows),
        "activity_count": sum(int(row.get("activity_count") or 0) for row in rows),
        "issue_count": sum(int(row.get("issue_count") or 0) for row in rows),
        "issue_reviewed_count": sum(1 for row in rows if _norm(row.get("review_note"))),
        "issue_without_review_count": sum(
            1 for row in rows if "review_note" in row and not _norm(row.get("review_note"))
        ),
        "issue_open_count": sum(1 for row in rows if _upper(row.get("status")) in {"OPEN", "PENDING"}),
        "attachment_count": sum(int(row.get("attachment_count") or 0) for row in rows),
        "qc_open_ncr_count": sum(int(row.get("qc_open_ncr_count") or 0) for row in rows),
        "qc_open_punch_count": sum(int(row.get("qc_open_punch_count") or 0) for row in rows),
        "claimed_avg_progress_pct": claimed_avg,
        "verified_avg_progress_pct": verified_avg,
        "progress_delta_pct": (
            round((verified_avg or 0.0) - (claimed_avg or 0.0), 2)
            if claimed_avg is not None or verified_avg is not None
            else None
        ),
    }




def normalize_site_log_report_csv_format(value: Any) -> str:
    csv_format = str(value or "standard").strip().lower()
    if not csv_format:
        return "standard"
    if csv_format not in CSV_FORMATS:
        raise ValueError(f"Unsupported CSV format: {value}")
    return "bi" if csv_format != "standard" else "standard"


def site_log_report_csv_bytes(payload: dict[str, Any], *, csv_format: str = "standard") -> bytes:
    normalized_format = normalize_site_log_report_csv_format(csv_format)
    columns = list(payload["columns"])
    fieldnames = [column["key"] for column in columns]
    column_types = {column["key"]: column.get("type") for column in columns}
    for_power_bi = normalized_format == "bi"
    buffer = StringIO()
    writer = csv.DictWriter(buffer, fieldnames=fieldnames, extrasaction="ignore")
    writer.writeheader()
    for row in payload["data"]:
        writer.writerow({key: _csv_cell(row.get(key), column_types.get(key), for_power_bi=for_power_bi) for key in fieldnames})
    return buffer.getvalue().encode("utf-8-sig")


def site_log_report_csv_filename(section: Any, now: datetime | None = None) -> str:
    safe_section = normalize_report_section(str(section or "general"))
    stamp = (now or datetime.utcnow()).strftime("%Y%m%d-%H%M%S")
    return f"site-log-report-{safe_section}-{stamp}.csv"


def site_log_report_csv_headers(filename: str) -> dict[str, str]:
    return {
        "Content-Disposition": f"attachment; filename=\"{filename}\"; filename*=UTF-8''{quote(filename)}",
        "Cache-Control": "no-store",
    }
