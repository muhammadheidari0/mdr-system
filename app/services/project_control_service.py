from __future__ import annotations

import csv
from datetime import date, datetime
from io import StringIO
from typing import Any

from fastapi import HTTPException
from sqlalchemy import or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload, selectinload

from app.api.dependencies import User, apply_organization_query_filters, apply_scope_query_filters
from app.db.models import (
    PermitQcPermit,
    PermitQcPermitStation,
    PermitQcTemplate,
    PermitQcTemplateAssignment,
    ProjectControlActivityMeasurementState,
    ProjectControlActivityQcFeedback,
    SiteLog,
    SiteLogActivityCatalog,
    SiteLogActivityPmsMapping,
    SiteLogActivityRow,
)


QC_STATUSES = {"PENDING", "PASSED", "FAILED", "NA"}
ACTIVITY_QC_FEEDBACK_STATUSES = {"APPROVED", "RETURNED", "REJECTED"}
MEASUREMENT_STATUSES = {"DRAFT", "MEASURED", "VERIFIED"}
EDITABLE_MEASUREMENT_STATUSES = {"DRAFT", "MEASURED"}
IGNORED_PERMIT_QC_STATUSES = {"DRAFT", "CANCELLED"}


WIDE_COLUMNS: list[tuple[str, str]] = [
    ("row_id", "Row ID"),
    ("log_id", "Log ID"),
    ("log_no", "Log No"),
    ("log_date", "Log Date"),
    ("status_code", "Log Status"),
    ("project_code", "Project"),
    ("discipline_code", "Discipline"),
    ("organization_id", "Organization ID"),
    ("organization_name", "Organization"),
    ("organization_contract_id", "Contract ID"),
    ("contract_number", "Contract No"),
    ("contract_subject", "Contract Subject"),
    ("activity_code", "Activity Code"),
    ("activity_title", "Activity Title"),
    ("location", "Location"),
    ("contractor_unit", "Contractor Unit"),
    ("contractor_today_quantity", "Contractor Today Qty"),
    ("contractor_cumulative_quantity", "Contractor Cumulative Qty"),
    ("supervisor_unit", "Supervisor Unit"),
    ("supervisor_today_quantity", "Supervisor Today Qty"),
    ("supervisor_cumulative_quantity", "Supervisor Cumulative Qty"),
    ("supervisor_approved_quantity", "Supervisor Approved Qty"),
    ("claimed_progress_pct", "Claimed Progress %"),
    ("verified_progress_pct", "Verified Progress %"),
    ("pms_template_code", "PMS Template"),
    ("pms_step_code", "Current PMS Step"),
    ("pms_step_title", "Current PMS Step Title"),
    ("pms_step_weight_pct", "Current PMS Weight %"),
    ("supervisor_pms_step_code", "Supervisor PMS Step"),
    ("supervisor_pms_step_title", "Supervisor PMS Step Title"),
    ("supervisor_pms_step_weight_pct", "Supervisor PMS Weight %"),
    ("qc_status", "QC Status"),
    ("qc_source", "QC Source"),
    ("effective_qc_status", "Effective QC Status"),
    ("work_package", "Work Package"),
    ("linked_count", "Linked Permit/QC Count"),
    ("qc_at", "QC At"),
    ("qc_by_user_id", "QC By"),
    ("qc_note", "QC Note"),
    ("measurement_status", "Measurement Status"),
    ("measurement_updated_at", "Measurement Updated At"),
    ("measurement_updated_by_user_id", "Measurement Updated By"),
    ("note", "Note"),
]

LONG_EXTRA_COLUMNS: list[tuple[str, str]] = [
    ("step_code", "Step Code"),
    ("step_title", "Step Title"),
    ("step_weight_pct", "Step Weight %"),
    ("is_current_step", "Is Current Step"),
]


def _norm(value: Any) -> str:
    return str(value or "").strip()


def _upper(value: Any) -> str:
    return _norm(value).upper()


def _to_iso(value: Any) -> str | None:
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    return None


def _day_start(value: date | datetime | None) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.replace(hour=0, minute=0, second=0, microsecond=0)
    return datetime(value.year, value.month, value.day)


def _day_end(value: date | datetime | None) -> datetime | None:
    start = _day_start(value)
    return start.replace(hour=23, minute=59, second=59, microsecond=999999) if start else None


def _safe_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except Exception:
        return None


def _safe_round(value: Any) -> float | None:
    parsed = _safe_float(value)
    return round(parsed, 2) if parsed is not None else None


def _empty_permit_qc_summary(*, assignment_required: bool) -> dict[str, Any]:
    return {
        "linked_count": 0,
        "approved_count": 0,
        "pending_count": 0,
        "failed_count": 0,
        "assignment_required": assignment_required,
        "station_count": 0,
        "required_station_count": 0,
        "approved_station_count": 0,
        "pending_station_count": 0,
        "rejected_station_count": 0,
        "required_approved_station_count": 0,
        "required_pending_station_count": 0,
        "required_rejected_station_count": 0,
    }


def _base_query(db: Session, user: User):
    query = (
        db.query(SiteLogActivityRow)
        .join(SiteLog, SiteLog.id == SiteLogActivityRow.site_log_id)
        .options(
            joinedload(SiteLogActivityRow.site_log).joinedload(SiteLog.organization),
            joinedload(SiteLogActivityRow.site_log).joinedload(SiteLog.organization_contract),
            selectinload(SiteLogActivityRow.pms_mapping).selectinload(SiteLogActivityPmsMapping.steps),
            selectinload(SiteLogActivityRow.pms_mapping).joinedload(SiteLogActivityPmsMapping.activity_catalog),
        )
        .filter(SiteLog.status_code.in_(["SUBMITTED", "VERIFIED", "CLOSED"]))
    )
    query = apply_scope_query_filters(query, db, user, project_column=SiteLog.project_code, discipline_column=SiteLog.discipline_code)
    query = apply_organization_query_filters(query, db, user, organization_column=SiteLog.organization_id)
    return query


def _activity_work_package(db: Session, row: SiteLogActivityRow) -> str | None:
    log = row.site_log
    project_code = _upper(getattr(log, "project_code", None))
    activity_code = _upper(row.activity_code)
    if not project_code or not activity_code:
        return None

    mapped_catalog = getattr(getattr(row, "pms_mapping", None), "activity_catalog", None)
    if mapped_catalog and _upper(getattr(mapped_catalog, "project_code", None)) == project_code:
        if _upper(getattr(mapped_catalog, "activity_code", None)) == activity_code:
            return _upper(getattr(mapped_catalog, "work_package", None)) or None

    found = (
        db.query(SiteLogActivityCatalog.work_package)
        .filter(
            SiteLogActivityCatalog.project_code == project_code,
            SiteLogActivityCatalog.activity_code == activity_code,
        )
        .first()
    )
    return _upper(found[0]) if found and _upper(found[0]) else None


def _activity_measurement_key(db: Session, row: SiteLogActivityRow) -> tuple[str, str | None]:
    work_package = _activity_work_package(db, row)
    activity_code = _upper(getattr(row, "activity_code", None))
    if work_package and activity_code:
        return f"WP:{_upper(work_package)}|ACT:{activity_code}", _upper(work_package)
    return f"ROW:{int(getattr(row, 'id', 0) or 0)}", _upper(work_package) or None


def _load_measurement_state(
    db: Session,
    row: SiteLogActivityRow,
    *,
    create: bool = False,
    user: User | None = None,
) -> ProjectControlActivityMeasurementState | None:
    log = row.site_log
    project_code = _upper(getattr(log, "project_code", None))
    discipline_code = _upper(getattr(log, "discipline_code", None))
    measurement_key, work_package = _activity_measurement_key(db, row)
    if not project_code or not discipline_code or not measurement_key:
        return None

    def find_state() -> ProjectControlActivityMeasurementState | None:
        return (
            db.query(ProjectControlActivityMeasurementState)
            .filter(
                ProjectControlActivityMeasurementState.project_code == project_code,
                ProjectControlActivityMeasurementState.discipline_code == discipline_code,
                ProjectControlActivityMeasurementState.measurement_key == measurement_key,
            )
            .first()
        )

    state = find_state()
    if state or not create:
        return state

    now = datetime.utcnow()
    state = ProjectControlActivityMeasurementState(
        project_code=project_code,
        discipline_code=discipline_code,
        measurement_key=measurement_key,
        work_package=work_package,
        activity_code=_upper(getattr(row, "activity_code", None)) or None,
        activity_title=getattr(row, "activity_title", None),
        supervisor_unit=getattr(row, "supervisor_unit", None) or getattr(row, "unit", None),
        qc_status=_upper(getattr(row, "qc_status", None)) or "PENDING",
        measurement_status=_upper(getattr(row, "measurement_status", None)) or "DRAFT",
        measurement_updated_by_user_id=getattr(user, "id", None) if user else None,
        created_at=now,
        updated_at=now,
    )
    db.add(state)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        state = find_state()
        if state:
            return state
        raise
    return state


def _legacy_measurement_status(rows: list[SiteLogActivityRow]) -> str:
    statuses = {_upper(getattr(row, "measurement_status", None)) or "DRAFT" for row in rows}
    if "VERIFIED" in statuses:
        return "VERIFIED"
    if "MEASURED" in statuses:
        return "MEASURED"
    return "DRAFT"


def _first_value(rows: list[SiteLogActivityRow], attr: str) -> Any:
    for row in rows:
        value = getattr(row, attr, None)
        if value is not None and _norm(value):
            return value
    return None


def _measurement_state_values(
    db: Session,
    rows: list[SiteLogActivityRow],
) -> dict[str, Any]:
    row = rows[0]
    state = _load_measurement_state(db, row)
    return {
        "state": state,
        "supervisor_unit": (
            getattr(state, "supervisor_unit", None)
            if state and getattr(state, "supervisor_unit", None)
            else _first_value(rows, "supervisor_unit") or getattr(row, "unit", None)
        ),
        "supervisor_approved_quantity": (
            getattr(state, "supervisor_approved_quantity", None)
            if state and getattr(state, "supervisor_approved_quantity", None) is not None
            else _first_value(rows, "supervisor_cumulative_quantity")
        ),
        "supervisor_today_quantity": (
            getattr(state, "supervisor_today_quantity", None)
            if state and getattr(state, "supervisor_today_quantity", None) is not None
            else _first_value(rows, "supervisor_today_quantity")
        ),
        "supervisor_cumulative_quantity": (
            getattr(state, "supervisor_cumulative_quantity", None)
            if state and getattr(state, "supervisor_cumulative_quantity", None) is not None
            else (
                getattr(state, "supervisor_approved_quantity", None)
                if state and getattr(state, "supervisor_approved_quantity", None) is not None
                else _first_value(rows, "supervisor_cumulative_quantity")
            )
        ),
        "verified_progress_pct": (
            getattr(state, "verified_progress_pct", None)
            if state and getattr(state, "verified_progress_pct", None) is not None
            else _first_value(rows, "verified_progress_pct")
        ),
        "supervisor_pms_step_code": (
            getattr(state, "supervisor_pms_step_code", None)
            if state and getattr(state, "supervisor_pms_step_code", None)
            else _first_value(rows, "supervisor_pms_step_code")
        ),
        "supervisor_pms_step_title": (
            getattr(state, "supervisor_pms_step_title", None)
            if state and getattr(state, "supervisor_pms_step_title", None)
            else _first_value(rows, "supervisor_pms_step_title")
        ),
        "supervisor_pms_step_weight_pct": (
            getattr(state, "supervisor_pms_step_weight_pct", None)
            if state and getattr(state, "supervisor_pms_step_weight_pct", None) is not None
            else _first_value(rows, "supervisor_pms_step_weight_pct")
        ),
        "qc_status": (
            _upper(getattr(state, "qc_status", None))
            if state and _upper(getattr(state, "qc_status", None))
            else _upper(_first_value(rows, "qc_status")) or "PENDING"
        ),
        "qc_note": getattr(state, "qc_note", None) if state else _first_value(rows, "qc_note"),
        "qc_at": getattr(state, "qc_at", None) if state else _first_value(rows, "qc_at"),
        "qc_by_user_id": getattr(state, "qc_by_user_id", None) if state else _first_value(rows, "qc_by_user_id"),
        "measurement_status": (
            _upper(getattr(state, "measurement_status", None))
            if state and _upper(getattr(state, "measurement_status", None))
            else _legacy_measurement_status(rows)
        ),
        "measurement_updated_at": (
            getattr(state, "measurement_updated_at", None)
            if state and getattr(state, "measurement_updated_at", None)
            else _first_value(rows, "measurement_updated_at")
        ),
        "measurement_updated_by_user_id": (
            getattr(state, "measurement_updated_by_user_id", None)
            if state and getattr(state, "measurement_updated_by_user_id", None)
            else _first_value(rows, "measurement_updated_by_user_id")
        ),
        "note": getattr(state, "note", None) if state else _first_value(rows, "note"),
    }


def _has_active_permit_qc_assignment(
    db: Session,
    *,
    project_code: str,
    discipline_code: str,
    work_package: str,
) -> bool:
    return (
        db.query(PermitQcTemplateAssignment.id)
        .join(PermitQcTemplate, PermitQcTemplate.id == PermitQcTemplateAssignment.template_id)
        .filter(
            PermitQcTemplateAssignment.is_active.is_(True),
            PermitQcTemplate.is_active.is_(True),
            PermitQcTemplateAssignment.project_code == project_code,
            PermitQcTemplateAssignment.discipline_code == discipline_code,
            PermitQcTemplateAssignment.work_package == work_package,
        )
        .first()
        is not None
    )


def _linked_permit_qc_rows(
    db: Session,
    *,
    project_code: str,
    discipline_code: str,
    work_package: str,
) -> list[PermitQcPermit]:
    return (
        db.query(PermitQcPermit)
        .options(selectinload(PermitQcPermit.stations))
        .filter(
            PermitQcPermit.project_code == project_code,
            PermitQcPermit.discipline_code == discipline_code,
            PermitQcPermit.work_package == work_package,
            ~PermitQcPermit.status_code.in_(IGNORED_PERMIT_QC_STATUSES),
        )
        .order_by(PermitQcPermit.created_at.desc(), PermitQcPermit.id.desc())
        .all()
    )


def _permit_station_statuses(permit: PermitQcPermit) -> list[str]:
    return [_upper(getattr(station, "status_code", None)) for station in list(permit.stations or [])]


def _permit_qc_stations(permit: PermitQcPermit) -> list[Any]:
    return sorted(
        list(permit.stations or []),
        key=lambda station: (int(getattr(station, "sort_order", 0) or 0), int(getattr(station, "id", 0) or 0)),
    )


def _serialize_permit_qc_station(station: Any) -> dict[str, Any]:
    return {
        "id": int(getattr(station, "id", 0) or 0),
        "station_key": getattr(station, "station_key", None),
        "station_label": getattr(station, "station_label", None),
        "status_code": _upper(getattr(station, "status_code", None)) or "PENDING",
        "is_required": bool(getattr(station, "is_required", False)),
        "sort_order": getattr(station, "sort_order", None),
        "reviewed_by_id": getattr(station, "reviewed_by_id", None),
        "reviewed_at": _to_iso(getattr(station, "reviewed_at", None)),
        "review_note": getattr(station, "review_note", None),
    }


def _permit_qc_station_counts(permits: list[PermitQcPermit]) -> dict[str, int]:
    stations = [station for permit in permits for station in _permit_qc_stations(permit)]
    required = [station for station in stations if bool(getattr(station, "is_required", False))]
    return {
        "station_count": len(stations),
        "required_station_count": len(required),
        "approved_station_count": sum(1 for station in stations if _upper(getattr(station, "status_code", None)) == "APPROVED"),
        "pending_station_count": sum(1 for station in stations if _upper(getattr(station, "status_code", None)) in {"", "PENDING"}),
        "rejected_station_count": sum(1 for station in stations if _upper(getattr(station, "status_code", None)) == "REJECTED"),
        "required_approved_station_count": sum(
            1
            for station in required
            if _upper(getattr(station, "status_code", None)) == "APPROVED"
        ),
        "required_pending_station_count": sum(
            1
            for station in required
            if _upper(getattr(station, "status_code", None)) in {"", "PENDING"}
        ),
        "required_rejected_station_count": sum(
            1
            for station in required
            if _upper(getattr(station, "status_code", None)) == "REJECTED"
        ),
    }


def _permit_qc_failed(permit: PermitQcPermit) -> bool:
    if _upper(permit.status_code) == "REJECTED":
        return True
    return any(status == "REJECTED" for status in _permit_station_statuses(permit))


def _permit_qc_passed(permit: PermitQcPermit) -> bool:
    if _upper(permit.status_code) != "APPROVED":
        return False
    required_stations = [station for station in list(permit.stations or []) if bool(station.is_required)]
    return all(_upper(getattr(station, "status_code", None)) == "APPROVED" for station in required_stations)


def _permit_qc_context(db: Session, row: SiteLogActivityRow) -> dict[str, Any]:
    log = row.site_log
    project_code = _upper(getattr(log, "project_code", None))
    discipline_code = _upper(getattr(log, "discipline_code", None))
    work_package = _activity_work_package(db, row)
    legacy_qc_status = _upper(row.qc_status) or "PENDING"
    if not project_code or not discipline_code or not work_package:
        return {
            "work_package": work_package,
            "qc_source": "MANUAL",
            "effective_qc_status": legacy_qc_status,
            "assignment_required": False,
            "linked_count": 0,
            "permit_qc_summary": _empty_permit_qc_summary(assignment_required=False),
            "permit_qc_links": [],
        }

    assignment_required = _has_active_permit_qc_assignment(
        db,
        project_code=project_code,
        discipline_code=discipline_code,
        work_package=work_package,
    )
    permits = _linked_permit_qc_rows(
        db,
        project_code=project_code,
        discipline_code=discipline_code,
        work_package=work_package,
    )
    linked_count = len(permits)
    if not assignment_required and linked_count == 0:
        return {
            "work_package": work_package,
            "qc_source": "MANUAL",
            "effective_qc_status": legacy_qc_status,
            "assignment_required": False,
            "linked_count": 0,
            "permit_qc_summary": _empty_permit_qc_summary(assignment_required=False),
            "permit_qc_links": [],
        }

    failed_count = sum(1 for permit in permits if _permit_qc_failed(permit))
    approved_count = sum(1 for permit in permits if not _permit_qc_failed(permit) and _permit_qc_passed(permit))
    pending_count = linked_count - failed_count - approved_count
    station_counts = _permit_qc_station_counts(permits)
    if failed_count:
        effective_status = "FAILED"
    elif linked_count > 0 and approved_count == linked_count:
        effective_status = "PASSED"
    else:
        effective_status = "PENDING"

    return {
        "work_package": work_package,
        "qc_source": "PERMIT_QC",
        "effective_qc_status": effective_status,
        "assignment_required": assignment_required,
        "linked_count": linked_count,
        "permit_qc_summary": {
            "linked_count": linked_count,
            "approved_count": approved_count,
            "pending_count": pending_count,
            "failed_count": failed_count,
            "assignment_required": assignment_required,
            **station_counts,
        },
        "permit_qc_links": [
            {
                "id": int(permit.id or 0),
                "permit_no": permit.permit_no,
                "status_code": permit.status_code,
                "work_package": permit.work_package,
                "stations": [_serialize_permit_qc_station(station) for station in _permit_qc_stations(permit)],
            }
            for permit in permits
        ],
    }


def _serialize_activity_qc_feedback(row: ProjectControlActivityQcFeedback) -> dict[str, Any]:
    station = getattr(row, "station", None)
    permit = getattr(row, "permit", None)
    return {
        "id": int(row.id or 0),
        "activity_row_id": int(row.activity_row_id or 0),
        "permit_id": int(row.permit_id or 0),
        "permit_no": getattr(permit, "permit_no", None),
        "permit_station_id": int(row.permit_station_id or 0),
        "station_id": int(row.permit_station_id or 0),
        "station_key": getattr(station, "station_key", None),
        "station_label": getattr(station, "station_label", None),
        "station_status_code": _upper(getattr(station, "status_code", None)) or "PENDING",
        "project_code": row.project_code,
        "discipline_code": row.discipline_code,
        "work_package": row.work_package,
        "activity_code": row.activity_code,
        "activity_title": row.activity_title,
        "status_code": _upper(row.status_code),
        "note": row.note,
        "created_by_id": row.created_by_id,
        "updated_by_id": row.updated_by_id,
        "created_at": _to_iso(row.created_at),
        "updated_at": _to_iso(row.updated_at),
    }


def _activity_qc_feedback_for_row(db: Session, row: SiteLogActivityRow) -> list[dict[str, Any]]:
    rows = (
        db.query(ProjectControlActivityQcFeedback)
        .options(
            joinedload(ProjectControlActivityQcFeedback.permit),
            joinedload(ProjectControlActivityQcFeedback.station),
        )
        .filter(ProjectControlActivityQcFeedback.activity_row_id == int(row.id))
        .order_by(ProjectControlActivityQcFeedback.updated_at.desc(), ProjectControlActivityQcFeedback.id.desc())
        .all()
    )
    return [_serialize_activity_qc_feedback(item) for item in rows]


def _load_linked_permit_station_for_row(
    db: Session,
    row: SiteLogActivityRow,
    permit_station_id: int,
) -> PermitQcPermitStation:
    station = (
        db.query(PermitQcPermitStation)
        .options(joinedload(PermitQcPermitStation.permit))
        .filter(PermitQcPermitStation.id == int(permit_station_id))
        .first()
    )
    if not station or not getattr(station, "permit", None):
        raise HTTPException(status_code=404, detail="Permit/QC station not found.")

    permit = station.permit
    if _upper(getattr(permit, "status_code", None)) in IGNORED_PERMIT_QC_STATUSES:
        raise HTTPException(status_code=400, detail="Draft or cancelled Permit/QC stations cannot receive activity feedback.")

    log = row.site_log
    project_code = _upper(getattr(log, "project_code", None))
    discipline_code = _upper(getattr(log, "discipline_code", None))
    work_package = _activity_work_package(db, row)
    if (
        _upper(getattr(permit, "project_code", None)) != project_code
        or _upper(getattr(permit, "discipline_code", None)) != discipline_code
        or _upper(getattr(permit, "work_package", None)) != _upper(work_package)
    ):
        raise HTTPException(status_code=400, detail="Permit/QC station is not linked to this activity package.")
    return station


def _package_activity_rows_for_feedback(
    db: Session,
    user: User,
    row: SiteLogActivityRow,
    *,
    work_package: str,
) -> list[SiteLogActivityRow]:
    log = row.site_log
    project_code = _upper(getattr(log, "project_code", None))
    discipline_code = _upper(getattr(log, "discipline_code", None))
    if not project_code or not discipline_code or not work_package:
        return []
    candidates = (
        _base_query(db, user)
        .filter(
            SiteLog.project_code == project_code,
            SiteLog.discipline_code == discipline_code,
        )
        .order_by(SiteLog.log_date.asc(), SiteLog.id.asc(), SiteLogActivityRow.sort_order.asc(), SiteLogActivityRow.id.asc())
        .all()
    )
    target_package = _upper(work_package)
    return [candidate for candidate in candidates if _upper(_activity_work_package(db, candidate)) == target_package]


def _activity_qc_feedback_summary(
    db: Session,
    user: User,
    row: SiteLogActivityRow,
    station: PermitQcPermitStation,
    *,
    work_package: str,
) -> dict[str, Any]:
    package_rows = _package_activity_rows_for_feedback(db, user, row, work_package=work_package)
    row_ids = [int(item.id) for item in package_rows if item.id]
    feedback_rows = []
    if row_ids:
        feedback_rows = (
            db.query(ProjectControlActivityQcFeedback)
            .filter(
                ProjectControlActivityQcFeedback.permit_station_id == int(station.id),
                ProjectControlActivityQcFeedback.activity_row_id.in_(row_ids),
            )
            .all()
        )
    status_by_row = {int(item.activity_row_id): _upper(item.status_code) for item in feedback_rows}
    approved_count = sum(1 for status in status_by_row.values() if status == "APPROVED")
    returned_count = sum(1 for status in status_by_row.values() if status == "RETURNED")
    rejected_count = sum(1 for status in status_by_row.values() if status == "REJECTED")
    total = len(row_ids)
    pending_count = max(0, total - approved_count - returned_count - rejected_count)
    return {
        "permit_id": int(getattr(station, "permit_id", 0) or 0),
        "permit_station_id": int(getattr(station, "id", 0) or 0),
        "station_key": getattr(station, "station_key", None),
        "station_label": getattr(station, "station_label", None),
        "station_status_code": _upper(getattr(station, "status_code", None)) or "PENDING",
        "work_package": _upper(work_package),
        "total_activities": total,
        "approved_count": approved_count,
        "returned_count": returned_count,
        "rejected_count": rejected_count,
        "pending_count": pending_count,
        "complete": bool(total > 0 and approved_count == total),
    }


def _activity_group_rows_for_row(db: Session, user: User, row: SiteLogActivityRow) -> list[SiteLogActivityRow]:
    measurement_key, work_package = _activity_measurement_key(db, row)
    if measurement_key.startswith("ROW:"):
        return [row]
    log = row.site_log
    project_code = _upper(getattr(log, "project_code", None))
    discipline_code = _upper(getattr(log, "discipline_code", None))
    activity_code = _upper(getattr(row, "activity_code", None))
    if not project_code or not discipline_code or not activity_code or not work_package:
        return [row]
    candidates = (
        _base_query(db, user)
        .filter(
            SiteLog.project_code == project_code,
            SiteLog.discipline_code == discipline_code,
            SiteLogActivityRow.activity_code == activity_code,
        )
        .order_by(SiteLog.log_date.desc(), SiteLog.id.desc(), SiteLogActivityRow.sort_order.asc(), SiteLogActivityRow.id.asc())
        .all()
    )
    return [
        candidate
        for candidate in candidates
        if _activity_measurement_key(db, candidate)[0] == measurement_key
    ] or [row]


def _apply_filters(query, filters: dict[str, Any]):
    project_code = _upper(filters.get("project_code"))
    discipline_code = _upper(filters.get("discipline_code"))
    activity_code = _upper(filters.get("activity_code"))
    pms_template_code = _upper(filters.get("pms_template_code"))
    qc_status = _upper(filters.get("qc_status"))
    measurement_status = _upper(filters.get("measurement_status"))
    organization_id = filters.get("organization_id")
    organization_contract_id = filters.get("organization_contract_id") or filters.get("contract_id")
    date_from = filters.get("date_from") or filters.get("log_date_from")
    date_to = filters.get("date_to") or filters.get("log_date_to")
    search = _norm(filters.get("search"))

    if project_code:
        query = query.filter(SiteLog.project_code == project_code)
    if discipline_code:
        query = query.filter(SiteLog.discipline_code == discipline_code)
    if activity_code:
        query = query.filter(SiteLogActivityRow.activity_code == activity_code)
    if pms_template_code:
        query = query.filter(SiteLogActivityRow.pms_template_code == pms_template_code)
    if qc_status:
        if qc_status not in QC_STATUSES:
            raise HTTPException(status_code=400, detail=f"Invalid qc_status: {qc_status}")
        query = query.filter(SiteLogActivityRow.qc_status == qc_status)
    if measurement_status:
        if measurement_status not in MEASUREMENT_STATUSES:
            raise HTTPException(status_code=400, detail=f"Invalid measurement_status: {measurement_status}")
        query = query.filter(SiteLogActivityRow.measurement_status == measurement_status)
    if organization_id:
        query = query.filter(SiteLog.organization_id == int(organization_id))
    if organization_contract_id:
        query = query.filter(SiteLog.organization_contract_id == int(organization_contract_id))
    if date_from:
        query = query.filter(SiteLog.log_date >= _day_start(date_from))
    if date_to:
        query = query.filter(SiteLog.log_date <= _day_end(date_to))
    if search:
        pattern = f"%{search}%"
        query = query.filter(
            or_(
                SiteLog.log_no.ilike(pattern),
                SiteLog.project_code.ilike(pattern),
                SiteLog.discipline_code.ilike(pattern),
                SiteLog.contract_number.ilike(pattern),
                SiteLog.contract_subject.ilike(pattern),
                SiteLogActivityRow.activity_code.ilike(pattern),
                SiteLogActivityRow.activity_title.ilike(pattern),
                SiteLogActivityRow.location.ilike(pattern),
                SiteLogActivityRow.unit.ilike(pattern),
                SiteLogActivityRow.supervisor_unit.ilike(pattern),
                SiteLogActivityRow.pms_template_code.ilike(pattern),
                SiteLogActivityRow.pms_step_title.ilike(pattern),
                SiteLogActivityRow.qc_status.ilike(pattern),
                SiteLogActivityRow.measurement_status.ilike(pattern),
            )
        )
    return query


def _pms_steps(row: SiteLogActivityRow) -> list[dict[str, Any]]:
    mapping = row.pms_mapping
    steps = list(getattr(mapping, "steps", []) or [])
    if not steps and row.pms_step_code:
        return [
            {
                "step_code": row.pms_step_code,
                "step_title": row.pms_step_title,
                "step_weight_pct": _safe_round(row.pms_step_weight_pct),
                "is_current_step": True,
                "sort_order": 0,
            }
        ]
    out: list[dict[str, Any]] = []
    current = _upper(row.pms_step_code)
    for step in sorted(steps, key=lambda item: (int(getattr(item, "sort_order", 0) or 0), int(getattr(item, "id", 0) or 0))):
        step_code = _upper(getattr(step, "step_code", None))
        out.append(
            {
                "step_code": step_code,
                "step_title": getattr(step, "step_title", None),
                "step_weight_pct": _safe_round(getattr(step, "weight_pct", None)),
                "is_current_step": bool(current and step_code == current),
                "sort_order": getattr(step, "sort_order", None),
            }
        )
    return out


def _pms_step_by_code(row: SiteLogActivityRow, step_code: str) -> dict[str, Any] | None:
    target = _upper(step_code)
    if not target:
        return None
    for step in _pms_steps(row):
        if _upper(step.get("step_code")) == target:
            return step
    return None


def serialize_activity_measurement(db: Session, row: SiteLogActivityRow) -> dict[str, Any]:
    log = row.site_log
    organization = getattr(log, "organization", None)
    contract = getattr(log, "organization_contract", None)
    state_values = _measurement_state_values(db, [row])
    qc_status = _upper(state_values.get("qc_status")) or "PENDING"
    qc_context = _permit_qc_context(db, row)
    if qc_context.get("qc_source") == "MANUAL":
        qc_context["effective_qc_status"] = qc_status
    measurement_status = _upper(state_values.get("measurement_status")) or "DRAFT"
    return {
        "row_id": row.id,
        "log_id": log.id if log else row.site_log_id,
        "log_no": getattr(log, "log_no", None),
        "log_date": _to_iso(getattr(log, "log_date", None)),
        "status_code": getattr(log, "status_code", None),
        "project_code": getattr(log, "project_code", None),
        "discipline_code": getattr(log, "discipline_code", None),
        "organization_id": getattr(log, "organization_id", None),
        "organization_name": getattr(organization, "name", None),
        "organization_contract_id": getattr(log, "organization_contract_id", None),
        "contract_number": getattr(log, "contract_number", None) or getattr(contract, "contract_number", None),
        "contract_subject": getattr(log, "contract_subject", None) or getattr(contract, "subject", None),
        "activity_code": row.activity_code,
        "activity_title": row.activity_title,
        "location": row.location,
        "contractor_unit": row.unit,
        "contractor_today_quantity": _safe_round(row.today_quantity),
        "contractor_cumulative_quantity": _safe_round(row.cumulative_quantity),
        "supervisor_unit": state_values.get("supervisor_unit") or row.unit,
        "supervisor_today_quantity": _safe_round(state_values.get("supervisor_today_quantity")),
        "supervisor_cumulative_quantity": _safe_round(state_values.get("supervisor_cumulative_quantity")),
        "supervisor_approved_quantity": _safe_round(state_values.get("supervisor_approved_quantity")),
        "claimed_progress_pct": _safe_round(row.claimed_progress_pct),
        "verified_progress_pct": _safe_round(state_values.get("verified_progress_pct")),
        "pms_template_code": row.pms_template_code,
        "pms_template_title": row.pms_template_title,
        "pms_template_version": row.pms_template_version,
        "pms_step_code": row.pms_step_code,
        "pms_step_title": row.pms_step_title,
        "pms_step_weight_pct": _safe_round(row.pms_step_weight_pct),
        "supervisor_pms_step_code": state_values.get("supervisor_pms_step_code"),
        "supervisor_pms_step_title": state_values.get("supervisor_pms_step_title"),
        "supervisor_pms_step_weight_pct": _safe_round(state_values.get("supervisor_pms_step_weight_pct")),
        "pms_steps": _pms_steps(row),
        "qc_status": qc_status,
        "qc_source": qc_context["qc_source"],
        "effective_qc_status": qc_context["effective_qc_status"],
        "work_package": qc_context["work_package"],
        "assignment_required": qc_context["assignment_required"],
        "linked_count": qc_context["linked_count"],
        "permit_qc_summary": qc_context["permit_qc_summary"],
        "permit_qc_links": qc_context["permit_qc_links"],
        "activity_qc_feedback": _activity_qc_feedback_for_row(db, row),
        "qc_at": _to_iso(state_values.get("qc_at")),
        "qc_by_user_id": state_values.get("qc_by_user_id"),
        "qc_note": state_values.get("qc_note"),
        "measurement_status": measurement_status,
        "measurement_updated_at": _to_iso(state_values.get("measurement_updated_at")),
        "measurement_updated_by_user_id": state_values.get("measurement_updated_by_user_id"),
        "activity_status": row.activity_status,
        "stop_reason": row.stop_reason,
        "note": state_values.get("note"),
        "sort_order": row.sort_order,
    }


def _activity_qc_feedback_for_rows(db: Session, rows: list[SiteLogActivityRow]) -> list[dict[str, Any]]:
    row_ids = [int(row.id) for row in rows if row.id]
    if not row_ids:
        return []
    feedback_rows = (
        db.query(ProjectControlActivityQcFeedback)
        .options(
            joinedload(ProjectControlActivityQcFeedback.permit),
            joinedload(ProjectControlActivityQcFeedback.station),
        )
        .filter(ProjectControlActivityQcFeedback.activity_row_id.in_(row_ids))
        .order_by(ProjectControlActivityQcFeedback.updated_at.desc(), ProjectControlActivityQcFeedback.id.desc())
        .all()
    )
    return [_serialize_activity_qc_feedback(item) for item in feedback_rows]


def _source_report_summary(row: SiteLogActivityRow) -> dict[str, Any]:
    log = row.site_log
    return {
        "row_id": int(row.id or 0),
        "log_id": int(getattr(log, "id", 0) or 0),
        "log_no": getattr(log, "log_no", None),
        "log_date": _to_iso(getattr(log, "log_date", None)),
        "status_code": getattr(log, "status_code", None),
        "contractor_today_quantity": _safe_round(row.today_quantity),
        "contractor_cumulative_quantity": _safe_round(row.cumulative_quantity),
        "activity_code": row.activity_code,
        "activity_title": row.activity_title,
        "location": row.location,
        "unit": row.unit,
    }


def serialize_activity_measurement_group(db: Session, rows: list[SiteLogActivityRow]) -> dict[str, Any]:
    ordered = sorted(
        rows,
        key=lambda item: (
            getattr(getattr(item, "site_log", None), "log_date", None) or datetime.min,
            int(getattr(getattr(item, "site_log", None), "id", 0) or 0),
            int(getattr(item, "sort_order", 0) or 0),
            int(getattr(item, "id", 0) or 0),
        ),
        reverse=True,
    )
    latest = ordered[0]
    anchor = min(ordered, key=lambda item: int(getattr(item, "id", 0) or 0))
    state_values = _measurement_state_values(db, ordered)
    payload = serialize_activity_measurement(db, latest)
    measurement_key, work_package = _activity_measurement_key(db, latest)
    qc_status = _upper(state_values.get("qc_status")) or "PENDING"
    qc_context = _permit_qc_context(db, latest)
    if qc_context.get("qc_source") == "MANUAL":
        qc_context["effective_qc_status"] = qc_status
    payload.update(
        {
            "row_id": int(anchor.id or 0),
            "measurement_key": measurement_key,
            "is_grouped": len(ordered) > 1 or not measurement_key.startswith("ROW:"),
            "source_row_count": len(ordered),
            "source_log_count": len({int(getattr(row.site_log, "id", 0) or 0) for row in ordered}),
            "source_reports": [_source_report_summary(row) for row in ordered],
            "log_no": (
                getattr(latest.site_log, "log_no", None)
                if len(ordered) == 1
                else f"{getattr(latest.site_log, 'log_no', '-') } (+{len(ordered) - 1})"
            ),
            "log_id": getattr(latest.site_log, "id", None),
            "log_date": _to_iso(getattr(latest.site_log, "log_date", None)),
            "work_package": work_package,
            "contractor_today_quantity": _safe_round(latest.today_quantity),
            "contractor_cumulative_quantity": _safe_round(latest.cumulative_quantity),
            "supervisor_unit": state_values.get("supervisor_unit") or latest.unit,
            "supervisor_today_quantity": _safe_round(state_values.get("supervisor_today_quantity")),
            "supervisor_cumulative_quantity": _safe_round(state_values.get("supervisor_cumulative_quantity")),
            "supervisor_approved_quantity": _safe_round(state_values.get("supervisor_approved_quantity")),
            "verified_progress_pct": _safe_round(state_values.get("verified_progress_pct")),
            "supervisor_pms_step_code": state_values.get("supervisor_pms_step_code"),
            "supervisor_pms_step_title": state_values.get("supervisor_pms_step_title"),
            "supervisor_pms_step_weight_pct": _safe_round(state_values.get("supervisor_pms_step_weight_pct")),
            "qc_status": qc_status,
            "qc_source": qc_context["qc_source"],
            "effective_qc_status": qc_context["effective_qc_status"],
            "assignment_required": qc_context["assignment_required"],
            "linked_count": qc_context["linked_count"],
            "permit_qc_summary": qc_context["permit_qc_summary"],
            "permit_qc_links": qc_context["permit_qc_links"],
            "activity_qc_feedback": _activity_qc_feedback_for_rows(db, ordered),
            "qc_at": _to_iso(state_values.get("qc_at")),
            "qc_by_user_id": state_values.get("qc_by_user_id"),
            "qc_note": state_values.get("qc_note"),
            "measurement_status": _upper(state_values.get("measurement_status")) or "DRAFT",
            "measurement_updated_at": _to_iso(state_values.get("measurement_updated_at")),
            "measurement_updated_by_user_id": state_values.get("measurement_updated_by_user_id"),
            "note": state_values.get("note"),
        }
    )
    return payload


def _summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    by_qc: dict[str, int] = {}
    by_measurement: dict[str, int] = {}
    claimed_values: list[float] = []
    verified_values: list[float] = []
    for row in rows:
        qc = _upper(row.get("effective_qc_status")) or _upper(row.get("qc_status")) or "PENDING"
        measurement = _upper(row.get("measurement_status")) or "DRAFT"
        by_qc[qc] = by_qc.get(qc, 0) + 1
        by_measurement[measurement] = by_measurement.get(measurement, 0) + 1
        if row.get("claimed_progress_pct") is not None:
            claimed_values.append(float(row["claimed_progress_pct"]))
        if row.get("verified_progress_pct") is not None:
            verified_values.append(float(row["verified_progress_pct"]))
    claimed_avg = round(sum(claimed_values) / len(claimed_values), 2) if claimed_values else None
    verified_avg = round(sum(verified_values) / len(verified_values), 2) if verified_values else None
    return {
        "total": len(rows),
        "by_qc_status": by_qc,
        "by_measurement_status": by_measurement,
        "draft": by_measurement.get("DRAFT", 0),
        "measured": by_measurement.get("MEASURED", 0),
        "verified": by_measurement.get("VERIFIED", 0),
        "qc_pending": by_qc.get("PENDING", 0),
        "qc_passed": by_qc.get("PASSED", 0),
        "qc_failed": by_qc.get("FAILED", 0),
        "contractor_today_quantity": round(sum(float(row.get("contractor_today_quantity") or 0) for row in rows), 2),
        "supervisor_today_quantity": round(sum(float(row.get("supervisor_today_quantity") or 0) for row in rows), 2),
        "supervisor_approved_quantity": round(
            sum(float(row.get("supervisor_approved_quantity") or 0) for row in rows),
            2,
        ),
        "claimed_avg_progress_pct": claimed_avg,
        "verified_avg_progress_pct": verified_avg,
        "progress_delta_pct": (
            round((verified_avg or 0.0) - (claimed_avg or 0.0), 2)
            if claimed_avg is not None or verified_avg is not None
            else None
        ),
    }


def list_activity_measurements(
    db: Session,
    user: User,
    *,
    filters: dict[str, Any] | None = None,
    page: int = 1,
    page_size: int = 50,
    include_all_rows: bool = False,
) -> dict[str, Any]:
    query_filters = dict(filters or {})
    post_qc_status = _upper(query_filters.pop("qc_status", None))
    post_measurement_status = _upper(query_filters.pop("measurement_status", None))
    query = _apply_filters(_base_query(db, user), query_filters)
    source_rows = query.order_by(
        SiteLog.log_date.desc(),
        SiteLog.id.desc(),
        SiteLogActivityRow.sort_order.asc(),
        SiteLogActivityRow.id.asc(),
    ).all()
    grouped_rows: dict[str, list[SiteLogActivityRow]] = {}
    for row in source_rows:
        group_key, _work_package = _activity_measurement_key(db, row)
        grouped_rows.setdefault(group_key, []).append(row)
    rows = [serialize_activity_measurement_group(db, group) for group in grouped_rows.values()]
    if post_qc_status:
        if post_qc_status not in QC_STATUSES:
            raise HTTPException(status_code=400, detail=f"Invalid qc_status: {post_qc_status}")
        rows = [
            row
            for row in rows
            if (_upper(row.get("effective_qc_status")) or _upper(row.get("qc_status")) or "PENDING") == post_qc_status
        ]
    if post_measurement_status:
        if post_measurement_status not in MEASUREMENT_STATUSES:
            raise HTTPException(status_code=400, detail=f"Invalid measurement_status: {post_measurement_status}")
        rows = [row for row in rows if (_upper(row.get("measurement_status")) or "DRAFT") == post_measurement_status]
    safe_page = max(1, int(page or 1))
    safe_page_size = max(1, min(5000, int(page_size or 50)))
    total = len(rows)
    pages = max(1, (total + safe_page_size - 1) // safe_page_size)
    if include_all_rows:
        page_rows = rows
    else:
        offset = (safe_page - 1) * safe_page_size
        page_rows = rows[offset : offset + safe_page_size]
    return {
        "ok": True,
        "summary": _summary(rows),
        "columns": [{"key": key, "label": label} for key, label in WIDE_COLUMNS],
        "data": page_rows,
        "pagination": {
            "page": safe_page,
            "page_size": safe_page_size,
            "total": total,
            "pages": pages,
            "has_prev": safe_page > 1,
            "has_next": safe_page < pages,
        },
    }


def load_activity_row_for_update(db: Session, user: User, row_id: int) -> SiteLogActivityRow:
    row = (
        _base_query(db, user)
        .filter(SiteLogActivityRow.id == int(row_id))
        .first()
    )
    if not row:
        raise HTTPException(status_code=404, detail="Activity measurement row not found")
    return row


def update_measurement(db: Session, row_id: int, payload: dict[str, Any], user: User) -> dict[str, Any]:
    row = load_activity_row_for_update(db, user, row_id)
    state = _load_measurement_state(db, row, create=True, user=user)
    if state is None:
        raise HTTPException(status_code=400, detail="Activity measurement state cannot be resolved.")
    if _upper(state.measurement_status) == "VERIFIED":
        raise HTTPException(status_code=409, detail="Verified measurement rows cannot be edited.")

    now = datetime.utcnow()
    qc_fields = {"qc_status", "qc_note"}
    if qc_fields.intersection(payload):
        qc_context = _permit_qc_context(db, row)
        if qc_context.get("qc_source") == "PERMIT_QC":
            raise HTTPException(status_code=400, detail="QC is controlled by linked Permit/QC.")

    value_fields = (
        "supervisor_today_quantity",
        "supervisor_cumulative_quantity",
        "supervisor_approved_quantity",
        "supervisor_unit",
        "supervisor_pms_step_code",
        "verified_progress_pct",
        "note",
    )
    touched_value = False
    for field in value_fields:
        if field in payload:
            value = payload.get(field)
            if field in {
                "supervisor_today_quantity",
                "supervisor_cumulative_quantity",
                "supervisor_approved_quantity",
                "verified_progress_pct",
            }:
                value = _safe_float(value)
            if field == "supervisor_unit":
                value = _norm(value) or None
            if field == "note":
                value = _norm(value) or None
            if field == "supervisor_pms_step_code":
                step_code = _upper(value)
                if not step_code:
                    state.supervisor_pms_step_code = None
                    state.supervisor_pms_step_title = None
                    state.supervisor_pms_step_weight_pct = None
                    touched_value = True
                    continue
                step = _pms_step_by_code(row, step_code)
                if not step:
                    raise HTTPException(status_code=400, detail=f"Invalid supervisor_pms_step_code: {step_code}")
                state.supervisor_pms_step_code = step_code
                state.supervisor_pms_step_title = step.get("step_title")
                state.supervisor_pms_step_weight_pct = _safe_float(step.get("step_weight_pct"))
                touched_value = True
                continue
            target_field = "supervisor_approved_quantity" if field == "supervisor_approved_quantity" else field
            setattr(state, target_field, value)
            touched_value = True
    for field in qc_fields:
        if field in payload:
            value = payload.get(field)
            if field == "qc_status":
                value = _upper(value) or "PENDING"
                if value not in QC_STATUSES:
                    raise HTTPException(status_code=400, detail=f"Invalid qc_status: {value}")
                state.qc_status = value
                state.qc_at = now
                state.qc_by_user_id = getattr(user, "id", None)
            if field == "qc_note":
                state.qc_note = _norm(value) or None
    if touched_value and _upper(state.measurement_status) == "DRAFT":
        state.measurement_status = "MEASURED"
    state.work_package = _activity_measurement_key(db, row)[1]
    state.activity_code = _upper(getattr(row, "activity_code", None)) or None
    state.activity_title = getattr(row, "activity_title", None)
    state.measurement_updated_at = now
    state.measurement_updated_by_user_id = getattr(user, "id", None)
    state.updated_at = now
    db.commit()
    group_rows = _activity_group_rows_for_row(db, user, row)
    return serialize_activity_measurement_group(db, group_rows)


def update_activity_qc_feedback(db: Session, row_id: int, payload: dict[str, Any], user: User) -> dict[str, Any]:
    row = load_activity_row_for_update(db, user, row_id)
    state_values = _measurement_state_values(db, [row])
    if _upper(state_values.get("measurement_status")) == "VERIFIED":
        raise HTTPException(status_code=409, detail="Verified measurement rows cannot receive QC feedback.")

    station_id = int(payload.get("permit_station_id") or 0)
    if station_id <= 0:
        raise HTTPException(status_code=400, detail="permit_station_id is required.")
    status_code = _upper(payload.get("status_code"))
    if status_code not in ACTIVITY_QC_FEEDBACK_STATUSES:
        raise HTTPException(status_code=400, detail=f"Invalid activity QC feedback status: {status_code}")

    station = _load_linked_permit_station_for_row(db, row, station_id)
    permit = station.permit
    log = row.site_log
    work_package = _upper(_activity_work_package(db, row))
    if not work_package:
        raise HTTPException(status_code=400, detail="Activity row is not linked to a work package.")

    now = datetime.utcnow()
    note = _norm(payload.get("note")) or None
    group_rows = _activity_group_rows_for_row(db, user, row)
    existing_feedback = (
        db.query(ProjectControlActivityQcFeedback)
        .filter(
            ProjectControlActivityQcFeedback.activity_row_id == int(row.id),
            ProjectControlActivityQcFeedback.permit_station_id == int(station.id),
        )
        .first()
    )
    previous_status = _upper(getattr(existing_feedback, "status_code", None)) or None
    for target_row in group_rows:
        target_log = target_row.site_log
        feedback = (
            db.query(ProjectControlActivityQcFeedback)
            .filter(
                ProjectControlActivityQcFeedback.activity_row_id == int(target_row.id),
                ProjectControlActivityQcFeedback.permit_station_id == int(station.id),
            )
            .first()
        )
        if feedback is None:
            feedback = ProjectControlActivityQcFeedback(
                activity_row_id=int(target_row.id),
                permit_id=int(permit.id),
                permit_station_id=int(station.id),
                project_code=_upper(getattr(target_log, "project_code", None)),
                discipline_code=_upper(getattr(target_log, "discipline_code", None)),
                work_package=work_package,
                activity_code=_upper(getattr(target_row, "activity_code", None)) or None,
                activity_title=getattr(target_row, "activity_title", None),
                status_code=status_code,
                note=note,
                created_by_id=getattr(user, "id", None),
                updated_by_id=getattr(user, "id", None),
                created_at=now,
                updated_at=now,
            )
            db.add(feedback)
        else:
            feedback.permit_id = int(permit.id)
            feedback.project_code = _upper(getattr(target_log, "project_code", None))
            feedback.discipline_code = _upper(getattr(target_log, "discipline_code", None))
            feedback.work_package = work_package
            feedback.activity_code = _upper(getattr(target_row, "activity_code", None)) or None
            feedback.activity_title = getattr(target_row, "activity_title", None)
            feedback.status_code = status_code
            feedback.note = note
            feedback.updated_by_id = getattr(user, "id", None)
            feedback.updated_at = now

    db.flush()
    summary = _activity_qc_feedback_summary(db, user, row, station, work_package=work_package)
    event_type = f"MEASUREMENT_ACTIVITY_QC_{status_code}"
    event_payload = {
        "source": "PROJECT_CONTROL_MEASUREMENT",
        "activity_row_id": int(row.id),
        "activity_row_ids": [int(item.id) for item in group_rows],
        "source_row_count": len(group_rows),
        "site_log_id": int(getattr(log, "id", 0) or 0),
        "log_no": getattr(log, "log_no", None),
        "activity_code": getattr(row, "activity_code", None),
        "activity_title": getattr(row, "activity_title", None),
        "work_package": work_package,
        "feedback_status": status_code,
        "station_summary": summary,
        "report_only": True,
    }

    from app.services.permit_qc.permit_workflow_service import record_event

    record_event(
        db,
        permit_id=int(permit.id),
        station_id=int(station.id),
        event_type=event_type,
        created_by_id=getattr(user, "id", None),
        from_status_code=previous_status,
        to_status_code=status_code,
        note=note,
        payload=event_payload,
    )
    if status_code == "APPROVED" and summary.get("complete"):
        record_event(
            db,
            permit_id=int(permit.id),
            station_id=int(station.id),
            event_type="MEASUREMENT_ACTIVITY_QC_COMPLETE",
            created_by_id=getattr(user, "id", None),
            note="All currently visible package activities are approved from measurement feedback.",
            payload={**event_payload, "completion": True},
        )

    db.commit()
    result = serialize_activity_measurement_group(db, _activity_group_rows_for_row(db, user, row))
    result["activity_qc_feedback_summary"] = summary
    result["message"] = (
        "Package activity feedback is complete for this Permit/QC station."
        if summary.get("complete")
        else "Activity QC feedback recorded."
    )
    return result


def transition_measurement(db: Session, row_id: int, target: str, user: User) -> dict[str, Any]:
    row = load_activity_row_for_update(db, user, row_id)
    state = _load_measurement_state(db, row, create=True, user=user)
    if state is None:
        raise HTTPException(status_code=400, detail="Activity measurement state cannot be resolved.")
    target_status = _upper(target)
    if target_status != "VERIFIED":
        raise HTTPException(status_code=400, detail="Only VERIFIED transition is supported.")
    qc_context = _permit_qc_context(db, row)
    if qc_context.get("qc_source") == "MANUAL":
        qc_context["effective_qc_status"] = _upper(state.qc_status) or "PENDING"
    if _upper(qc_context.get("effective_qc_status")) != "PASSED":
        raise HTTPException(status_code=400, detail="QC must be PASSED before verification.")
    if state.verified_progress_pct is None and state.supervisor_approved_quantity is None:
        raise HTTPException(
            status_code=400,
            detail="supervisor_approved_quantity or verified_progress_pct is required before verification.",
        )
    now = datetime.utcnow()
    state.measurement_status = "VERIFIED"
    state.measurement_updated_at = now
    state.measurement_updated_by_user_id = getattr(user, "id", None)
    state.updated_at = now
    db.commit()
    group_rows = _activity_group_rows_for_row(db, user, row)
    return serialize_activity_measurement_group(db, group_rows)


def get_source_report(db: Session, user: User, row_id: int) -> dict[str, Any]:
    row = load_activity_row_for_update(db, user, row_id)
    group_rows = _activity_group_rows_for_row(db, user, row)
    payload_row = serialize_activity_measurement_group(db, group_rows)
    latest = group_rows[0]
    log = latest.site_log
    source_logs = [
        {
            "id": item.site_log.id,
            "log_no": item.site_log.log_no,
            "log_type": item.site_log.log_type,
            "status_code": item.site_log.status_code,
            "project_code": item.site_log.project_code,
            "discipline_code": item.site_log.discipline_code,
            "organization_id": item.site_log.organization_id,
            "organization_name": item.site_log.organization.name if item.site_log.organization else None,
            "organization_contract_id": item.site_log.organization_contract_id,
            "contract_number": item.site_log.contract_number,
            "contract_subject": item.site_log.contract_subject,
            "log_date": _to_iso(item.site_log.log_date),
            "activity_row_id": item.id,
            "contractor_today_quantity": _safe_round(item.today_quantity),
            "contractor_cumulative_quantity": _safe_round(item.cumulative_quantity),
            "summary": item.site_log.summary,
            "current_work_summary": item.site_log.current_work_summary,
            "next_plan_summary": item.site_log.next_plan_summary,
        }
        for item in group_rows
    ]
    return {
        "ok": True,
        "data": {
            "row": payload_row,
            "site_log": {
                "id": log.id,
                "log_no": log.log_no,
                "log_type": log.log_type,
                "status_code": log.status_code,
                "project_code": log.project_code,
                "discipline_code": log.discipline_code,
                "organization_id": log.organization_id,
                "organization_name": log.organization.name if log.organization else None,
                "organization_contract_id": log.organization_contract_id,
                "contract_number": log.contract_number,
                "contract_subject": log.contract_subject,
                "log_date": _to_iso(log.log_date),
                "summary": log.summary,
                "current_work_summary": log.current_work_summary,
                "next_plan_summary": log.next_plan_summary,
            },
            "source_logs": source_logs,
        },
    }


def csv_text(db: Session, user: User, *, filters: dict[str, Any] | None = None, shape: str = "wide") -> str:
    normalized_shape = _norm(shape).lower() or "wide"
    payload = list_activity_measurements(db, user, filters=filters, page=1, page_size=5000, include_all_rows=True)
    rows = list(payload.get("data") or [])
    if normalized_shape == "long":
        fieldnames = [key for key, _label in WIDE_COLUMNS] + [key for key, _label in LONG_EXTRA_COLUMNS]
        export_rows: list[dict[str, Any]] = []
        for row in rows:
            steps = list(row.get("pms_steps") or [])
            if not steps:
                steps = [{"step_code": None, "step_title": None, "step_weight_pct": None, "is_current_step": False}]
            base = {key: row.get(key) for key, _label in WIDE_COLUMNS}
            for step in steps:
                export_rows.append(
                    {
                        **base,
                        "step_code": step.get("step_code"),
                        "step_title": step.get("step_title"),
                        "step_weight_pct": step.get("step_weight_pct"),
                        "is_current_step": step.get("is_current_step"),
                    }
                )
    else:
        fieldnames = [key for key, _label in WIDE_COLUMNS]
        export_rows = [{key: row.get(key) for key in fieldnames} for row in rows]

    buffer = StringIO()
    writer = csv.DictWriter(buffer, fieldnames=fieldnames, extrasaction="ignore")
    writer.writeheader()
    for row in export_rows:
        writer.writerow(row)
    return buffer.getvalue()
