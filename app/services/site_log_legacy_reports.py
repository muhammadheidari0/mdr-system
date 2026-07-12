from __future__ import annotations

from datetime import date, datetime
from typing import Any

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.api.dependencies import User
from app.db.models import SiteLog
from app.services.site_log_report_query import site_log_report_query


def _to_iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _avg(values: list[float]) -> float | None:
    return round(sum(values) / len(values), 2) if values else None


def _base_report_query(
    db: Session,
    user: User,
    *,
    project_code: str | None = None,
    discipline_code: str | None = None,
    log_type: str | None = None,
    log_date_from: date | datetime | None = None,
    log_date_to: date | datetime | None = None,
    report_section: str = "general",
):
    return site_log_report_query(
        db,
        user,
        project_code=project_code,
        discipline_code=discipline_code,
        log_type=log_type,
        log_date_from=log_date_from,
        log_date_to=log_date_to,
        report_section=report_section,
    )


def build_site_log_volume_report(
    db: Session,
    user: User,
    *,
    project_code: str | None = None,
    discipline_code: str | None = None,
    log_type: str | None = None,
    log_date_from: date | datetime | None = None,
    log_date_to: date | datetime | None = None,
) -> dict[str, Any]:
    query = _base_report_query(
        db,
        user,
        project_code=project_code,
        discipline_code=discipline_code,
        log_type=log_type,
        log_date_from=log_date_from,
        log_date_to=log_date_to,
    ).enable_eagerloads(False)
    count = int(query.order_by(None).count())
    by_type = {
        str(code or ""): int(total or 0)
        for code, total in query.with_entities(SiteLog.log_type, func.count(SiteLog.id))
        .order_by(None)
        .group_by(SiteLog.log_type)
        .all()
        if code
    }
    by_status = {
        str(code or ""): int(total or 0)
        for code, total in query.with_entities(SiteLog.status_code, func.count(SiteLog.id))
        .order_by(None)
        .group_by(SiteLog.status_code)
        .all()
        if code
    }
    return {"ok": True, "count": count, "summary": {"total": count, "by_type": by_type, "by_status": by_status}}


def build_site_log_variance_report(
    db: Session,
    user: User,
    *,
    project_code: str | None = None,
    discipline_code: str | None = None,
    log_type: str | None = None,
    log_date_from: date | datetime | None = None,
    log_date_to: date | datetime | None = None,
    limit: int = 1000,
) -> dict[str, Any]:
    rows = (
        _base_report_query(
            db,
            user,
            project_code=project_code,
            discipline_code=discipline_code,
            log_type=log_type,
            log_date_from=log_date_from,
            log_date_to=log_date_to,
            report_section="general",
        )
        .order_by(SiteLog.log_date.desc(), SiteLog.id.desc())
        .limit(limit)
        .all()
    )
    data: list[dict[str, Any]] = []
    totals = {
        "manpower_count_delta": 0.0,
        "manpower_hours_delta": 0.0,
        "equipment_count_delta": 0.0,
        "equipment_hours_delta": 0.0,
        "activity_progress_delta": 0.0,
    }
    for row in rows:
        manpower_rows = list(row.manpower_rows or [])
        equipment_rows = list(row.equipment_rows or [])
        activity_rows = list(row.activity_rows or [])
        claimed_manpower_count = sum(float(item.claimed_count or 0) for item in manpower_rows)
        verified_manpower_count = sum(float(item.verified_count or 0) for item in manpower_rows)
        claimed_manpower_hours = sum(float(item.claimed_hours or 0) for item in manpower_rows)
        verified_manpower_hours = sum(float(item.verified_hours or 0) for item in manpower_rows)
        claimed_equipment_count = sum(float(item.claimed_count or 0) for item in equipment_rows)
        verified_equipment_count = sum(float(item.verified_count or 0) for item in equipment_rows)
        claimed_equipment_hours = sum(float(item.claimed_hours or 0) for item in equipment_rows)
        verified_equipment_hours = sum(float(item.verified_hours or 0) for item in equipment_rows)
        claimed_progress = sum(float(item.claimed_progress_pct or 0) for item in activity_rows)
        verified_progress = sum(float(item.verified_progress_pct or 0) for item in activity_rows)
        output = {
            "id": row.id,
            "log_no": row.log_no,
            "log_type": row.log_type,
            "log_date": _to_iso(row.log_date),
            "status_code": row.status_code,
            "manpower_count_delta": round(verified_manpower_count - claimed_manpower_count, 2),
            "manpower_hours_delta": round(verified_manpower_hours - claimed_manpower_hours, 2),
            "equipment_count_delta": round(verified_equipment_count - claimed_equipment_count, 2),
            "equipment_hours_delta": round(verified_equipment_hours - claimed_equipment_hours, 2),
            "activity_progress_delta": round(verified_progress - claimed_progress, 2),
        }
        data.append(output)
        for key in totals:
            totals[key] += float(output[key] or 0)
    return {
        "ok": True,
        "count": len(data),
        "summary": {key: round(float(value), 2) for key, value in totals.items()},
        "data": data,
    }


def build_site_log_progress_report(
    db: Session,
    user: User,
    *,
    project_code: str | None = None,
    discipline_code: str | None = None,
    log_type: str | None = None,
    log_date_from: date | datetime | None = None,
    log_date_to: date | datetime | None = None,
    limit: int = 1000,
) -> dict[str, Any]:
    rows = (
        _base_report_query(
            db,
            user,
            project_code=project_code,
            discipline_code=discipline_code,
            log_type=log_type,
            log_date_from=log_date_from,
            log_date_to=log_date_to,
            report_section="activity",
        )
        .order_by(SiteLog.log_date.desc(), SiteLog.id.desc())
        .limit(limit)
        .all()
    )
    all_claimed: list[float] = []
    all_verified: list[float] = []
    data: list[dict[str, Any]] = []
    for row in rows:
        claimed = [
            float(item.claimed_progress_pct)
            for item in row.activity_rows or []
            if item.claimed_progress_pct is not None
        ]
        verified = [
            float(item.verified_progress_pct)
            for item in row.activity_rows or []
            if item.verified_progress_pct is not None
        ]
        all_claimed.extend(claimed)
        all_verified.extend(verified)
        data.append(
            {
                "id": row.id,
                "log_no": row.log_no,
                "log_type": row.log_type,
                "log_date": _to_iso(row.log_date),
                "status_code": row.status_code,
                "claimed_avg_progress_pct": _avg(claimed),
                "verified_avg_progress_pct": _avg(verified),
            }
        )
    claimed_avg = _avg(all_claimed)
    verified_avg = _avg(all_verified)
    variance = (
        round((verified_avg or 0.0) - (claimed_avg or 0.0), 2)
        if claimed_avg is not None or verified_avg is not None
        else None
    )
    return {
        "ok": True,
        "count": len(data),
        "summary": {
            "claimed_avg_progress_pct": claimed_avg,
            "verified_avg_progress_pct": verified_avg,
            "variance_pct": variance,
        },
        "data": data,
    }
