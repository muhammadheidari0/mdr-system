from __future__ import annotations

from datetime import date, datetime
from typing import Any

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.api.dependencies import User
from app.services.power_bi_tokens import PowerBiReportAccess
from app.services.site_log_report_query import site_log_report_query
from app.services.site_log_report_rows import site_log_report_section_rows
from app.services.site_log_report_table import (
    SITE_LOG_REPORT_SECTION_LABELS,
    normalize_report_section,
    site_log_report_columns,
    site_log_table_summary,
    sort_site_log_report_rows,
)


def _norm(value: Any) -> str:
    return str(value or "").strip()


def _normalize_report_section_or_400(value: str | None) -> str:
    try:
        return normalize_report_section(value)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def build_site_log_table_payload(
    db: Session,
    user: User | None,
    *,
    bi_access: PowerBiReportAccess | None = None,
    project_code: str | None = None,
    discipline_code: str | None = None,
    log_type: str | None = None,
    status_code: str | None = None,
    organization_id: int | None = None,
    organization_contract_id: int | None = None,
    log_date_from: date | datetime | None = None,
    log_date_to: date | datetime | None = None,
    search: str | None = None,
    page: int = 1,
    page_size: int = 50,
    sort_by: str = "log_date",
    sort_dir: str = "desc",
    report_section: str = "general",
    include_all_rows: bool = False,
    catalog_labels: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    section = _normalize_report_section_or_400(report_section)
    allowed_section_keys = {section, f"site_{section}"}
    if bi_access and bi_access.allowed_report_sections and not (allowed_section_keys & set(bi_access.allowed_report_sections)):
        raise HTTPException(status_code=403, detail="Power BI token is not allowed for this report section.")
    rows: list[dict[str, Any]] = []
    for row in site_log_report_query(
        db,
        user,
        bi_access=bi_access,
        project_code=project_code,
        discipline_code=discipline_code,
        log_type=log_type,
        status_code=status_code,
        organization_id=organization_id,
        organization_contract_id=organization_contract_id,
        log_date_from=log_date_from,
        log_date_to=log_date_to,
        search=search,
        report_section=section,
    ).all():
        rows.extend(site_log_report_section_rows(row, section, catalog_labels))
    sorted_rows = sort_site_log_report_rows(rows, sort_by, sort_dir, section)
    total = len(sorted_rows)
    safe_page_size = max(1, int(page_size or 50))
    safe_page = max(1, int(page or 1))
    pages = max(1, (total + safe_page_size - 1) // safe_page_size)
    if include_all_rows:
        page_rows = sorted_rows
    else:
        offset = (safe_page - 1) * safe_page_size
        page_rows = sorted_rows[offset : offset + safe_page_size]
    return {
        "ok": True,
        "report_section": section,
        "report_section_label": SITE_LOG_REPORT_SECTION_LABELS.get(section, section),
        "summary": site_log_table_summary(sorted_rows),
        "columns": site_log_report_columns(section),
        "data": page_rows,
        "pagination": {
            "page": safe_page,
            "page_size": safe_page_size,
            "total": total,
            "pages": pages,
            "has_prev": safe_page > 1,
            "has_next": safe_page < pages,
        },
        "sort": {"sort_by": sort_by, "sort_dir": "desc" if _norm(sort_dir).lower() == "desc" else "asc"},
    }
