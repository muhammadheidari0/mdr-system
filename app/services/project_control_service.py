from __future__ import annotations

import csv
import json
import logging
import time
from datetime import date, datetime
from io import StringIO
from typing import Any

from fastapi import HTTPException
from sqlalchemy import String, and_, case, cast, event, func, literal, or_, tuple_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, aliased, joinedload, selectinload

from app.api.dependencies import User, apply_organization_query_filters, apply_scope_query_filters
from app.db.models import (
    Organization,
    OrganizationContract,
    PaymentContractItem,
    PermitQcPermit,
    PermitQcPermitStation,
    PermitQcTemplate,
    PermitQcTemplateAssignment,
    ProjectControlActivityBoqMeasurement,
    ProjectControlActivityMeasurementState,
    ProjectControlActivityQcFeedback,
    SiteLog,
    SiteLogActivityCatalog,
    SiteLogActivityPaymentItem,
    SiteLogActivityPmsMapping,
    SiteLogActivityRow,
)
from app.services.access_control import resolve_effective_access
from app.services.payment_statement_service import is_payment_source_locked
from app.services.power_bi_tokens import PowerBiReportAccess


logger = logging.getLogger(__name__)

QC_STATUSES = {"PENDING", "PASSED", "FAILED", "NA"}
ACTIVITY_QC_FEEDBACK_STATUSES = {"APPROVED", "RETURNED", "REJECTED"}
MEASUREMENT_STATUSES = {"DRAFT", "MEASURED", "VERIFIED"}
EDITABLE_MEASUREMENT_STATUSES = {"DRAFT", "MEASURED"}
BOQ_MEASUREMENT_STATUSES = {"PENDING", "SPECIALIST_DONE", "SUPERVISOR_DONE"}
BOQ_DIMENSION_FIELDS = (
    "measurement_count",
    "measurement_length",
    "measurement_height",
    "measurement_width",
    "measurement_unit_weight",
    "deduction_quantity",
)
IGNORED_PERMIT_QC_STATUSES = {"DRAFT", "CANCELLED"}
NO_DISCIPLINE_SCOPE = "__NO_DISC__"
ANY_DISCIPLINE_SCOPE = "__ANY_DISC__"
PAYMENT_WORK_QUICK_FILTER_ORDER = [
    "all",
    "no_boq",
    "pending",
    "supervisor_done",
    "ready",
    "verified",
    "warning",
    "qc_failed",
]
PAYMENT_WORK_QUICK_FILTERS = set(PAYMENT_WORK_QUICK_FILTER_ORDER)
PAYMENT_WORK_QC_REQUIRED_FILTERS = {"warning", "qc_failed"}


class _TimingProbe:
    def __init__(self, name: str) -> None:
        self.name = name
        self.enabled = logger.isEnabledFor(logging.DEBUG)
        self.started_at = time.perf_counter()
        self.last_mark_at = self.started_at
        self.marks: list[tuple[str, float]] = []
        self.sql_query_count = 0
        self._sql_target: Any | None = None
        self._sql_listener: Any | None = None

    def watch_sql(self, db: Session) -> "_TimingProbe":
        if not self.enabled:
            return self
        try:
            target = db.get_bind()
        except Exception:
            return self
        if target is None:
            return self

        def before_cursor_execute(
            _conn: Any,
            _cursor: Any,
            _statement: str,
            _parameters: Any,
            _context: Any,
            _executemany: bool,
        ) -> None:
            self.sql_query_count += 1

        event.listen(target, "before_cursor_execute", before_cursor_execute)
        self._sql_target = target
        self._sql_listener = before_cursor_execute
        return self

    def response_bytes(self, payload: Any) -> int | None:
        if not self.enabled:
            return None
        try:
            return len(json.dumps(payload, ensure_ascii=False, default=str).encode("utf-8"))
        except (TypeError, ValueError):
            return None

    def mark(self, label: str) -> None:
        if not self.enabled:
            return
        now = time.perf_counter()
        self.marks.append((label, now - self.last_mark_at))
        self.last_mark_at = now

    def finish(self, **context: Any) -> None:
        if not self.enabled:
            return
        total_ms = round((time.perf_counter() - self.started_at) * 1000, 2)
        mark_payload = {label: round(seconds * 1000, 2) for label, seconds in self.marks}
        context.setdefault("sql_query_count", self.sql_query_count)
        logger.debug(
            "project_control_timing name=%s total_ms=%s marks=%s context=%s",
            self.name,
            total_ms,
            mark_payload,
            context,
        )
        if self._sql_target is not None and self._sql_listener is not None:
            try:
                event.remove(self._sql_target, "before_cursor_execute", self._sql_listener)
            except Exception:
                pass
            self._sql_target = None
            self._sql_listener = None


def _positive_int_filter_values(value: Any, field_name: str) -> list[int]:
    if value is None:
        return []
    raw_values: list[Any]
    if isinstance(value, (list, tuple, set)):
        raw_values = list(value)
    else:
        raw_values = [value]

    out: list[int] = []
    for raw in raw_values:
        for part in str(raw or "").replace(";", ",").split(","):
            item = part.strip()
            if not item:
                continue
            try:
                parsed = int(item)
            except (TypeError, ValueError):
                raise HTTPException(status_code=400, detail=f"Invalid {field_name}: {item}") from None
            if parsed <= 0:
                raise HTTPException(status_code=400, detail=f"Invalid {field_name}: {item}")
            out.append(parsed)
    return sorted(set(out))


def _organization_filter_ids(filters: dict[str, Any]) -> list[int]:
    ids = _positive_int_filter_values(filters.get("organization_ids"), "organization_ids")
    ids.extend(_positive_int_filter_values(filters.get("organization_id"), "organization_id"))
    return sorted(set(ids))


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
    ("payment_contract_item_id", "Payment BOQ Item ID"),
    ("payment_item_code", "Payment BOQ Code"),
    ("payment_item_title", "Payment BOQ Title"),
    ("payment_unit", "Payment Unit"),
    ("payment_unit_rate", "Payment Unit Rate"),
    ("activity_code", "Activity Code"),
    ("activity_title", "Activity Title"),
    ("catalog_default_quantity", "Activity Catalog Qty"),
    ("block", "Block"),
    ("floor", "Floor"),
    ("contractor_unit", "Contractor Unit"),
    ("contractor_today_quantity", "Contractor Today Qty"),
    ("contractor_cumulative_quantity", "Contractor Cumulative Qty"),
    ("supervisor_unit", "Supervisor Unit"),
    ("supervisor_today_quantity", "Supervisor Today Qty"),
    ("supervisor_cumulative_quantity", "Supervisor Cumulative Qty"),
    ("specialist_approved_quantity", "Specialist Approved Qty"),
    ("specialist_approved_at", "Specialist Approved At"),
    ("specialist_approved_by_user_id", "Specialist Approved By"),
    ("supervisor_approved_quantity", "Supervisor Approved Qty"),
    ("supervisor_approved_at", "Supervisor Approved At"),
    ("supervisor_approved_by_user_id", "Supervisor Approved By"),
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

PAYMENT_WORK_REPORT_COLUMNS: list[tuple[str, str]] = [
    ("project_code", "Project"),
    ("discipline_code", "Discipline"),
    ("organization_name", "Organization"),
    ("contract_number", "Contract No"),
    ("contract_subject", "Contract Subject"),
    ("activity_code", "Activity Code"),
    ("activity_title", "Activity Title"),
    ("payment_item_code", "BOQ Code"),
    ("payment_item_title", "BOQ Title"),
    ("payment_unit", "BOQ Unit"),
    ("supervisor_unit", "Verified Unit"),
    ("contract_quantity", "Contract Qty"),
    ("verified_quantity", "Verified Qty"),
    ("unit_rate", "Unit Rate"),
    ("gross_amount", "Gross Amount"),
    ("measurement_status", "Measurement Status"),
    ("warnings", "Warnings"),
]

PAYMENT_WORK_REPORT_ITEM_COLUMNS: list[tuple[str, str]] = [
    ("project_code", "Project"),
    ("discipline_code", "Discipline"),
    ("organization_name", "Organization"),
    ("contract_number", "Contract No"),
    ("contract_subject", "Contract Subject"),
    ("payment_item_code", "BOQ Code"),
    ("payment_item_title", "BOQ Title"),
    ("payment_unit", "BOQ Unit"),
    ("contract_quantity", "Contract Qty"),
    ("verified_quantity", "Verified Qty"),
    ("remaining_quantity", "Remaining Qty"),
    ("progress_pct", "Progress %"),
    ("unit_rate", "Unit Rate"),
    ("contract_amount", "Contract Amount"),
    ("gross_amount", "Gross Amount"),
    ("activity_count", "Verified Activity Count"),
    ("source_log_count", "Source Report Count"),
    ("warning_count", "Warning Count"),
    ("warnings", "Warnings"),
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


def _measurement_discipline_scope(value: Any) -> str:
    return _upper(value) or NO_DISCIPLINE_SCOPE


def _permit_qc_discipline_cache_scope(value: Any) -> str:
    return _upper(value) or ANY_DISCIPLINE_SCOPE


def _session_cache(db: Session, key: str) -> dict[Any, Any]:
    return db.info.setdefault(key, {})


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


def _base_query(
    db: Session,
    user: User | None,
    *,
    bi_access: PowerBiReportAccess | None = None,
    eager: bool = True,
):
    query = (
        db.query(SiteLogActivityRow)
        .join(SiteLog, SiteLog.id == SiteLogActivityRow.site_log_id)
        .filter(SiteLog.status_code.in_(["SUBMITTED", "VERIFIED", "CLOSED"]))
    )
    if eager:
        query = query.options(
            joinedload(SiteLogActivityRow.site_log).joinedload(SiteLog.organization),
            joinedload(SiteLogActivityRow.site_log).joinedload(SiteLog.organization_contract),
            selectinload(SiteLogActivityRow.pms_mapping).selectinload(SiteLogActivityPmsMapping.steps),
            selectinload(SiteLogActivityRow.pms_mapping)
            .joinedload(SiteLogActivityPmsMapping.activity_catalog)
            .joinedload(SiteLogActivityCatalog.payment_contract_item),
            selectinload(SiteLogActivityRow.pms_mapping)
            .joinedload(SiteLogActivityPmsMapping.activity_catalog)
            .selectinload(SiteLogActivityCatalog.payment_item_links)
            .joinedload(SiteLogActivityPaymentItem.payment_contract_item),
        )
    if user is not None:
        query = apply_scope_query_filters(
            query,
            db,
            user,
            project_column=SiteLog.project_code,
            discipline_column=SiteLog.discipline_code,
        )
        query = apply_organization_query_filters(query, db, user, organization_column=SiteLog.organization_id)
    elif bi_access is not None and bi_access.allowed_project_codes:
        query = query.filter(SiteLog.project_code.in_(bi_access.allowed_project_codes))
    return query


def _mapped_activity_catalog(row: SiteLogActivityRow) -> SiteLogActivityCatalog | None:
    log = row.site_log
    project_code = _upper(getattr(log, "project_code", None))
    activity_code = _upper(getattr(row, "activity_code", None))
    mapped_catalog = getattr(getattr(row, "pms_mapping", None), "activity_catalog", None)
    if not mapped_catalog or not project_code or not activity_code:
        return None
    if _upper(getattr(mapped_catalog, "project_code", None)) != project_code:
        return None
    if _upper(getattr(mapped_catalog, "activity_code", None)) != activity_code:
        return None
    return mapped_catalog


def _cached_activity_catalog(row: SiteLogActivityRow) -> tuple[bool, SiteLogActivityCatalog | None]:
    mapped_catalog = _mapped_activity_catalog(row)
    if mapped_catalog is not None:
        return True, mapped_catalog
    if bool(getattr(row, "_pc_activity_catalog_cache_loaded", False)):
        return True, getattr(row, "_pc_activity_catalog_cache", None)
    return False, None


def _set_cached_activity_catalog(row: SiteLogActivityRow, catalog: SiteLogActivityCatalog | None) -> None:
    setattr(row, "_pc_activity_catalog_cache_loaded", True)
    setattr(row, "_pc_activity_catalog_cache", catalog)


def _cached_measurement_state(
    row: SiteLogActivityRow,
) -> tuple[bool, ProjectControlActivityMeasurementState | None]:
    if bool(getattr(row, "_pc_measurement_state_cache_loaded", False)):
        return True, getattr(row, "_pc_measurement_state_cache", None)
    return False, None


def _set_cached_measurement_state(
    row: SiteLogActivityRow,
    state: ProjectControlActivityMeasurementState | None,
) -> None:
    setattr(row, "_pc_measurement_state_cache_loaded", True)
    setattr(row, "_pc_measurement_state_cache", state)


def _query_activity_catalog(
    db: Session,
    *,
    project_code: str,
    activity_code: str,
) -> SiteLogActivityCatalog | None:
    return (
        db.query(SiteLogActivityCatalog)
        .options(
            joinedload(SiteLogActivityCatalog.payment_contract_item),
            selectinload(SiteLogActivityCatalog.payment_item_links).joinedload(
                SiteLogActivityPaymentItem.payment_contract_item
            ),
        )
        .filter(
            SiteLogActivityCatalog.project_code == project_code,
            SiteLogActivityCatalog.activity_code == activity_code,
        )
        .order_by(SiteLogActivityCatalog.id.asc())
        .first()
    )


def _preload_activity_catalogs(db: Session, rows: list[SiteLogActivityRow]) -> None:
    missing: dict[tuple[str, str], list[SiteLogActivityRow]] = {}
    for row in rows:
        loaded, _catalog = _cached_activity_catalog(row)
        if loaded:
            continue
        log = row.site_log
        project_code = _upper(getattr(log, "project_code", None))
        activity_code = _upper(getattr(row, "activity_code", None))
        if project_code and activity_code:
            missing.setdefault((project_code, activity_code), []).append(row)
    if not missing:
        return

    project_codes = {project_code for project_code, _activity_code in missing}
    activity_codes = {activity_code for _project_code, activity_code in missing}
    catalogs = (
        db.query(SiteLogActivityCatalog)
        .options(
            joinedload(SiteLogActivityCatalog.payment_contract_item),
            selectinload(SiteLogActivityCatalog.payment_item_links).joinedload(
                SiteLogActivityPaymentItem.payment_contract_item
            ),
        )
        .filter(
            SiteLogActivityCatalog.project_code.in_(project_codes),
            SiteLogActivityCatalog.activity_code.in_(activity_codes),
        )
        .order_by(SiteLogActivityCatalog.id.asc())
        .all()
    )
    by_key: dict[tuple[str, str], SiteLogActivityCatalog] = {}
    for catalog in catalogs:
        key = (_upper(getattr(catalog, "project_code", None)), _upper(getattr(catalog, "activity_code", None)))
        if key[0] and key[1] and key not in by_key:
            by_key[key] = catalog
    for key, row_list in missing.items():
        catalog = by_key.get(key)
        for row in row_list:
            _set_cached_activity_catalog(row, catalog)


def _activity_work_package(db: Session, row: SiteLogActivityRow) -> str | None:
    log = row.site_log
    project_code = _upper(getattr(log, "project_code", None))
    activity_code = _upper(row.activity_code)
    if not project_code or not activity_code:
        return None

    loaded, catalog = _cached_activity_catalog(row)
    if catalog is not None:
        return _upper(getattr(catalog, "work_package", None)) or None
    if loaded:
        return None

    catalog = _query_activity_catalog(db, project_code=project_code, activity_code=activity_code)
    _set_cached_activity_catalog(row, catalog)
    return _upper(getattr(catalog, "work_package", None)) if catalog else None


def _activity_catalog_default_quantity(db: Session, row: SiteLogActivityRow) -> float | None:
    log = row.site_log
    project_code = _upper(getattr(log, "project_code", None))
    activity_code = _upper(row.activity_code)
    if not project_code or not activity_code:
        return None

    loaded, catalog = _cached_activity_catalog(row)
    if catalog is not None:
        return _safe_round(getattr(catalog, "default_quantity", None))
    if loaded:
        return None

    catalog = _query_activity_catalog(db, project_code=project_code, activity_code=activity_code)
    _set_cached_activity_catalog(row, catalog)
    return _safe_round(getattr(catalog, "default_quantity", None)) if catalog else None


def _activity_measurement_key(db: Session, row: SiteLogActivityRow) -> tuple[str, str | None]:
    work_package = _activity_work_package(db, row)
    activity_code = _upper(getattr(row, "activity_code", None))
    if work_package and activity_code:
        return f"WP:{_upper(work_package)}|ACT:{activity_code}", _upper(work_package)
    return f"ROW:{int(getattr(row, 'id', 0) or 0)}", _upper(work_package) or None


def _parse_activity_measurement_key(measurement_key: str | None) -> tuple[str, str] | None:
    key = str(measurement_key or "")
    if not key.startswith("WP:") or "|ACT:" not in key:
        return None
    work_package, activity_code = key[3:].split("|ACT:", 1)
    work_package = _upper(work_package)
    activity_code = _upper(activity_code)
    if not work_package or not activity_code:
        return None
    return work_package, activity_code


def _verified_measurement_fast_keys(
    db: Session,
    filters: dict[str, Any],
) -> tuple[list[int], list[tuple[str, str, str, str]]] | None:
    project_code = _upper(filters.get("project_code"))

    query = db.query(ProjectControlActivityMeasurementState).filter(
        func.upper(func.coalesce(ProjectControlActivityMeasurementState.measurement_status, literal("")))
        == "VERIFIED",
    )
    if project_code:
        query = query.filter(ProjectControlActivityMeasurementState.project_code == project_code)
    discipline_code = _upper(filters.get("discipline_code"))
    if discipline_code:
        query = query.filter(
            ProjectControlActivityMeasurementState.discipline_code
            == _measurement_discipline_scope(discipline_code)
        )
    row_ids: set[int] = set()
    catalog_keys: set[tuple[str, str, str, str]] = set()
    for state in query.all():
        state_project_code = _upper(getattr(state, "project_code", None))
        if not state_project_code:
            continue
        measurement_key = str(getattr(state, "measurement_key", "") or "")
        if measurement_key.startswith("ROW:"):
            try:
                row_ids.add(int(measurement_key[4:]))
            except ValueError:
                continue
            continue

        work_package = _upper(getattr(state, "work_package", None))
        activity_code = _upper(getattr(state, "activity_code", None))
        if not work_package or not activity_code:
            parsed = _parse_activity_measurement_key(measurement_key)
            if parsed:
                work_package, activity_code = parsed
        discipline_scope = _measurement_discipline_scope(getattr(state, "discipline_code", None))
        if discipline_scope and work_package and activity_code:
            catalog_keys.add((state_project_code, discipline_scope, work_package, activity_code))

    return sorted(row_ids), sorted(catalog_keys)


def _measurement_state_lookup_key(
    db: Session,
    row: SiteLogActivityRow,
) -> tuple[str, str, str] | None:
    log = row.site_log
    project_code = _upper(getattr(log, "project_code", None))
    discipline_code = _measurement_discipline_scope(getattr(log, "discipline_code", None))
    measurement_key, _work_package = _activity_measurement_key(db, row)
    if not project_code or not measurement_key:
        return None
    return project_code, discipline_code, measurement_key


def _preload_measurement_states(db: Session, rows: list[SiteLogActivityRow]) -> None:
    missing: dict[tuple[str, str, str], list[SiteLogActivityRow]] = {}
    for row in rows:
        loaded, _state = _cached_measurement_state(row)
        if loaded:
            continue
        key = _measurement_state_lookup_key(db, row)
        if key:
            missing.setdefault(key, []).append(row)
    if not missing:
        return

    project_codes = {project_code for project_code, _discipline_code, _measurement_key in missing}
    discipline_codes = {discipline_code for _project_code, discipline_code, _measurement_key in missing}
    measurement_keys = {measurement_key for _project_code, _discipline_code, measurement_key in missing}
    states = (
        db.query(ProjectControlActivityMeasurementState)
        .filter(
            ProjectControlActivityMeasurementState.project_code.in_(project_codes),
            ProjectControlActivityMeasurementState.discipline_code.in_(discipline_codes),
            ProjectControlActivityMeasurementState.measurement_key.in_(measurement_keys),
        )
        .all()
    )
    by_key: dict[tuple[str, str, str], ProjectControlActivityMeasurementState] = {}
    for state in states:
        key = (
            _upper(getattr(state, "project_code", None)),
            _measurement_discipline_scope(getattr(state, "discipline_code", None)),
            str(getattr(state, "measurement_key", "") or ""),
        )
        if key[0] and key[2] and key not in by_key:
            by_key[key] = state

    for key, row_list in missing.items():
        state = by_key.get(key)
        for row in row_list:
            _set_cached_measurement_state(row, state)


def _load_measurement_state(
    db: Session,
    row: SiteLogActivityRow,
    *,
    create: bool = False,
    user: User | None = None,
) -> ProjectControlActivityMeasurementState | None:
    log = row.site_log
    project_code = _upper(getattr(log, "project_code", None))
    discipline_code = _measurement_discipline_scope(getattr(log, "discipline_code", None))
    measurement_key, work_package = _activity_measurement_key(db, row)
    if not project_code or not measurement_key:
        return None

    loaded, cached_state = _cached_measurement_state(row)
    if loaded and cached_state is not None:
        return cached_state
    if loaded and not create:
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
        _set_cached_measurement_state(row, state)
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
            _set_cached_measurement_state(row, state)
            return state
        raise
    _set_cached_measurement_state(row, state)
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
            else None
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
        "specialist_approved_quantity": (
            getattr(state, "specialist_approved_quantity", None)
            if state and getattr(state, "specialist_approved_quantity", None) is not None
            else None
        ),
        "specialist_approved_at": getattr(state, "specialist_approved_at", None) if state else None,
        "specialist_approved_by_user_id": (
            getattr(state, "specialist_approved_by_user_id", None)
            if state and getattr(state, "specialist_approved_by_user_id", None)
            else None
        ),
        "supervisor_approved_at": getattr(state, "supervisor_approved_at", None) if state else None,
        "supervisor_approved_by_user_id": (
            getattr(state, "supervisor_approved_by_user_id", None)
            if state and getattr(state, "supervisor_approved_by_user_id", None)
            else None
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
    discipline_code: str | None,
    work_package: str,
) -> bool:
    cache_key = (
        _upper(project_code),
        _permit_qc_discipline_cache_scope(discipline_code),
        _upper(work_package),
    )
    cache = _session_cache(db, "project_control_permit_qc_assignment_cache")
    if cache_key in cache:
        return bool(cache[cache_key])

    query = (
        db.query(PermitQcTemplateAssignment.id)
        .join(PermitQcTemplate, PermitQcTemplate.id == PermitQcTemplateAssignment.template_id)
        .filter(
            PermitQcTemplateAssignment.is_active.is_(True),
            PermitQcTemplate.is_active.is_(True),
            PermitQcTemplateAssignment.project_code == project_code,
            PermitQcTemplateAssignment.work_package == work_package,
        )
    )
    if discipline_code:
        query = query.filter(PermitQcTemplateAssignment.discipline_code == discipline_code)
    result = query.first() is not None
    cache[cache_key] = result
    return result


def _linked_permit_qc_rows(
    db: Session,
    *,
    project_code: str,
    discipline_code: str | None,
    work_package: str,
) -> list[PermitQcPermit]:
    cache_key = (
        _upper(project_code),
        _permit_qc_discipline_cache_scope(discipline_code),
        _upper(work_package),
    )
    cache = _session_cache(db, "project_control_linked_permit_qc_cache")
    if cache_key in cache:
        return list(cache[cache_key])

    query = (
        db.query(PermitQcPermit)
        .options(selectinload(PermitQcPermit.stations))
        .filter(
            PermitQcPermit.project_code == project_code,
            PermitQcPermit.work_package == work_package,
            ~PermitQcPermit.status_code.in_(IGNORED_PERMIT_QC_STATUSES),
        )
    )
    rows = query.order_by(PermitQcPermit.created_at.desc(), PermitQcPermit.id.desc()).all()
    cache[cache_key] = rows
    return list(rows)


def _preload_permit_qc_contexts(db: Session, rows: list[SiteLogActivityRow]) -> None:
    exact_keys: set[tuple[str, str, str]] = set()
    any_keys: set[tuple[str, str, str]] = set()
    for row in rows:
        log = row.site_log
        project_code = _upper(getattr(log, "project_code", None))
        discipline_code = _upper(getattr(log, "discipline_code", None))
        work_package = _activity_work_package(db, row)
        if not project_code or not work_package:
            continue
        package_code = _upper(work_package)
        exact_keys.add((project_code, _permit_qc_discipline_cache_scope(discipline_code), package_code))
        any_keys.add((project_code, ANY_DISCIPLINE_SCOPE, package_code))

    target_keys = exact_keys | any_keys
    if not target_keys:
        return

    assignment_cache = _session_cache(db, "project_control_permit_qc_assignment_cache")
    missing_assignment_keys = {key for key in target_keys if key not in assignment_cache}
    if missing_assignment_keys:
        project_codes = {key[0] for key in missing_assignment_keys}
        work_packages = {key[2] for key in missing_assignment_keys}
        assignment_rows = (
            db.query(PermitQcTemplateAssignment)
            .join(PermitQcTemplate, PermitQcTemplate.id == PermitQcTemplateAssignment.template_id)
            .filter(
                PermitQcTemplateAssignment.is_active.is_(True),
                PermitQcTemplate.is_active.is_(True),
                PermitQcTemplateAssignment.project_code.in_(project_codes),
                PermitQcTemplateAssignment.work_package.in_(work_packages),
            )
            .all()
        )
        any_assignment_keys: set[tuple[str, str, str]] = set()
        exact_assignment_keys: set[tuple[str, str, str]] = set()
        for assignment in assignment_rows:
            project_code = _upper(getattr(assignment, "project_code", None))
            work_package = _upper(getattr(assignment, "work_package", None))
            discipline_code = _upper(getattr(assignment, "discipline_code", None))
            if not project_code or not work_package:
                continue
            any_assignment_keys.add((project_code, ANY_DISCIPLINE_SCOPE, work_package))
            if discipline_code:
                exact_assignment_keys.add(
                    (project_code, _permit_qc_discipline_cache_scope(discipline_code), work_package)
                )
        for key in missing_assignment_keys:
            assignment_cache[key] = key in any_assignment_keys if key[1] == ANY_DISCIPLINE_SCOPE else key in exact_assignment_keys

    permit_cache = _session_cache(db, "project_control_linked_permit_qc_cache")
    missing_permit_keys = {key for key in target_keys if key not in permit_cache}
    if missing_permit_keys:
        project_codes = {key[0] for key in missing_permit_keys}
        work_packages = {key[2] for key in missing_permit_keys}
        permit_rows = (
            db.query(PermitQcPermit)
            .options(selectinload(PermitQcPermit.stations))
            .filter(
                PermitQcPermit.project_code.in_(project_codes),
                PermitQcPermit.work_package.in_(work_packages),
                ~PermitQcPermit.status_code.in_(IGNORED_PERMIT_QC_STATUSES),
            )
            .order_by(PermitQcPermit.created_at.desc(), PermitQcPermit.id.desc())
            .all()
        )
        permits_by_any_key: dict[tuple[str, str, str], list[PermitQcPermit]] = {}
        permits_by_exact_key: dict[tuple[str, str, str], list[PermitQcPermit]] = {}
        for permit in permit_rows:
            project_code = _upper(getattr(permit, "project_code", None))
            work_package = _upper(getattr(permit, "work_package", None))
            discipline_code = _upper(getattr(permit, "discipline_code", None))
            if not project_code or not work_package:
                continue
            any_key = (project_code, ANY_DISCIPLINE_SCOPE, work_package)
            permits_by_any_key.setdefault(any_key, []).append(permit)
            if discipline_code:
                exact_key = (project_code, _permit_qc_discipline_cache_scope(discipline_code), work_package)
                permits_by_exact_key.setdefault(exact_key, []).append(permit)
        for key in missing_permit_keys:
            source = permits_by_any_key if key[1] == ANY_DISCIPLINE_SCOPE else permits_by_exact_key
            permit_cache[key] = list(source.get(key, []))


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
    if not project_code or not work_package:
        return {
            "work_package": work_package,
            "qc_source": "MANUAL",
            "qc_match_scope": "LEGACY",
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
    qc_match_scope = "PROJECT_DISCIPLINE_PACKAGE" if discipline_code else "PROJECT_PACKAGE"
    if discipline_code and not assignment_required and not permits:
        assignment_required = _has_active_permit_qc_assignment(
            db,
            project_code=project_code,
            discipline_code=None,
            work_package=work_package,
        )
        permits = _linked_permit_qc_rows(
            db,
            project_code=project_code,
            discipline_code=None,
            work_package=work_package,
        )
        if assignment_required or permits:
            qc_match_scope = "PROJECT_PACKAGE"
    linked_count = len(permits)
    if not assignment_required and linked_count == 0:
        return {
            "work_package": work_package,
            "qc_source": "MANUAL",
            "qc_match_scope": "LEGACY",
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
        "qc_match_scope": qc_match_scope,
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
    _preload_activity_catalogs(db, candidates)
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
    if not project_code or not activity_code or not work_package:
        return [row]
    discipline_filter = (
        SiteLog.discipline_code == discipline_code
        if discipline_code
        else or_(SiteLog.discipline_code.is_(None), SiteLog.discipline_code == "")
    )
    candidates = (
        _base_query(db, user)
        .filter(
            SiteLog.project_code == project_code,
            discipline_filter,
            SiteLogActivityRow.activity_code == activity_code,
        )
        .order_by(SiteLog.log_date.desc(), SiteLog.id.desc(), SiteLogActivityRow.sort_order.asc(), SiteLogActivityRow.id.asc())
        .all()
    )
    _preload_activity_catalogs(db, candidates)
    _preload_measurement_states(db, candidates)
    return [
        candidate
        for candidate in candidates
        if _activity_measurement_key(db, candidate)[0] == measurement_key
    ] or [row]


def _apply_filters(query, filters: dict[str, Any]):
    project_code = _upper(filters.get("project_code"))
    discipline_code = _upper(filters.get("discipline_code"))
    organization_name = _norm(filters.get("organization_name"))
    activity_code = _upper(filters.get("activity_code"))
    pms_template_code = _upper(filters.get("pms_template_code"))
    qc_status = _upper(filters.get("qc_status"))
    measurement_status = _upper(filters.get("measurement_status"))
    organization_ids = _organization_filter_ids(filters)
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
    if organization_ids:
        query = query.filter(SiteLog.organization_id.in_(organization_ids))
    if organization_name:
        query = query.filter(SiteLog.organization.has(Organization.name.ilike(f"%{organization_name}%")))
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
                SiteLog.organization.has(Organization.name.ilike(pattern)),
                SiteLog.contract_number.ilike(pattern),
                SiteLog.contract_subject.ilike(pattern),
                SiteLogActivityRow.activity_code.ilike(pattern),
                SiteLogActivityRow.activity_title.ilike(pattern),
                SiteLogActivityRow.block.ilike(pattern),
                SiteLogActivityRow.floor.ilike(pattern),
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


def _catalog_payment_items(catalog: SiteLogActivityCatalog | None) -> list[PaymentContractItem]:
    if not catalog:
        return []
    links = sorted(
        list(getattr(catalog, "payment_item_links", []) or []),
        key=lambda link: int(getattr(link, "id", 0) or 0),
    )
    items = [
        item
        for item in (getattr(link, "payment_contract_item", None) for link in links)
        if item is not None
    ]
    if not items:
        legacy = getattr(catalog, "payment_contract_item", None)
        if legacy is not None:
            items.append(legacy)
    return items


def _activity_payment_contract_items(db: Session, row: SiteLogActivityRow) -> list[PaymentContractItem]:
    log = row.site_log
    project_code = _upper(getattr(log, "project_code", None))
    activity_code = _upper(getattr(row, "activity_code", None))
    loaded, catalog = _cached_activity_catalog(row)
    if catalog is not None:
        return _catalog_payment_items(catalog)
    if loaded:
        return []
    if not project_code or not activity_code:
        return []
    catalog = _query_activity_catalog(db, project_code=project_code, activity_code=activity_code)
    _set_cached_activity_catalog(row, catalog)
    return _catalog_payment_items(catalog)


def _activity_payment_contract_item(db: Session, row: SiteLogActivityRow) -> PaymentContractItem | None:
    items = _activity_payment_contract_items(db, row)
    return items[0] if items else None


def _serialize_payment_item_summary(item: PaymentContractItem | None) -> dict[str, Any]:
    if not item:
        return {
            "payment_contract_item_id": None,
            "payment_item_code": None,
            "payment_item_title": None,
            "payment_unit": None,
            "payment_unit_rate": None,
            "payment_contract_quantity": None,
            "payment_item_is_active": None,
        }
    return {
        "payment_contract_item_id": int(item.id or 0),
        "payment_item_code": _upper(getattr(item, "item_code", None)),
        "payment_item_title": _norm(getattr(item, "title", None)) or None,
        "payment_unit": _norm(getattr(item, "unit", None)) or None,
        "payment_unit_rate": _safe_round(getattr(item, "unit_rate", None)),
        "payment_contract_quantity": _safe_round(getattr(item, "contract_quantity", None)),
        "payment_item_is_active": bool(getattr(item, "is_active", False)),
    }


def _payment_item_id(value: Any) -> int:
    try:
        return int(value or 0)
    except Exception:
        return 0


def _active_payment_item_summaries(row: dict[str, Any]) -> list[dict[str, Any]]:
    items = [dict(item or {}) for item in row.get("payment_contract_items") or []]
    if not items and row.get("payment_contract_item_id"):
        items = [
            {
                "payment_contract_item_id": row.get("payment_contract_item_id"),
                "payment_item_code": row.get("payment_item_code"),
                "payment_item_title": row.get("payment_item_title"),
                "payment_unit": row.get("payment_unit"),
                "payment_unit_rate": row.get("payment_unit_rate"),
                "payment_contract_quantity": row.get("payment_contract_quantity"),
                "payment_item_is_active": row.get("payment_item_is_active"),
            }
        ]
    return [
        item
        for item in items
        if _payment_item_id(item.get("payment_contract_item_id")) > 0 and item.get("payment_item_is_active") is not False
    ]


def _boq_measurement_status(
    specialist_quantity: Any,
    supervisor_quantity: Any,
) -> str:
    if supervisor_quantity is not None:
        return "SUPERVISOR_DONE"
    if specialist_quantity is not None:
        return "SPECIALIST_DONE"
    return "PENDING"


def _boq_measurement_count_value(value: Any) -> float:
    parsed = _safe_float(value)
    return parsed if parsed is not None else 1.0


def _boq_measurement_dimension_value(measurement: ProjectControlActivityBoqMeasurement | None, field: str) -> float | None:
    if measurement is None:
        return 1.0 if field == "measurement_count" else None
    if field == "measurement_count":
        return _boq_measurement_count_value(getattr(measurement, field, None))
    return _safe_float(getattr(measurement, field, None))


def _calculate_boq_supervisor_quantity_from_dimensions(
    measurement: ProjectControlActivityBoqMeasurement,
) -> float:
    value = _boq_measurement_count_value(getattr(measurement, "measurement_count", None))
    for field in ("measurement_length", "measurement_height", "measurement_width", "measurement_unit_weight"):
        factor = _safe_float(getattr(measurement, field, None))
        if factor is not None:
            value *= factor
    deduction = _safe_float(getattr(measurement, "deduction_quantity", None)) or 0.0
    return value - deduction


def _boq_measurement_identity_from_row(row: dict[str, Any]) -> tuple[str, str, str] | None:
    project_code = _upper(row.get("project_code"))
    discipline_code = _measurement_discipline_scope(row.get("discipline_code"))
    measurement_key = _norm(row.get("measurement_key"))
    if not project_code or not measurement_key:
        return None
    return project_code, discipline_code, measurement_key


def _boq_measurement_identity_from_activity(
    db: Session,
    row: SiteLogActivityRow,
) -> tuple[str, str, str, str | None] | None:
    log = row.site_log
    project_code = _upper(getattr(log, "project_code", None))
    discipline_code = _measurement_discipline_scope(getattr(log, "discipline_code", None))
    measurement_key, work_package = _activity_measurement_key(db, row)
    if not project_code or not measurement_key:
        return None
    return project_code, discipline_code, measurement_key, work_package


def _boq_measurement_lookup(
    db: Session,
    rows: list[dict[str, Any]],
) -> dict[tuple[str, str, str, int], ProjectControlActivityBoqMeasurement]:
    identities = [_boq_measurement_identity_from_row(row) for row in rows]
    identities = [identity for identity in identities if identity is not None]
    item_ids = {
        _payment_item_id(item.get("payment_contract_item_id"))
        for row in rows
        for item in _active_payment_item_summaries(row)
        if _payment_item_id(item.get("payment_contract_item_id")) > 0
    }
    if not identities or not item_ids:
        return {}
    project_codes = {identity[0] for identity in identities}
    discipline_codes = {identity[1] for identity in identities}
    measurement_keys = {identity[2] for identity in identities}
    found = (
        db.query(ProjectControlActivityBoqMeasurement)
        .filter(
            ProjectControlActivityBoqMeasurement.project_code.in_(project_codes),
            ProjectControlActivityBoqMeasurement.discipline_code.in_(discipline_codes),
            ProjectControlActivityBoqMeasurement.measurement_key.in_(measurement_keys),
            ProjectControlActivityBoqMeasurement.payment_contract_item_id.in_(item_ids),
        )
        .all()
    )
    return {
        (
            _upper(item.project_code),
            _upper(item.discipline_code),
            _norm(item.measurement_key),
            int(item.payment_contract_item_id or 0),
        ): item
        for item in found
    }


def _load_activity_boq_measurement(
    db: Session,
    row: SiteLogActivityRow,
    payment_contract_item_id: int,
    *,
    create: bool = False,
    user: User | None = None,
) -> ProjectControlActivityBoqMeasurement | None:
    identity = _boq_measurement_identity_from_activity(db, row)
    if identity is None:
        return None
    project_code, discipline_code, measurement_key, work_package = identity
    item_id = int(payment_contract_item_id or 0)
    if item_id <= 0:
        return None
    found = (
        db.query(ProjectControlActivityBoqMeasurement)
        .filter(
            ProjectControlActivityBoqMeasurement.project_code == project_code,
            ProjectControlActivityBoqMeasurement.discipline_code == discipline_code,
            ProjectControlActivityBoqMeasurement.measurement_key == measurement_key,
            ProjectControlActivityBoqMeasurement.payment_contract_item_id == item_id,
        )
        .first()
    )
    if found or not create:
        return found
    now = datetime.utcnow()
    found = ProjectControlActivityBoqMeasurement(
        project_code=project_code,
        discipline_code=discipline_code,
        measurement_key=measurement_key,
        work_package=work_package,
        activity_code=_upper(getattr(row, "activity_code", None)) or None,
        activity_title=getattr(row, "activity_title", None),
        payment_contract_item_id=item_id,
        measurement_count=1.0,
        status_code="PENDING",
        created_at=now,
        updated_at=now,
    )
    try:
        with db.begin_nested():
            db.add(found)
            db.flush()
    except IntegrityError:
        found = (
            db.query(ProjectControlActivityBoqMeasurement)
            .filter(
                ProjectControlActivityBoqMeasurement.project_code == project_code,
                ProjectControlActivityBoqMeasurement.discipline_code == discipline_code,
                ProjectControlActivityBoqMeasurement.measurement_key == measurement_key,
                ProjectControlActivityBoqMeasurement.payment_contract_item_id == item_id,
            )
            .first()
        )
    return found


def _serialize_activity_boq_item(
    activity_row: dict[str, Any],
    payment_item: dict[str, Any],
    measurement: ProjectControlActivityBoqMeasurement | None,
) -> dict[str, Any]:
    specialist_quantity = (
        getattr(measurement, "specialist_approved_quantity", None)
        if measurement is not None
        else None
    )
    supervisor_quantity = (
        getattr(measurement, "supervisor_approved_quantity", None)
        if measurement is not None
        else None
    )
    payment_row = {
        **activity_row,
        **dict(payment_item or {}),
        "specialist_approved_quantity": specialist_quantity,
        "supervisor_approved_quantity": supervisor_quantity,
    }
    line = _payment_line_from_measurement(payment_row)
    return {
        **dict(payment_item or {}),
        "measurement_id": int(getattr(measurement, "id", 0) or 0) if measurement is not None else None,
        "specialist_approved_quantity": _safe_round(specialist_quantity),
        "specialist_approved_at": _to_iso(getattr(measurement, "specialist_approved_at", None)) if measurement else None,
        "specialist_approved_by_user_id": (
            getattr(measurement, "specialist_approved_by_user_id", None) if measurement else None
        ),
        "supervisor_approved_quantity": _safe_round(supervisor_quantity),
        "supervisor_approved_at": _to_iso(getattr(measurement, "supervisor_approved_at", None)) if measurement else None,
        "supervisor_approved_by_user_id": (
            getattr(measurement, "supervisor_approved_by_user_id", None) if measurement else None
        ),
        "measurement_count": _safe_round(_boq_measurement_dimension_value(measurement, "measurement_count")),
        "measurement_length": _safe_round(_boq_measurement_dimension_value(measurement, "measurement_length")),
        "measurement_height": _safe_round(_boq_measurement_dimension_value(measurement, "measurement_height")),
        "measurement_width": _safe_round(_boq_measurement_dimension_value(measurement, "measurement_width")),
        "measurement_unit_weight": _safe_round(_boq_measurement_dimension_value(measurement, "measurement_unit_weight")),
        "deduction_quantity": _safe_round(_boq_measurement_dimension_value(measurement, "deduction_quantity")),
        "status_code": (
            _upper(getattr(measurement, "status_code", None))
            if measurement is not None and _upper(getattr(measurement, "status_code", None)) in BOQ_MEASUREMENT_STATUSES
            else _boq_measurement_status(specialist_quantity, supervisor_quantity)
        ),
        "verified_quantity": line.get("verified_quantity"),
        "gross_amount": line.get("gross_amount"),
        "warnings": line.get("warnings"),
    }


def _attach_payment_work_boq_items(db: Session, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    measurement_lookup = _boq_measurement_lookup(db, rows)
    attached: list[dict[str, Any]] = []
    for row in rows:
        identity = _boq_measurement_identity_from_row(row)
        active_items = _active_payment_item_summaries(row)
        boq_items: list[dict[str, Any]] = []
        for payment_item in active_items:
            item_id = _payment_item_id(payment_item.get("payment_contract_item_id"))
            measurement = measurement_lookup.get((*identity, item_id)) if identity else None
            boq_items.append(_serialize_activity_boq_item(row, payment_item, measurement))
        copied = {**row, "boq_items": boq_items, "boq_items_loaded": True}
        copied["boq_item_count"] = len(boq_items)
        copied["boq_specialist_done_count"] = len(
            [item for item in boq_items if item.get("specialist_approved_quantity") is not None]
        )
        copied["boq_supervisor_done_count"] = len(
            [item for item in boq_items if item.get("supervisor_approved_quantity") is not None]
        )
        copied["boq_verified_quantity"] = _safe_round(
            sum(float(item.get("supervisor_approved_quantity") or 0) for item in boq_items)
        )
        copied["boq_gross_amount"] = _safe_round(
            sum(float(item.get("gross_amount") or 0) for item in boq_items if item.get("gross_amount") is not None)
        )
        copied["boq_warning_count"] = sum(
            len([code for code in str(item.get("warnings") or "").split(",") if code]) for item in boq_items
        )
        attached.append(copied)
    return attached


def _activity_boq_item_summary(
    activity_row: dict[str, Any],
    payment_item: dict[str, Any],
    measurement: ProjectControlActivityBoqMeasurement | None,
) -> dict[str, Any]:
    specialist_quantity = (
        getattr(measurement, "specialist_approved_quantity", None)
        if measurement is not None
        else None
    )
    supervisor_quantity = (
        getattr(measurement, "supervisor_approved_quantity", None)
        if measurement is not None
        else None
    )
    payment_row = {
        **activity_row,
        **dict(payment_item or {}),
        "specialist_approved_quantity": specialist_quantity,
        "supervisor_approved_quantity": supervisor_quantity,
    }
    line = _payment_line_from_measurement(payment_row)
    return {
        "payment_item_code": _upper(payment_item.get("payment_item_code")),
        "specialist_approved_quantity": specialist_quantity,
        "supervisor_approved_quantity": supervisor_quantity,
        "gross_amount": line.get("gross_amount"),
        "warnings": line.get("warnings"),
    }


def _attach_payment_work_boq_summary(db: Session, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    measurement_lookup = _boq_measurement_lookup(db, rows)
    attached: list[dict[str, Any]] = []
    for row in rows:
        identity = _boq_measurement_identity_from_row(row)
        active_items = _active_payment_item_summaries(row)
        summaries: list[dict[str, Any]] = []
        for payment_item in active_items:
            item_id = _payment_item_id(payment_item.get("payment_contract_item_id"))
            measurement = measurement_lookup.get((*identity, item_id)) if identity else None
            summaries.append(_activity_boq_item_summary(row, payment_item, measurement))

        warning_codes = [
            code.strip()
            for item in summaries
            for code in str(item.get("warnings") or "").split(",")
            if code.strip()
        ]
        copied = {**row}
        copied.pop("boq_items", None)
        copied["boq_item_count"] = len(summaries)
        copied["boq_specialist_done_count"] = len(
            [item for item in summaries if item.get("specialist_approved_quantity") is not None]
        )
        copied["boq_supervisor_done_count"] = len(
            [item for item in summaries if item.get("supervisor_approved_quantity") is not None]
        )
        copied["boq_missing_supervisor_item_codes"] = [
            item.get("payment_item_code") or ""
            for item in summaries
            if item.get("supervisor_approved_quantity") is None
        ]
        copied["boq_verified_quantity"] = _safe_round(
            sum(float(item.get("supervisor_approved_quantity") or 0) for item in summaries)
        )
        copied["boq_gross_amount"] = _safe_round(
            sum(float(item.get("gross_amount") or 0) for item in summaries if item.get("gross_amount") is not None)
        )
        copied["boq_warning_count"] = len(warning_codes)
        copied["boq_warning_codes"] = warning_codes
        if summaries:
            copied["boq_items_loaded"] = False
        else:
            copied["boq_items"] = []
            copied["boq_items_loaded"] = True
        attached.append(copied)
    return attached


def _payment_work_row_without_boq_items(row: dict[str, Any]) -> dict[str, Any]:
    copied = {**row}
    copied.pop("boq_items", None)
    copied["boq_items_loaded"] = False
    return copied


def _payment_work_issue(code: str, message: str, row: dict[str, Any]) -> dict[str, Any]:
    return {
        "code": code,
        "message": message,
        "project_code": row.get("project_code"),
        "activity_code": row.get("activity_code"),
        "activity_title": row.get("activity_title"),
        "measurement_key": row.get("measurement_key"),
        "row_id": row.get("row_id"),
    }


def _payment_work_qc_warning(row: dict[str, Any]) -> dict[str, Any] | None:
    status = _upper(row.get("effective_qc_status")) or _upper(row.get("qc_status")) or "PENDING"
    if status in {"PASSED", "NA"}:
        return None
    if status == "FAILED":
        return _payment_work_issue("QC_FAILED", "QC is rejected or failed; payment work verification can continue with warning.", row)
    if status == "PENDING":
        return _payment_work_issue("QC_PENDING", "QC is pending; payment work verification can continue with warning.", row)
    return _payment_work_issue("QC_UNKNOWN", "QC status is unknown; payment work verification can continue with warning.", row)


def _payment_work_row_state(row: dict[str, Any], *, include_qc_warning: bool = True) -> dict[str, Any]:
    raw_items = row.get("boq_items")
    items = [dict(item or {}) for item in raw_items] if isinstance(raw_items, list) else []
    total_items = int(row.get("boq_item_count") or len(items) or 0)
    blockers: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    if total_items <= 0:
        blockers.append(_payment_work_issue("MISSING_BOQ", "BOQ تخصیص ندارد.", row))
    else:
        if items:
            missing_items = [
                _upper(item.get("payment_item_code")) or str(item.get("payment_contract_item_id") or "")
                for item in items
                if item.get("supervisor_approved_quantity") is None
            ]
        else:
            missing_items = [
                _upper(code)
                for code in (row.get("boq_missing_supervisor_item_codes") or [])
                if _upper(code)
            ]
            if not missing_items and int(row.get("boq_supervisor_done_count") or 0) < total_items:
                missing_items = [""]
        if missing_items:
            blockers.append(
                {
                    **_payment_work_issue(
                        "MISSING_SUPERVISOR_QUANTITY",
                        "حداقل یک BOQ فعال مقدار تاییدی سرپرست ندارد.",
                        row,
                    ),
                    "payment_item_codes": [code for code in missing_items if code],
                }
            )
    if include_qc_warning:
        qc_warning = _payment_work_qc_warning(row)
        if qc_warning:
            warnings.append(qc_warning)
    warning_codes = (
        [
            code.strip()
            for item in items
            for code in str(item.get("warnings") or "").split(",")
            if code.strip()
        ]
        if items
        else [str(code or "").strip() for code in row.get("boq_warning_codes") or [] if str(code or "").strip()]
    )
    for code in warning_codes:
        warnings.append(_payment_work_issue(code, f"Payment work warning: {code}.", row))
    measurement_status = _upper(row.get("measurement_status")) or "DRAFT"
    return {
        "blockers": blockers,
        "warnings": warnings,
        "can_verify": measurement_status != "VERIFIED" and not blockers,
        "verify_blocker_count": len(blockers),
        "warning_count": len(warnings),
    }


def _payment_work_row_matches_quick_filter(row: dict[str, Any], quick_filter: str) -> bool:
    total = int(row.get("boq_item_count") or 0)
    done = int(row.get("boq_supervisor_done_count") or 0)
    measurement_status = _upper(row.get("measurement_status")) or "DRAFT"
    if quick_filter == "no_boq":
        return total <= 0
    if quick_filter == "pending":
        return total > 0 and done < total
    if quick_filter == "supervisor_done":
        return total > 0 and done >= total
    if quick_filter == "ready":
        return row.get("can_verify") is True
    if quick_filter == "verified":
        return measurement_status == "VERIFIED"
    if quick_filter == "warning":
        return int(row.get("warning_count") or 0) > 0 or bool(row.get("warnings"))
    if quick_filter == "qc_failed":
        return (_upper(row.get("effective_qc_status")) or _upper(row.get("qc_status")) or "PENDING") == "FAILED"
    return True


def _payment_work_quick_filter_counts(rows: list[dict[str, Any]]) -> dict[str, int]:
    return {
        quick_filter: len([row for row in rows if _payment_work_row_matches_quick_filter(row, quick_filter)])
        for quick_filter in PAYMENT_WORK_QUICK_FILTERS
    }


def _payment_work_activities_summary_payload(
    rows: list[dict[str, Any]],
    *,
    source_total: int,
    quick_filter: str,
    quick_filter_counts: dict[str, int],
    include_boq_items: bool,
) -> dict[str, Any]:
    blocker_rows = [blocker for row in rows for blocker in row.get("blockers") or []]
    warning_rows = [warning for row in rows for warning in row.get("warnings") or []]
    if include_boq_items:
        boq_items = [item for row in rows for item in row.get("boq_items") or []]
        boq_item_count = len(boq_items)
        specialist_done_count = len(
            [item for item in boq_items if item.get("specialist_approved_quantity") is not None]
        )
        supervisor_done_count = len(
            [item for item in boq_items if item.get("supervisor_approved_quantity") is not None]
        )
        verified_quantity = round(sum(float(item.get("supervisor_approved_quantity") or 0) for item in boq_items), 2)
        gross_amount = round(
            sum(float(item.get("gross_amount") or 0) for item in boq_items if item.get("gross_amount") is not None),
            2,
        )
    else:
        boq_item_count = sum(int(row.get("boq_item_count") or 0) for row in rows)
        specialist_done_count = sum(int(row.get("boq_specialist_done_count") or 0) for row in rows)
        supervisor_done_count = sum(int(row.get("boq_supervisor_done_count") or 0) for row in rows)
        verified_quantity = round(sum(float(row.get("boq_verified_quantity") or 0) for row in rows), 2)
        gross_amount = round(sum(float(row.get("boq_gross_amount") or 0) for row in rows), 2)
    warning_codes = [str(item.get("code") or "").strip() for item in warning_rows if item.get("code")]
    return {
        "total": len(rows),
        "source_total": source_total,
        "boq_activity_count": len([row for row in rows if int(row.get("boq_item_count") or 0) > 0]),
        "missing_boq_activity_count": len([row for row in rows if int(row.get("boq_item_count") or 0) <= 0]),
        "boq_item_count": boq_item_count,
        "specialist_done_count": specialist_done_count,
        "supervisor_done_count": supervisor_done_count,
        "pending_boq_count": max(0, boq_item_count - supervisor_done_count),
        "verified_quantity": verified_quantity,
        "gross_amount": gross_amount,
        "warning_count": len(warning_codes),
        "blocker_count": len(blocker_rows),
        "ready_count": len([row for row in rows if row.get("can_verify") is True]),
        "missing_boq_count": len([item for item in blocker_rows if item.get("code") == "MISSING_BOQ"]),
        "missing_supervisor_quantity_count": len(
            [item for item in blocker_rows if item.get("code") == "MISSING_SUPERVISOR_QUANTITY"]
        ),
        "unit_mismatch_count": len([code for code in warning_codes if code == "UNIT_MISMATCH"]),
        "quick_filter": quick_filter,
        "quick_filter_counts": quick_filter_counts,
    }


def _payment_work_filtered_summary_fast_payload(
    db: Session,
    user: User | None,
    *,
    bi_access: PowerBiReportAccess | None = None,
    filters: dict[str, Any] | None = None,
    payment_contract_item_id: int | None = None,
    quick_filter: str,
    timing: _TimingProbe | None = None,
) -> dict[str, Any] | None:
    if payment_contract_item_id or quick_filter == "all":
        return None
    query_filters = dict(filters or {})
    if _upper(query_filters.get("qc_status")) or _upper(query_filters.get("measurement_status")):
        return None

    quick_filter_counts: dict[str, int] = {}
    for filter_name in PAYMENT_WORK_QUICK_FILTER_ORDER:
        count_payload = _payment_work_measurement_page(
            db,
            user,
            bi_access=bi_access,
            filters=query_filters,
            quick_filter=filter_name,
            page=1,
            page_size=1,
            count_only=True,
        )
        if count_payload is None:
            return None
        quick_filter_counts[filter_name] = int(
            ((count_payload.get("pagination") or {}).get("total")) or 0
        )
    if timing:
        timing.mark("fast_summary_counts")

    filtered_total = quick_filter_counts.get(quick_filter, 0)
    if filtered_total > 5000:
        return None

    filtered_payload = _payment_work_measurement_page(
        db,
        user,
        bi_access=bi_access,
        filters=query_filters,
        quick_filter=quick_filter,
        page=1,
        page_size=max(1, filtered_total),
    )
    if filtered_payload is None:
        return None
    rows = [
        {**row, "payment_contract_items": _active_payment_item_summaries(row)}
        for row in (filtered_payload.get("data") or [])
    ]
    if timing:
        timing.mark("fast_summary_rows")
    rows = _attach_payment_work_boq_summary(db, rows)
    rows = [{**row, **_payment_work_row_state(row)} for row in rows]
    rows.sort(
        key=lambda row: (
            _upper(row.get("project_code")),
            _upper(row.get("organization_name")),
            _upper(row.get("work_package")),
            _upper(row.get("activity_code")),
        )
    )
    if timing:
        timing.mark("fast_summary_state")

    summary = _payment_work_activities_summary_payload(
        rows,
        source_total=quick_filter_counts.get("all", 0),
        quick_filter=quick_filter,
        quick_filter_counts=quick_filter_counts,
        include_boq_items=False,
    )
    return {
        "ok": True,
        "summary": summary,
    }


def serialize_activity_measurement(db: Session, row: SiteLogActivityRow) -> dict[str, Any]:
    log = row.site_log
    organization = getattr(log, "organization", None)
    contract = getattr(log, "organization_contract", None)
    payment_items = [_serialize_payment_item_summary(item) for item in _activity_payment_contract_items(db, row)]
    payment_item = payment_items[0] if payment_items else _serialize_payment_item_summary(None)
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
        **payment_item,
        "payment_contract_items": payment_items,
        "activity_code": row.activity_code,
        "activity_title": row.activity_title,
        "catalog_default_quantity": _activity_catalog_default_quantity(db, row),
        "block": row.block,
        "floor": row.floor,
        "contractor_unit": row.unit,
        "contractor_today_quantity": _safe_round(row.today_quantity),
        "contractor_cumulative_quantity": _safe_round(row.cumulative_quantity),
        "supervisor_unit": state_values.get("supervisor_unit") or row.unit,
        "supervisor_today_quantity": _safe_round(state_values.get("supervisor_today_quantity")),
        "supervisor_cumulative_quantity": _safe_round(state_values.get("supervisor_cumulative_quantity")),
        "specialist_approved_quantity": _safe_round(state_values.get("specialist_approved_quantity")),
        "specialist_approved_at": _to_iso(state_values.get("specialist_approved_at")),
        "specialist_approved_by_user_id": state_values.get("specialist_approved_by_user_id"),
        "supervisor_approved_quantity": _safe_round(state_values.get("supervisor_approved_quantity")),
        "supervisor_approved_at": _to_iso(state_values.get("supervisor_approved_at")),
        "supervisor_approved_by_user_id": state_values.get("supervisor_approved_by_user_id"),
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
        "qc_match_scope": qc_context.get("qc_match_scope"),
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
        "block": row.block,
        "floor": row.floor,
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
            "specialist_approved_quantity": _safe_round(state_values.get("specialist_approved_quantity")),
            "specialist_approved_at": _to_iso(state_values.get("specialist_approved_at")),
            "specialist_approved_by_user_id": state_values.get("specialist_approved_by_user_id"),
            "supervisor_approved_quantity": _safe_round(state_values.get("supervisor_approved_quantity")),
            "supervisor_approved_at": _to_iso(state_values.get("supervisor_approved_at")),
            "supervisor_approved_by_user_id": state_values.get("supervisor_approved_by_user_id"),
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


def serialize_activity_measurement_summary_group(
    db: Session,
    rows: list[SiteLogActivityRow],
    *,
    include_qc: bool = True,
) -> dict[str, Any]:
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
    log = latest.site_log
    organization = getattr(log, "organization", None)
    contract = getattr(log, "organization_contract", None)
    state_values = _measurement_state_values(db, ordered)
    payment_items = [_serialize_payment_item_summary(item) for item in _activity_payment_contract_items(db, latest)]
    payment_item = payment_items[0] if payment_items else _serialize_payment_item_summary(None)
    measurement_key, work_package = _activity_measurement_key(db, latest)
    qc_status = _upper(state_values.get("qc_status")) or "PENDING"
    qc_payload: dict[str, Any] = {"qc_included": False}
    if include_qc:
        qc_context = _permit_qc_context(db, latest)
        if qc_context.get("qc_source") == "MANUAL":
            qc_context["effective_qc_status"] = qc_status
        qc_payload = {
            "qc_included": True,
            "qc_status": qc_status,
            "qc_source": qc_context["qc_source"],
            "effective_qc_status": qc_context["effective_qc_status"],
            "assignment_required": qc_context["assignment_required"],
            "linked_count": qc_context["linked_count"],
        }

    return {
        "row_id": int(anchor.id or 0),
        "log_id": getattr(log, "id", None),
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
        **payment_item,
        "payment_contract_items": payment_items,
        "activity_code": latest.activity_code,
        "activity_title": latest.activity_title,
        "measurement_key": measurement_key,
        "is_grouped": len(ordered) > 1 or not measurement_key.startswith("ROW:"),
        "source_row_count": len(ordered),
        "source_log_count": len({int(getattr(row.site_log, "id", 0) or 0) for row in ordered}),
        "work_package": work_package,
        "block": latest.block,
        "floor": latest.floor,
        "contractor_unit": latest.unit,
        "contractor_today_quantity": _safe_round(latest.today_quantity),
        "contractor_cumulative_quantity": _safe_round(latest.cumulative_quantity),
        "supervisor_unit": state_values.get("supervisor_unit") or latest.unit,
        "supervisor_today_quantity": _safe_round(state_values.get("supervisor_today_quantity")),
        "supervisor_cumulative_quantity": _safe_round(state_values.get("supervisor_cumulative_quantity")),
        "specialist_approved_quantity": _safe_round(state_values.get("specialist_approved_quantity")),
        "supervisor_approved_quantity": _safe_round(state_values.get("supervisor_approved_quantity")),
        "claimed_progress_pct": _safe_round(latest.claimed_progress_pct),
        "verified_progress_pct": _safe_round(state_values.get("verified_progress_pct")),
        "pms_step_code": latest.pms_step_code,
        "pms_step_title": latest.pms_step_title,
        "pms_step_weight_pct": _safe_round(latest.pms_step_weight_pct),
        "supervisor_pms_step_code": state_values.get("supervisor_pms_step_code"),
        "supervisor_pms_step_title": state_values.get("supervisor_pms_step_title"),
        "supervisor_pms_step_weight_pct": _safe_round(state_values.get("supervisor_pms_step_weight_pct")),
        **qc_payload,
        "measurement_status": _upper(state_values.get("measurement_status")) or "DRAFT",
    }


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
    user: User | None,
    *,
    bi_access: PowerBiReportAccess | None = None,
    filters: dict[str, Any] | None = None,
    page: int = 1,
    page_size: int = 50,
    include_all_rows: bool = False,
) -> dict[str, Any]:
    timing = _TimingProbe("project_control.list_activity_measurements")
    query_filters = dict(filters or {})
    post_qc_status = _upper(query_filters.pop("qc_status", None))
    post_measurement_status = _upper(query_filters.pop("measurement_status", None))
    post_work_package = _upper(query_filters.pop("work_package", None))
    query = _apply_filters(_base_query(db, user, bi_access=bi_access), query_filters)
    source_rows = query.order_by(
        SiteLog.log_date.desc(),
        SiteLog.id.desc(),
        SiteLogActivityRow.sort_order.asc(),
        SiteLogActivityRow.id.asc(),
    ).all()
    timing.mark("query_rows")
    _preload_activity_catalogs(db, source_rows)
    timing.mark("preload_catalogs")
    _preload_measurement_states(db, source_rows)
    timing.mark("preload_measurement_states")
    grouped_rows: dict[str, list[SiteLogActivityRow]] = {}
    for row in source_rows:
        group_key, _work_package = _activity_measurement_key(db, row)
        grouped_rows.setdefault(group_key, []).append(row)
    timing.mark("group_rows")
    rows = [serialize_activity_measurement_group(db, group) for group in grouped_rows.values()]
    timing.mark("serialize_groups")
    if post_work_package:
        rows = [row for row in rows if post_work_package in (_upper(row.get("work_package")) or "")]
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
    timing.mark("post_filters")
    safe_page = max(1, int(page or 1))
    safe_page_size = max(1, min(5000, int(page_size or 50)))
    total = len(rows)
    pages = max(1, (total + safe_page_size - 1) // safe_page_size)
    if include_all_rows:
        page_rows = rows
    else:
        offset = (safe_page - 1) * safe_page_size
        page_rows = rows[offset : offset + safe_page_size]
    timing.mark("paginate")
    timing.finish(
        source_rows=len(source_rows),
        grouped_rows=len(grouped_rows),
        filtered_rows=total,
        page_rows=len(page_rows),
        include_all_rows=include_all_rows,
    )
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


def _activity_group_latest(rows: list[SiteLogActivityRow]) -> SiteLogActivityRow:
    return max(
        rows,
        key=lambda item: (
            getattr(getattr(item, "site_log", None), "log_date", None) or datetime.min,
            int(getattr(getattr(item, "site_log", None), "id", 0) or 0),
            int(getattr(item, "sort_order", 0) or 0),
            int(getattr(item, "id", 0) or 0),
        ),
    )


def _payment_work_group_sort_key(item: tuple[str, str | None, list[SiteLogActivityRow]]) -> tuple[str, str, str, str]:
    _group_key, work_package, rows = item
    latest = _activity_group_latest(rows)
    log = latest.site_log
    organization = getattr(log, "organization", None)
    return (
        _upper(getattr(log, "project_code", None)),
        _upper(getattr(organization, "name", None)),
        _upper(work_package),
        _upper(getattr(latest, "activity_code", None)),
    )


def _payment_work_measurement_page(
    db: Session,
    user: User | None,
    *,
    bi_access: PowerBiReportAccess | None = None,
    filters: dict[str, Any] | None = None,
    quick_filter: str = "all",
    page: int = 1,
    page_size: int = 100,
    count_only: bool = False,
    include_qc: bool = True,
) -> dict[str, Any] | None:
    query_filters = dict(filters or {})
    post_qc_status = _upper(query_filters.pop("qc_status", None))
    post_measurement_status = _upper(query_filters.pop("measurement_status", None))
    post_work_package = _upper(query_filters.pop("work_package", None))
    if post_qc_status or post_measurement_status:
        return None
    if quick_filter not in {"all", "no_boq", "pending", "supervisor_done", "ready", "verified", "warning", "qc_failed"}:
        return None
    effective_include_qc = include_qc or quick_filter in PAYMENT_WORK_QC_REQUIRED_FILTERS
    timing = _TimingProbe("project_control.payment_work_measurement_page").watch_sql(db)
    safe_page = max(1, int(page or 1))
    safe_page_size = max(1, min(5000, int(page_size or 100)))
    catalog_join = and_(
        SiteLogActivityCatalog.project_code == SiteLog.project_code,
        SiteLogActivityCatalog.activity_code == SiteLogActivityRow.activity_code,
    )
    work_package_text = func.trim(func.coalesce(SiteLogActivityCatalog.work_package, literal("")))
    activity_code_text = func.trim(func.coalesce(SiteLogActivityRow.activity_code, literal("")))
    has_catalog_key = and_(work_package_text != "", activity_code_text != "")
    work_package_upper = func.upper(work_package_text)
    activity_code_upper = func.upper(activity_code_text)
    project_code_upper = func.upper(func.coalesce(SiteLog.project_code, literal("")))
    group_key_expr = case(
        (
            has_catalog_key,
            literal("WP:") + work_package_upper + literal("|ACT:") + activity_code_upper,
        ),
        else_=literal("ROW:") + cast(SiteLogActivityRow.id, String),
    )
    work_package_expr = case((has_catalog_key, work_package_upper), else_=None)
    discipline_text = func.trim(func.coalesce(SiteLog.discipline_code, literal("")))
    discipline_scope_expr = case(
        (discipline_text != "", func.upper(discipline_text)),
        else_=literal(NO_DISCIPLINE_SCOPE),
    )
    def measurement_state_discipline(column: Any) -> Any:
        text = func.trim(func.coalesce(column, literal("")))
        return case((text != "", func.upper(text)), else_=literal(NO_DISCIPLINE_SCOPE))
    verified_source_predicates: list[Any] | None = None
    if quick_filter == "verified":
        fast_keys = _verified_measurement_fast_keys(db, query_filters)
        if fast_keys is not None:
            verified_row_ids, verified_catalog_keys = fast_keys
            verified_source_predicates = []
            if verified_row_ids:
                verified_source_predicates.append(SiteLogActivityRow.id.in_(verified_row_ids))
            if verified_catalog_keys:
                verified_source_predicates.append(
                    tuple_(project_code_upper, discipline_scope_expr, work_package_upper, activity_code_upper).in_(
                        verified_catalog_keys
                    )
                )

    group_query = (
        _apply_filters(_base_query(db, user, bi_access=bi_access, eager=False), query_filters)
        .outerjoin(SiteLogActivityCatalog, catalog_join)
        .outerjoin(Organization, Organization.id == SiteLog.organization_id)
    )
    warning_having_parts: list[Any] = []
    measurement_state = None
    if quick_filter in {"warning", "qc_failed"}:
        measurement_state = aliased(ProjectControlActivityMeasurementState)
        assignment_work_package = func.upper(
            func.trim(func.coalesce(PermitQcTemplateAssignment.work_package, literal("")))
        )
        assignment_counts = (
            db.query(
                PermitQcTemplateAssignment.project_code.label("project_code"),
                assignment_work_package.label("work_package"),
                func.count(func.distinct(PermitQcTemplateAssignment.id)).label("active_assignment_count"),
            )
            .join(PermitQcTemplate, PermitQcTemplate.id == PermitQcTemplateAssignment.template_id)
            .filter(
                PermitQcTemplateAssignment.is_active.is_(True),
                PermitQcTemplate.is_active.is_(True),
                assignment_work_package != "",
            )
            .group_by(PermitQcTemplateAssignment.project_code, assignment_work_package)
            .subquery()
        )
        permit_work_package = func.upper(func.trim(func.coalesce(PermitQcPermit.work_package, literal(""))))
        permit_status = func.upper(func.coalesce(PermitQcPermit.status_code, literal("")))
        station_status = func.upper(func.coalesce(PermitQcPermitStation.status_code, literal("")))
        permit_counts = (
            db.query(
                PermitQcPermit.project_code.label("project_code"),
                permit_work_package.label("work_package"),
                func.count(func.distinct(PermitQcPermit.id)).label("permit_count"),
                func.count(
                    func.distinct(
                        case(
                            (
                                or_(permit_status == "REJECTED", station_status == "REJECTED"),
                                PermitQcPermit.id,
                            )
                        )
                    )
                ).label("permit_failed_count"),
                func.count(
                    func.distinct(case(((permit_status != "APPROVED"), PermitQcPermit.id)))
                ).label("permit_not_approved_count"),
                func.count(
                    func.distinct(
                        case(
                            (
                                and_(PermitQcPermitStation.is_required.is_(True), station_status != "APPROVED"),
                                PermitQcPermitStation.id,
                            )
                        )
                    )
                ).label("required_station_not_approved_count"),
            )
            .outerjoin(PermitQcPermitStation, PermitQcPermitStation.permit_id == PermitQcPermit.id)
            .filter(
                permit_work_package != "",
                ~permit_status.in_(IGNORED_PERMIT_QC_STATUSES),
            )
            .group_by(PermitQcPermit.project_code, permit_work_package)
            .subquery()
        )
        group_query = (
            group_query.outerjoin(
                measurement_state,
                and_(
                    measurement_state.project_code == SiteLog.project_code,
                    measurement_state_discipline(measurement_state.discipline_code) == discipline_scope_expr,
                    measurement_state.measurement_key == group_key_expr,
                ),
            )
            .outerjoin(
                assignment_counts,
                and_(
                    has_catalog_key,
                    assignment_counts.c.project_code == SiteLog.project_code,
                    assignment_counts.c.work_package == work_package_upper,
                ),
            )
            .outerjoin(
                permit_counts,
                and_(
                    has_catalog_key,
                    permit_counts.c.project_code == SiteLog.project_code,
                    permit_counts.c.work_package == work_package_upper,
                )
            )
        )
        active_assignment_count = func.max(
            func.coalesce(assignment_counts.c.active_assignment_count, literal(0))
        )
        permit_count = func.max(func.coalesce(permit_counts.c.permit_count, literal(0)))
        permit_failed_count = func.max(
            func.coalesce(permit_counts.c.permit_failed_count, literal(0))
        )
        permit_not_approved_count = func.max(
            func.coalesce(permit_counts.c.permit_not_approved_count, literal(0))
        )
        required_station_not_approved_count = func.max(
            func.coalesce(permit_counts.c.required_station_not_approved_count, literal(0))
        )
        manual_qc_status = func.upper(
            func.coalesce(measurement_state.qc_status, SiteLogActivityRow.qc_status, literal("PENDING"))
        )
        manual_qc_warning_count = func.count(
            func.distinct(
                case(
                    (
                        ~manual_qc_status.in_(("PASSED", "NA")),
                        SiteLogActivityRow.id,
                    )
                )
            )
        )
        if quick_filter == "qc_failed":
            manual_qc_failed_count = func.count(
                func.distinct(
                    case(
                        (
                            manual_qc_status == "FAILED",
                            SiteLogActivityRow.id,
                        )
                    )
                )
            )
            group_query = group_query.having(
                or_(
                    and_(active_assignment_count == 0, permit_count == 0, manual_qc_failed_count > 0),
                    permit_failed_count > 0,
                )
            )
        else:
            warning_having_parts.extend(
                [
                    and_(active_assignment_count == 0, permit_count == 0, manual_qc_warning_count > 0),
                    or_(
                        and_(active_assignment_count > 0, permit_count == 0),
                        permit_failed_count > 0,
                        permit_not_approved_count > 0,
                        required_station_not_approved_count > 0,
                    ),
                ]
            )
    if quick_filter in {"no_boq", "pending", "supervisor_done", "ready", "warning"}:
        legacy_payment_item = aliased(PaymentContractItem)
        linked_payment_item_link = aliased(SiteLogActivityPaymentItem)
        linked_payment_item = aliased(PaymentContractItem)
        legacy_boq_measurement = aliased(ProjectControlActivityBoqMeasurement)
        linked_boq_measurement = aliased(ProjectControlActivityBoqMeasurement)
        group_query = (
            group_query.outerjoin(
                legacy_payment_item,
                and_(
                    legacy_payment_item.id == SiteLogActivityCatalog.payment_contract_item_id,
                    legacy_payment_item.is_active.is_(True),
                ),
            )
            .outerjoin(
                linked_payment_item_link,
                linked_payment_item_link.activity_catalog_id == SiteLogActivityCatalog.id,
            )
            .outerjoin(
                linked_payment_item,
                and_(
                    linked_payment_item.id == linked_payment_item_link.payment_contract_item_id,
                    linked_payment_item.is_active.is_(True),
                ),
            )
            .outerjoin(
                legacy_boq_measurement,
                and_(
                    legacy_boq_measurement.project_code == SiteLog.project_code,
                    measurement_state_discipline(legacy_boq_measurement.discipline_code) == discipline_scope_expr,
                    legacy_boq_measurement.measurement_key == group_key_expr,
                    legacy_boq_measurement.payment_contract_item_id == legacy_payment_item.id,
                ),
            )
            .outerjoin(
                linked_boq_measurement,
                and_(
                    linked_boq_measurement.project_code == SiteLog.project_code,
                    measurement_state_discipline(linked_boq_measurement.discipline_code) == discipline_scope_expr,
                    linked_boq_measurement.measurement_key == group_key_expr,
                    linked_boq_measurement.payment_contract_item_id == linked_payment_item.id,
                ),
            )
        )
        linked_boq_count = func.count(func.distinct(linked_payment_item.id))
        legacy_boq_count = func.count(func.distinct(legacy_payment_item.id))
        active_boq_count = case(
            (linked_boq_count > 0, linked_boq_count),
            else_=legacy_boq_count,
        )
        linked_supervisor_done_count = func.count(
            func.distinct(
                case(
                    (
                        linked_boq_measurement.supervisor_approved_quantity.is_not(None),
                        linked_payment_item.id,
                    )
                )
            )
        )
        legacy_supervisor_done_count = func.count(
            func.distinct(
                case(
                    (
                        legacy_boq_measurement.supervisor_approved_quantity.is_not(None),
                        legacy_payment_item.id,
                    )
                )
            )
        )
        supervisor_done_count = case(
            (linked_boq_count > 0, linked_supervisor_done_count),
            else_=legacy_supervisor_done_count,
        )
        if quick_filter == "no_boq":
            group_query = group_query.having(active_boq_count == 0)
        elif quick_filter == "pending":
            group_query = group_query.having(and_(active_boq_count > 0, supervisor_done_count < active_boq_count))
        elif quick_filter == "supervisor_done":
            group_query = group_query.having(and_(active_boq_count > 0, supervisor_done_count >= active_boq_count))
        elif quick_filter == "ready":
            if measurement_state is None:
                measurement_state = aliased(ProjectControlActivityMeasurementState)
                group_query = group_query.outerjoin(
                    measurement_state,
                    and_(
                        measurement_state.project_code == SiteLog.project_code,
                        measurement_state_discipline(measurement_state.discipline_code) == discipline_scope_expr,
                        measurement_state.measurement_key == group_key_expr,
                    ),
                )
            measurement_status_expr = func.upper(
                func.coalesce(measurement_state.measurement_status, literal("DRAFT"))
            )
            group_query = group_query.having(
                and_(
                    active_boq_count > 0,
                    supervisor_done_count >= active_boq_count,
                    func.max(measurement_status_expr) != "VERIFIED",
                )
            )
        elif quick_filter == "warning":
            assert measurement_state is not None
            linked_missing_rate_count = func.count(
                func.distinct(case((linked_payment_item.unit_rate.is_(None), linked_payment_item.id)))
            )
            legacy_missing_rate_count = func.count(
                func.distinct(case((legacy_payment_item.unit_rate.is_(None), legacy_payment_item.id)))
            )
            missing_rate_count = case(
                (linked_boq_count > 0, linked_missing_rate_count),
                else_=legacy_missing_rate_count,
            )
            warning_having_parts.extend(
                [
                    and_(active_boq_count > 0, supervisor_done_count < active_boq_count),
                    missing_rate_count > 0,
                ]
            )
            group_query = group_query.having(or_(*warning_having_parts))
    if quick_filter == "verified":
        if verified_source_predicates is not None:
            group_query = group_query.filter(
                or_(*verified_source_predicates) if verified_source_predicates else literal(False)
            )
        else:
            measurement_state = aliased(ProjectControlActivityMeasurementState)
            group_query = group_query.join(
                measurement_state,
                and_(
                    measurement_state.project_code == SiteLog.project_code,
                    measurement_state_discipline(measurement_state.discipline_code) == discipline_scope_expr,
                    measurement_state.measurement_key == group_key_expr,
                ),
            ).filter(func.upper(func.coalesce(measurement_state.measurement_status, literal(""))) == "VERIFIED")
    if post_work_package:
        group_query = group_query.filter(work_package_upper.like(f"%{post_work_package}%"))
    offset = (safe_page - 1) * safe_page_size
    if count_only and quick_filter in {"all", "verified"}:
        total = int(
            group_query.with_entities(func.count(func.distinct(group_key_expr))).order_by(None).scalar()
            or 0
        )
        pages = max(1, (total + safe_page_size - 1) // safe_page_size)
        payload = {
            "ok": True,
            "summary": {},
            "data": [],
            "pagination": {
                "page": safe_page,
                "page_size": safe_page_size,
                "total": total,
                "pages": pages,
                "has_prev": safe_page > 1,
                "has_next": safe_page < pages,
            },
        }
        timing.mark("count_distinct_groups")
        timing.finish(
            source_rows=0,
            grouped_rows=total,
            page_rows=0,
            row_count=0,
            page_size=safe_page_size,
            page_group_keys=0,
            quick_filter=quick_filter,
            include_summary=False,
            include_boq_items=False,
            include_qc=effective_include_qc,
            count_only=True,
            response_bytes=timing.response_bytes(payload),
        )
        return payload
    grouped_subquery = (
        group_query.with_entities(
            group_key_expr.label("group_key"),
            work_package_expr.label("work_package"),
            func.min(func.upper(func.coalesce(SiteLog.project_code, literal("")))).label("sort_project"),
            func.min(func.upper(func.coalesce(Organization.name, literal("")))).label("sort_organization"),
            func.min(work_package_upper).label("sort_work_package"),
            func.min(activity_code_upper).label("sort_activity"),
            func.count(SiteLogActivityRow.id).label("source_count"),
        )
        .group_by(group_key_expr, work_package_expr)
        .subquery()
    )
    if count_only:
        total = int(db.query(func.count()).select_from(grouped_subquery).scalar() or 0)
        pages = max(1, (total + safe_page_size - 1) // safe_page_size)
        payload = {
            "ok": True,
            "summary": {},
            "data": [],
            "pagination": {
                "page": safe_page,
                "page_size": safe_page_size,
                "total": total,
                "pages": pages,
                "has_prev": safe_page > 1,
                "has_next": safe_page < pages,
            },
        }
        timing.mark("count_grouped_rows")
        timing.finish(
            source_rows=0,
            grouped_rows=total,
            page_rows=0,
            row_count=0,
            page_size=safe_page_size,
            page_group_keys=0,
            quick_filter=quick_filter,
            include_summary=False,
            include_boq_items=False,
            include_qc=effective_include_qc,
            count_only=True,
            response_bytes=timing.response_bytes(payload),
        )
        return payload
    page_group_rows = (
        db.query(
            grouped_subquery.c.group_key,
            grouped_subquery.c.work_package,
            func.count().over().label("total_count"),
        )
        .order_by(
            grouped_subquery.c.sort_project.asc(),
            grouped_subquery.c.sort_organization.asc(),
            grouped_subquery.c.sort_work_package.asc(),
            grouped_subquery.c.sort_activity.asc(),
            grouped_subquery.c.group_key.asc(),
        )
        .offset(offset)
        .limit(safe_page_size)
        .all()
    )
    total = (
        int(getattr(page_group_rows[0], "total_count", 0) or 0)
        if page_group_rows
        else int(db.query(func.count()).select_from(grouped_subquery).scalar() or 0)
    )
    pages = max(1, (total + safe_page_size - 1) // safe_page_size)
    page_group_keys = [str(row.group_key or "") for row in page_group_rows if row.group_key]
    page_group_key_order = {group_key: index for index, group_key in enumerate(page_group_keys)}
    timing.mark("query_page_group_keys")

    source_rows: list[SiteLogActivityRow] = []
    if page_group_keys:
        query = (
            _apply_filters(_base_query(db, user, bi_access=bi_access), query_filters)
            .outerjoin(SiteLogActivityCatalog, catalog_join)
        )
        if post_work_package:
            query = query.filter(work_package_upper.like(f"%{post_work_package}%"))
        source_rows = query.filter(group_key_expr.in_(page_group_keys)).order_by(
            SiteLog.log_date.desc(),
            SiteLog.id.desc(),
            SiteLogActivityRow.sort_order.asc(),
            SiteLogActivityRow.id.asc(),
        ).all()
    timing.mark("query_page_rows")
    _preload_activity_catalogs(db, source_rows)
    timing.mark("preload_catalogs")
    if effective_include_qc:
        _preload_permit_qc_contexts(db, source_rows)
        timing.mark("preload_permit_qc")

    grouped_rows: dict[str, tuple[str | None, list[SiteLogActivityRow]]] = {}
    for row in source_rows:
        group_key, work_package = _activity_measurement_key(db, row)
        if post_work_package and post_work_package not in (_upper(work_package) or ""):
            continue
        if group_key not in grouped_rows:
            grouped_rows[group_key] = (work_package, [])
        grouped_rows[group_key][1].append(row)
    timing.mark("group_rows")

    grouped_items = [
        (group_key, work_package, rows)
        for group_key, (work_package, rows) in grouped_rows.items()
        if rows
    ]
    grouped_items.sort(key=lambda item: page_group_key_order.get(item[0], len(page_group_key_order)))
    page_groups = grouped_items
    timing.mark("order_page_groups")
    page_source_rows = [row for _key, _work_package, group_rows in page_groups for row in group_rows]
    _preload_measurement_states(db, page_source_rows)
    timing.mark("preload_page_measurement_states")
    rows = [
        serialize_activity_measurement_summary_group(db, group_rows, include_qc=effective_include_qc)
        for _key, _work_package, group_rows in page_groups
    ]
    timing.mark("serialize_page_groups")
    payload = {
        "ok": True,
        "summary": {},
        "columns": [{"key": key, "label": label} for key, label in WIDE_COLUMNS],
        "data": rows,
        "pagination": {
            "page": safe_page,
            "page_size": safe_page_size,
            "total": total,
            "pages": pages,
            "has_prev": safe_page > 1,
            "has_next": safe_page < pages,
        },
    }
    timing.finish(
        source_rows=len(source_rows),
        grouped_rows=total,
        page_rows=len(rows),
        row_count=len(rows),
        page_size=safe_page_size,
        page_group_keys=len(page_group_keys),
        quick_filter=quick_filter,
        include_summary=False,
        include_boq_items=False,
        include_qc=effective_include_qc,
        response_bytes=timing.response_bytes(payload),
    )
    return payload


def _payment_work_summary_measurements(
    db: Session,
    user: User | None,
    *,
    bi_access: PowerBiReportAccess | None = None,
    filters: dict[str, Any] | None = None,
    timing: _TimingProbe | None = None,
    include_qc: bool = True,
) -> list[dict[str, Any]]:
    query_filters = dict(filters or {})
    post_qc_status = _upper(query_filters.pop("qc_status", None))
    post_measurement_status = _upper(query_filters.pop("measurement_status", None))
    post_work_package = _upper(query_filters.pop("work_package", None))
    effective_include_qc = include_qc or bool(post_qc_status)
    query = _apply_filters(_base_query(db, user, bi_access=bi_access), query_filters)
    source_rows = query.order_by(
        SiteLog.log_date.desc(),
        SiteLog.id.desc(),
        SiteLogActivityRow.sort_order.asc(),
        SiteLogActivityRow.id.asc(),
    ).all()
    if timing:
        timing.mark("query_rows")
    _preload_activity_catalogs(db, source_rows)
    if timing:
        timing.mark("preload_catalogs")
    if effective_include_qc:
        _preload_permit_qc_contexts(db, source_rows)
        if timing:
            timing.mark("preload_permit_qc")
    _preload_measurement_states(db, source_rows)
    if timing:
        timing.mark("preload_measurement_states")

    grouped_rows: dict[str, list[SiteLogActivityRow]] = {}
    for row in source_rows:
        group_key, _work_package = _activity_measurement_key(db, row)
        grouped_rows.setdefault(group_key, []).append(row)
    if timing:
        timing.mark("group_rows")

    rows = [
        serialize_activity_measurement_summary_group(db, group, include_qc=effective_include_qc)
        for group in grouped_rows.values()
    ]
    if timing:
        timing.mark("serialize_summary_groups")
    if post_work_package:
        rows = [row for row in rows if post_work_package in (_upper(row.get("work_package")) or "")]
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
    if timing:
        timing.mark("post_filters")
    return rows


def _payment_warning(code: str, message: str, row: dict[str, Any]) -> dict[str, Any]:
    return {
        "code": code,
        "message": message,
        "project_code": row.get("project_code"),
        "organization_contract_id": row.get("organization_contract_id"),
        "contract_number": row.get("contract_number"),
        "activity_code": row.get("activity_code"),
        "activity_title": row.get("activity_title"),
        "payment_contract_item_id": row.get("payment_contract_item_id"),
        "payment_item_code": row.get("payment_item_code"),
    }


def _payment_line_from_measurement(row: dict[str, Any]) -> dict[str, Any]:
    quantity = _safe_round(row.get("supervisor_approved_quantity"))
    rate = _safe_round(row.get("payment_unit_rate"))
    gross_amount = round(float(quantity) * float(rate), 2) if quantity is not None and rate is not None else None
    line_warnings: list[str] = []
    if rate is None:
        line_warnings.append("MISSING_RATE")
    if quantity is None:
        line_warnings.append("MISSING_VERIFIED_QUANTITY")
    return {
        "row_id": row.get("row_id"),
        "measurement_key": row.get("measurement_key"),
        "project_code": row.get("project_code"),
        "discipline_code": row.get("discipline_code"),
        "organization_id": row.get("organization_id"),
        "organization_name": row.get("organization_name"),
        "organization_contract_id": row.get("organization_contract_id"),
        "contract_number": row.get("contract_number"),
        "contract_subject": row.get("contract_subject"),
        "activity_code": row.get("activity_code"),
        "activity_title": row.get("activity_title"),
        "payment_contract_item_id": row.get("payment_contract_item_id"),
        "payment_item_code": row.get("payment_item_code"),
        "payment_item_title": row.get("payment_item_title"),
        "payment_unit": row.get("payment_unit"),
        "supervisor_unit": row.get("supervisor_unit"),
        "contract_quantity": _safe_round(row.get("payment_contract_quantity")),
        "verified_quantity": quantity,
        "unit_rate": rate,
        "gross_amount": gross_amount,
        "measurement_status": row.get("measurement_status"),
        "warnings": ",".join(line_warnings),
        "source_log_count": row.get("source_log_count"),
        "source_reports": row.get("source_reports") or [],
    }


def _payment_item_group_key(line: dict[str, Any]) -> tuple[str, int, int]:
    return (
        _upper(line.get("project_code")),
        int(line.get("organization_contract_id") or 0),
        int(line.get("payment_contract_item_id") or 0),
    )


def _payment_warning_matches_group(warning: dict[str, Any], key: tuple[str, int, int]) -> bool:
    project_code, contract_id, item_id = key
    if _upper(warning.get("project_code")) != project_code:
        return False
    warning_item_id = int(warning.get("payment_contract_item_id") or 0)
    if warning_item_id != item_id:
        return False
    warning_contract_id = int(warning.get("organization_contract_id") or 0)
    return not contract_id or not warning_contract_id or warning_contract_id == contract_id


def _payment_warnings_by_group(warnings: list[dict[str, Any]]) -> dict[tuple[str, int], list[dict[str, Any]]]:
    indexed: dict[tuple[str, int], list[dict[str, Any]]] = {}
    for warning in warnings:
        item_id = int(warning.get("payment_contract_item_id") or 0)
        if item_id <= 0:
            continue
        indexed.setdefault((_upper(warning.get("project_code")), item_id), []).append(warning)
    return indexed


def _payment_work_item_rows(
    lines: list[dict[str, Any]],
    warnings: list[dict[str, Any]],
    seed_items: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    grouped: dict[tuple[str, int, int], dict[str, Any]] = {}
    warnings_by_group = _payment_warnings_by_group(warnings)
    for item in seed_items or []:
        key = _payment_item_group_key(item)
        if key[2] <= 0 or key in grouped:
            continue
        grouped[key] = {
            "project_code": item.get("project_code"),
            "discipline_code": item.get("discipline_code"),
            "organization_id": item.get("organization_id"),
            "organization_name": item.get("organization_name"),
            "organization_contract_id": item.get("organization_contract_id"),
            "contract_number": item.get("contract_number"),
            "contract_subject": item.get("contract_subject"),
            "payment_contract_item_id": item.get("payment_contract_item_id"),
            "payment_item_code": item.get("payment_item_code"),
            "payment_item_title": item.get("payment_item_title"),
            "payment_unit": item.get("payment_unit"),
            "contract_quantity": _safe_round(item.get("contract_quantity")),
            "verified_quantity": 0.0,
            "unit_rate": _safe_round(item.get("unit_rate")),
            "gross_amount": 0.0,
            "activity_count": 0,
            "source_log_count": 0,
            "_activity_keys": set(),
            "_source_log_keys": set(),
        }
    for line in lines:
        key = _payment_item_group_key(line)
        if key[2] <= 0:
            continue
        row = grouped.get(key)
        if row is None:
            row = {
                "project_code": line.get("project_code"),
                "discipline_code": line.get("discipline_code"),
                "organization_id": line.get("organization_id"),
                "organization_name": line.get("organization_name"),
                "organization_contract_id": line.get("organization_contract_id"),
                "contract_number": line.get("contract_number"),
                "contract_subject": line.get("contract_subject"),
                "payment_contract_item_id": line.get("payment_contract_item_id"),
                "payment_item_code": line.get("payment_item_code"),
                "payment_item_title": line.get("payment_item_title"),
                "payment_unit": line.get("payment_unit"),
                "contract_quantity": _safe_round(line.get("contract_quantity")),
                "verified_quantity": 0.0,
                "unit_rate": _safe_round(line.get("unit_rate")),
                "gross_amount": 0.0,
                "activity_count": 0,
                "source_log_count": 0,
                "_activity_keys": set(),
                "_source_log_keys": set(),
            }
            grouped[key] = row
        row["verified_quantity"] = round(float(row.get("verified_quantity") or 0) + float(line.get("verified_quantity") or 0), 2)
        if line.get("gross_amount") is not None:
            row["gross_amount"] = round(float(row.get("gross_amount") or 0) + float(line.get("gross_amount") or 0), 2)
        activity_key = str(line.get("measurement_key") or line.get("row_id") or "").strip()
        if activity_key:
            row["_activity_keys"].add(activity_key)
        source_reports = line.get("source_reports") if isinstance(line.get("source_reports"), list) else []
        if source_reports:
            for source in source_reports:
                if isinstance(source, dict):
                    source_key = str(source.get("log_id") or source.get("log_no") or "").strip()
                    if source_key:
                        row["_source_log_keys"].add(source_key)
        else:
            fallback_count = int(line.get("source_log_count") or 0)
            for index in range(max(0, fallback_count)):
                row["_source_log_keys"].add(f"{activity_key}:{index}")

    out: list[dict[str, Any]] = []
    for key, row in grouped.items():
        contract_quantity = _safe_round(row.get("contract_quantity"))
        verified_quantity = _safe_round(row.get("verified_quantity")) or 0.0
        remaining_quantity = (
            round(float(contract_quantity) - float(verified_quantity), 2)
            if contract_quantity is not None
            else None
        )
        progress_pct = (
            round((float(verified_quantity) / float(contract_quantity)) * 100, 2)
            if contract_quantity not in (None, 0)
            else None
        )
        unit_rate = _safe_round(row.get("unit_rate"))
        contract_amount = (
            round(float(contract_quantity) * float(unit_rate), 2)
            if contract_quantity is not None and unit_rate is not None
            else None
        )
        warning_codes = [
            str(warning.get("code") or "").strip()
            for warning in warnings_by_group.get((key[0], key[2]), [])
            if _payment_warning_matches_group(warning, key) and str(warning.get("code") or "").strip()
        ]
        unique_warning_codes = list(dict.fromkeys(warning_codes))
        activity_keys = row.pop("_activity_keys", set())
        source_log_keys = row.pop("_source_log_keys", set())
        row.update(
            {
                "contract_quantity": contract_quantity,
                "verified_quantity": verified_quantity,
                "remaining_quantity": remaining_quantity,
                "progress_pct": progress_pct,
                "unit_rate": unit_rate,
                "contract_amount": contract_amount,
                "gross_amount": _safe_round(row.get("gross_amount")),
                "activity_count": len(activity_keys),
                "source_log_count": len(source_log_keys) or int(row.get("source_log_count") or 0),
                "warning_count": len(unique_warning_codes),
                "warnings": ",".join(unique_warning_codes),
            }
        )
        out.append(row)
    return sorted(
        out,
        key=lambda row: (
            _upper(row.get("project_code")),
            _upper(row.get("contract_number")),
            _upper(row.get("payment_item_code")),
        ),
    )


def _payment_item_seed_from_model(item: PaymentContractItem) -> dict[str, Any]:
    org = getattr(item, "organization", None)
    contract = getattr(item, "organization_contract", None)
    return {
        "project_code": _upper(getattr(item, "project_code", None)),
        "discipline_code": None,
        "organization_id": getattr(item, "organization_id", None),
        "organization_name": _norm(getattr(org, "name", None)) or None,
        "organization_contract_id": getattr(item, "organization_contract_id", None),
        "contract_number": _norm(getattr(contract, "contract_number", None)) or None,
        "contract_subject": _norm(getattr(contract, "subject", None)) or None,
        "payment_contract_item_id": int(getattr(item, "id", 0) or 0),
        "payment_item_code": _upper(getattr(item, "item_code", None)),
        "payment_item_title": _norm(getattr(item, "title", None)) or None,
        "payment_unit": _norm(getattr(item, "unit", None)) or None,
        "contract_quantity": _safe_round(getattr(item, "contract_quantity", None)),
        "unit_rate": _safe_round(getattr(item, "unit_rate", None)),
    }


def _payment_item_seed_from_source(row: dict[str, Any], item: dict[str, Any]) -> dict[str, Any]:
    return {
        "project_code": row.get("project_code"),
        "discipline_code": row.get("discipline_code"),
        "organization_id": row.get("organization_id"),
        "organization_name": row.get("organization_name"),
        "organization_contract_id": row.get("organization_contract_id"),
        "contract_number": row.get("contract_number"),
        "contract_subject": row.get("contract_subject"),
        "payment_contract_item_id": item.get("payment_contract_item_id"),
        "payment_item_code": item.get("payment_item_code"),
        "payment_item_title": item.get("payment_item_title"),
        "payment_unit": item.get("payment_unit"),
        "contract_quantity": item.get("payment_contract_quantity"),
        "unit_rate": item.get("payment_unit_rate"),
    }


def _payment_contract_item_seed_rows(
    db: Session,
    user: User | None,
    *,
    bi_access: PowerBiReportAccess | None,
    filters: dict[str, Any],
    source_rows: list[dict[str, Any]],
    payment_contract_item_id: int | None,
) -> list[dict[str, Any]]:
    seeds: dict[tuple[str, int, int], dict[str, Any]] = {}
    for row in source_rows:
        row_items = [dict(item or {}) for item in row.get("payment_contract_items") or []]
        if not row_items and row.get("payment_contract_item_id"):
            row_items = [
                {
                    "payment_contract_item_id": row.get("payment_contract_item_id"),
                    "payment_item_code": row.get("payment_item_code"),
                    "payment_item_title": row.get("payment_item_title"),
                    "payment_unit": row.get("payment_unit"),
                    "payment_unit_rate": row.get("payment_unit_rate"),
                    "payment_contract_quantity": row.get("payment_contract_quantity"),
                    "payment_item_is_active": row.get("payment_item_is_active"),
                }
            ]
        for item in row_items:
            item_id = _payment_item_id(item.get("payment_contract_item_id"))
            if payment_contract_item_id and item_id != payment_contract_item_id:
                continue
            if item.get("payment_item_is_active") is False:
                continue
            seed = _payment_item_seed_from_source(row, item)
            key = _payment_item_group_key(seed)
            if key[2] > 0:
                seeds.setdefault(key, seed)

    source_scoped = any(
        filters.get(key)
        for key in (
            "activity_code",
            "work_package",
            "pms_template_code",
            "qc_status",
            "measurement_status",
            "date_from",
            "date_to",
        )
    )
    if source_scoped:
        return list(seeds.values())

    query = (
        db.query(PaymentContractItem)
        .options(
            joinedload(PaymentContractItem.organization),
            joinedload(PaymentContractItem.organization_contract),
        )
        .filter(PaymentContractItem.is_active == True)
    )
    if user is not None:
        query = apply_scope_query_filters(
            query,
            db,
            user,
            project_column=PaymentContractItem.project_code,
        )
        query = apply_organization_query_filters(query, db, user, organization_column=PaymentContractItem.organization_id)
    elif bi_access is not None and bi_access.allowed_project_codes:
        query = query.filter(PaymentContractItem.project_code.in_(bi_access.allowed_project_codes))

    project_code = _upper(filters.get("project_code"))
    if project_code:
        query = query.filter(PaymentContractItem.project_code == project_code)
    organization_ids = _organization_filter_ids(filters)
    if organization_ids:
        query = query.filter(PaymentContractItem.organization_id.in_(organization_ids))
    organization_contract_id = int(filters.get("organization_contract_id") or 0)
    if organization_contract_id:
        query = query.filter(PaymentContractItem.organization_contract_id == organization_contract_id)
    if payment_contract_item_id:
        query = query.filter(PaymentContractItem.id == payment_contract_item_id)

    joined_org = False
    organization_name = _norm(filters.get("organization_name"))
    if organization_name:
        query = query.outerjoin(Organization, PaymentContractItem.organization_id == Organization.id)
        joined_org = True
        query = query.filter(Organization.name.ilike(f"%{organization_name}%"))

    search = _norm(filters.get("search"))
    if search:
        if not joined_org:
            query = query.outerjoin(Organization, PaymentContractItem.organization_id == Organization.id)
        query = query.outerjoin(
            OrganizationContract,
            PaymentContractItem.organization_contract_id == OrganizationContract.id,
        )
        like = f"%{search}%"
        query = query.filter(
            or_(
                PaymentContractItem.project_code.ilike(like),
                PaymentContractItem.item_code.ilike(like),
                PaymentContractItem.title.ilike(like),
                PaymentContractItem.description.ilike(like),
                PaymentContractItem.unit.ilike(like),
                Organization.name.ilike(like),
                OrganizationContract.contract_number.ilike(like),
                OrganizationContract.subject.ilike(like),
            )
        )

    for item in query.order_by(
        PaymentContractItem.project_code.asc(),
        PaymentContractItem.organization_contract_id.asc(),
        PaymentContractItem.sort_order.asc(),
        PaymentContractItem.item_code.asc(),
        PaymentContractItem.id.asc(),
    ).all():
        seed = _payment_item_seed_from_model(item)
        key = _payment_item_group_key(seed)
        if key[2] > 0:
            seeds.setdefault(key, seed)
    return list(seeds.values())


def _payment_work_boq_item_fast_path_supported(filters: dict[str, Any]) -> bool:
    source_scoped_keys = (
        "activity_code",
        "work_package",
        "pms_template_code",
        "qc_status",
        "measurement_status",
        "date_from",
        "date_to",
        "log_date_from",
        "log_date_to",
        "search",
        "organization_name",
    )
    return not any(filters.get(key) for key in source_scoped_keys)


def _payment_item_scope_query(
    query,
    db: Session,
    user: User | None,
    *,
    bi_access: PowerBiReportAccess | None,
    filters: dict[str, Any],
    payment_contract_item_id: int | None,
):
    if user is not None:
        query = apply_scope_query_filters(
            query,
            db,
            user,
            project_column=PaymentContractItem.project_code,
        )
        query = apply_organization_query_filters(query, db, user, organization_column=PaymentContractItem.organization_id)
    elif bi_access is not None and bi_access.allowed_project_codes:
        query = query.filter(PaymentContractItem.project_code.in_(bi_access.allowed_project_codes))

    project_code = _upper(filters.get("project_code"))
    if project_code:
        query = query.filter(PaymentContractItem.project_code == project_code)
    organization_ids = _organization_filter_ids(filters)
    if organization_ids:
        query = query.filter(PaymentContractItem.organization_id.in_(organization_ids))
    organization_contract_id = int(filters.get("organization_contract_id") or filters.get("contract_id") or 0)
    if organization_contract_id:
        query = query.filter(PaymentContractItem.organization_contract_id == organization_contract_id)
    if payment_contract_item_id:
        query = query.filter(PaymentContractItem.id == payment_contract_item_id)
    return query


def _payment_work_report_boq_item_fast(
    db: Session,
    user: User | None,
    *,
    bi_access: PowerBiReportAccess | None,
    filters: dict[str, Any],
    page: int,
    page_size: int,
    include_all_rows: bool,
    include_empty_boq: bool,
    payment_contract_item_id: int | None,
    timing: _TimingProbe,
) -> dict[str, Any] | None:
    if not _payment_work_boq_item_fast_path_supported(filters):
        return None

    safe_page = max(1, int(page or 1))
    safe_page_size = max(1, min(5000, int(page_size or 100)))

    grouped: dict[tuple[str, int, int], dict[str, Any]] = {}
    if include_empty_boq:
        for item in _payment_contract_item_seed_rows(
            db,
            user,
            bi_access=bi_access,
            filters=filters,
            source_rows=[],
            payment_contract_item_id=payment_contract_item_id,
        ):
            key = _payment_item_group_key(item)
            if key[2] <= 0:
                continue
            grouped[key] = {
                **item,
                "verified_quantity": 0.0,
                "gross_amount": 0.0,
                "activity_count": 0,
                "source_log_count": 0,
                "_verified_line_count": 0,
                "_missing_verified_count": 0,
            }
    timing.mark("fast_seed_empty_boq")

    supervisor_has_quantity = ProjectControlActivityBoqMeasurement.supervisor_approved_quantity.is_not(None)
    state_is_verified = (
        func.upper(func.coalesce(ProjectControlActivityMeasurementState.measurement_status, literal(""))) == "VERIFIED"
    )
    aggregate_query = (
        db.query(
            PaymentContractItem.project_code.label("project_code"),
            PaymentContractItem.organization_id.label("organization_id"),
            Organization.name.label("organization_name"),
            PaymentContractItem.organization_contract_id.label("organization_contract_id"),
            OrganizationContract.contract_number.label("contract_number"),
            OrganizationContract.subject.label("contract_subject"),
            PaymentContractItem.id.label("payment_contract_item_id"),
            PaymentContractItem.item_code.label("payment_item_code"),
            PaymentContractItem.title.label("payment_item_title"),
            PaymentContractItem.unit.label("payment_unit"),
            PaymentContractItem.contract_quantity.label("contract_quantity"),
            PaymentContractItem.unit_rate.label("unit_rate"),
            func.coalesce(
                func.sum(
                    case(
                        (
                            supervisor_has_quantity,
                            ProjectControlActivityBoqMeasurement.supervisor_approved_quantity,
                        ),
                        else_=0.0,
                    )
                ),
                0.0,
            ).label("verified_quantity"),
            func.count(
                func.distinct(
                    case(
                        (
                            supervisor_has_quantity,
                            ProjectControlActivityBoqMeasurement.id,
                        )
                    )
                )
            ).label("verified_line_count"),
            func.count(
                func.distinct(
                    case(
                        (
                            and_(
                                state_is_verified,
                                ProjectControlActivityBoqMeasurement.supervisor_approved_quantity.is_(None),
                            ),
                            ProjectControlActivityBoqMeasurement.id,
                        )
                    )
                )
            ).label("missing_verified_count"),
        )
        .select_from(ProjectControlActivityBoqMeasurement)
        .join(PaymentContractItem, PaymentContractItem.id == ProjectControlActivityBoqMeasurement.payment_contract_item_id)
        .join(
            ProjectControlActivityMeasurementState,
            and_(
                ProjectControlActivityMeasurementState.project_code == ProjectControlActivityBoqMeasurement.project_code,
                ProjectControlActivityMeasurementState.discipline_code
                == ProjectControlActivityBoqMeasurement.discipline_code,
                ProjectControlActivityMeasurementState.measurement_key
                == ProjectControlActivityBoqMeasurement.measurement_key,
            ),
        )
        .outerjoin(Organization, Organization.id == PaymentContractItem.organization_id)
        .outerjoin(OrganizationContract, OrganizationContract.id == PaymentContractItem.organization_contract_id)
        .filter(PaymentContractItem.is_active == True)
        .group_by(
            PaymentContractItem.project_code,
            PaymentContractItem.organization_id,
            Organization.name,
            PaymentContractItem.organization_contract_id,
            OrganizationContract.contract_number,
            OrganizationContract.subject,
            PaymentContractItem.id,
            PaymentContractItem.item_code,
            PaymentContractItem.title,
            PaymentContractItem.unit,
            PaymentContractItem.contract_quantity,
            PaymentContractItem.unit_rate,
        )
    )
    aggregate_query = _payment_item_scope_query(
        aggregate_query,
        db,
        user,
        bi_access=bi_access,
        filters=filters,
        payment_contract_item_id=payment_contract_item_id,
    )
    aggregate_rows = aggregate_query.all()
    timing.mark("fast_query_boq_aggregates")

    for aggregate in aggregate_rows:
        row = {
            "project_code": _upper(aggregate.project_code),
            "discipline_code": None,
            "organization_id": aggregate.organization_id,
            "organization_name": _norm(aggregate.organization_name) or None,
            "organization_contract_id": aggregate.organization_contract_id,
            "contract_number": _norm(aggregate.contract_number) or None,
            "contract_subject": _norm(aggregate.contract_subject) or None,
            "payment_contract_item_id": int(aggregate.payment_contract_item_id or 0),
            "payment_item_code": _upper(aggregate.payment_item_code),
            "payment_item_title": _norm(aggregate.payment_item_title) or None,
            "payment_unit": _norm(aggregate.payment_unit) or None,
            "contract_quantity": _safe_round(aggregate.contract_quantity),
            "unit_rate": _safe_round(aggregate.unit_rate),
            "verified_quantity": _safe_round(aggregate.verified_quantity) or 0.0,
            "gross_amount": 0.0,
            "activity_count": int(aggregate.verified_line_count or 0),
            "source_log_count": 0,
            "_verified_line_count": int(aggregate.verified_line_count or 0),
            "_missing_verified_count": int(aggregate.missing_verified_count or 0),
        }
        key = _payment_item_group_key(row)
        if key[2] <= 0:
            continue
        if not include_empty_boq and row["_verified_line_count"] <= 0:
            grouped.setdefault(key, row)
            continue
        grouped[key] = {**grouped.get(key, {}), **row}

    report_rows: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    for key, row in grouped.items():
        verified_line_count = int(row.pop("_verified_line_count", 0) or 0)
        missing_verified_count = int(row.pop("_missing_verified_count", 0) or 0)
        if not include_empty_boq and verified_line_count <= 0:
            if missing_verified_count > 0:
                warnings.append(
                    _payment_warning(
                        "MISSING_VERIFIED_QUANTITY",
                        "Verified BOQ item has no supervisor approved quantity.",
                        row,
                    )
                )
            continue

        contract_quantity = _safe_round(row.get("contract_quantity"))
        verified_quantity = _safe_round(row.get("verified_quantity")) or 0.0
        unit_rate = _safe_round(row.get("unit_rate"))
        gross_amount = round(float(verified_quantity) * float(unit_rate), 2) if unit_rate is not None else 0.0
        remaining_quantity = (
            round(float(contract_quantity) - float(verified_quantity), 2)
            if contract_quantity is not None
            else None
        )
        progress_pct = (
            round((float(verified_quantity) / float(contract_quantity)) * 100, 2)
            if contract_quantity not in (None, 0)
            else None
        )
        contract_amount = (
            round(float(contract_quantity) * float(unit_rate), 2)
            if contract_quantity is not None and unit_rate is not None
            else None
        )

        row_warnings: list[str] = []
        if missing_verified_count > 0:
            row_warnings.append("MISSING_VERIFIED_QUANTITY")
            warnings.append(
                _payment_warning(
                    "MISSING_VERIFIED_QUANTITY",
                    "Verified BOQ item has no supervisor approved quantity.",
                    row,
                )
            )
        if unit_rate is None and verified_line_count > 0:
            row_warnings.append("MISSING_RATE")
            warnings.append(_payment_warning("MISSING_RATE", "Payment work report warning: MISSING_RATE.", row))
        if contract_quantity is not None and verified_quantity > float(contract_quantity):
            row_warnings.append("OVER_CONTRACT_QUANTITY")
            warnings.append(
                {
                    **_payment_warning(
                        "OVER_CONTRACT_QUANTITY",
                        "Verified cumulative quantity exceeds BOQ contract quantity.",
                        row,
                    ),
                    "verified_quantity": verified_quantity,
                    "contract_quantity": contract_quantity,
                }
            )

        unique_warning_codes = list(dict.fromkeys(row_warnings))
        row.update(
            {
                "contract_quantity": contract_quantity,
                "verified_quantity": verified_quantity,
                "remaining_quantity": remaining_quantity,
                "progress_pct": progress_pct,
                "unit_rate": unit_rate,
                "contract_amount": contract_amount,
                "gross_amount": gross_amount,
                "activity_count": int(row.get("activity_count") or 0),
                "source_log_count": int(row.get("source_log_count") or 0),
                "warning_count": len(unique_warning_codes),
                "warnings": ",".join(unique_warning_codes),
            }
        )
        report_rows.append(row)

    report_rows.sort(
        key=lambda item: (
            _upper(item.get("project_code")),
            _upper(item.get("contract_number")),
            _upper(item.get("payment_item_code")),
        )
    )
    timing.mark("fast_build_rows")

    total = len(report_rows)
    pages = max(1, (total + safe_page_size - 1) // safe_page_size)
    if include_all_rows:
        page_lines = report_rows
    else:
        offset = (safe_page - 1) * safe_page_size
        page_lines = report_rows[offset : offset + safe_page_size]

    payload = {
        "ok": True,
        "group_by": "boq_item",
        "columns": [{"key": key, "label": label} for key, label in PAYMENT_WORK_REPORT_ITEM_COLUMNS],
        "data": page_lines,
        "warnings": warnings,
        "summary": {
            "total": len(report_rows),
            "source_total": sum(int(row.get("activity_count") or 0) for row in report_rows),
            "activity_line_count": sum(int(row.get("activity_count") or 0) for row in report_rows),
            "warning_count": len(warnings),
            "missing_boq_count": 0,
            "unverified_count": 0,
            "unverified_source_count": 0,
            "unit_mismatch_count": len([item for item in warnings if item.get("code") == "UNIT_MISMATCH"]),
            "over_contract_count": len([item for item in warnings if item.get("code") == "OVER_CONTRACT_QUANTITY"]),
            "verified_quantity": round(sum(float(row.get("verified_quantity") or 0) for row in report_rows), 2),
            "gross_amount": round(sum(float(row.get("gross_amount") or 0) for row in report_rows), 2),
            "boq_item_count": len(
                {
                    int(row.get("payment_contract_item_id") or 0)
                    for row in report_rows
                    if row.get("payment_contract_item_id")
                }
            ),
        },
        "pagination": {
            "page": safe_page,
            "page_size": safe_page_size,
            "total": total,
            "pages": pages,
            "has_prev": safe_page > 1,
            "has_next": safe_page < pages,
        },
    }
    timing.mark("fast_paginate_and_summary")
    timing.finish(
        source_rows=sum(int(row.get("activity_count") or 0) for row in report_rows),
        report_rows=total,
        page_rows=len(page_lines),
        row_count=len(page_lines),
        page_size=safe_page_size,
        aggregate_rows=len(aggregate_rows),
        warnings=len(warnings),
        group_by="boq_item",
        include_empty_boq=include_empty_boq,
        include_all_rows=include_all_rows,
        fast_path=True,
        response_bytes=timing.response_bytes(payload),
    )
    return payload


def payment_work_report(
    db: Session,
    user: User | None,
    *,
    bi_access: PowerBiReportAccess | None = None,
    filters: dict[str, Any] | None = None,
    page: int = 1,
    page_size: int = 100,
    include_all_rows: bool = False,
    group_by: str | None = None,
    include_empty_boq: bool = False,
) -> dict[str, Any]:
    timing = _TimingProbe("project_control.payment_work_report").watch_sql(db)
    normalized_group_by = _norm(group_by).lower()
    if normalized_group_by in {"", "activity", "line", "lines"}:
        normalized_group_by = "activity"
    elif normalized_group_by in {"boq", "boq_item", "item", "payment_item"}:
        normalized_group_by = "boq_item"
    else:
        raise HTTPException(status_code=400, detail="group_by must be activity or boq_item.")
    query_filters = dict(filters or {})
    payment_contract_item_id = int(query_filters.pop("payment_contract_item_id", None) or 0) or None
    fast_boq_payload = (
        _payment_work_report_boq_item_fast(
            db,
            user,
            bi_access=bi_access,
            filters=query_filters,
            page=page,
            page_size=page_size,
            include_all_rows=include_all_rows,
            include_empty_boq=include_empty_boq,
            payment_contract_item_id=payment_contract_item_id,
            timing=timing,
        )
        if normalized_group_by == "boq_item"
        else None
    )
    if fast_boq_payload is not None:
        return fast_boq_payload

    measurement_payload = list_activity_measurements(
        db,
        user,
        bi_access=bi_access,
        filters=query_filters,
        page=1,
        page_size=5000,
        include_all_rows=True,
    )
    source_rows = list(measurement_payload.get("data") or [])
    timing.mark("load_measurements")
    measurement_lookup = _boq_measurement_lookup(db, source_rows)
    timing.mark("load_boq_measurements")
    lines: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    unverified_source_count = 0
    for row in source_rows:
        row_is_verified = _upper(row.get("measurement_status")) == "VERIFIED"
        if not row_is_verified:
            unverified_source_count += 1
        row_payment_items = [dict(item or {}) for item in row.get("payment_contract_items") or []]
        if not row_payment_items and row.get("payment_contract_item_id"):
            row_payment_items = [
                {
                    "payment_contract_item_id": row.get("payment_contract_item_id"),
                    "payment_item_code": row.get("payment_item_code"),
                    "payment_item_title": row.get("payment_item_title"),
                    "payment_unit": row.get("payment_unit"),
                    "payment_unit_rate": row.get("payment_unit_rate"),
                    "payment_contract_quantity": row.get("payment_contract_quantity"),
                    "payment_item_is_active": row.get("payment_item_is_active"),
                }
            ]
        if payment_contract_item_id:
            row_payment_items = [
                item
                for item in row_payment_items
                if _payment_item_id((item or {}).get("payment_contract_item_id")) == payment_contract_item_id
            ]
        if payment_contract_item_id and not row_payment_items:
            continue
        if not row_payment_items:
            warnings.append(_payment_warning("MISSING_BOQ_ITEM", "Activity is not linked to a payment BOQ item.", row))
            continue
        identity = _boq_measurement_identity_from_row(row)
        for payment_item in row_payment_items:
            item_id = _payment_item_id((payment_item or {}).get("payment_contract_item_id"))
            boq_measurement = measurement_lookup.get((*identity, item_id)) if identity else None
            payment_row = {
                **row,
                **dict(payment_item or {}),
                "specialist_approved_quantity": (
                    getattr(boq_measurement, "specialist_approved_quantity", None)
                    if boq_measurement is not None
                    else None
                ),
                "supervisor_approved_quantity": (
                    getattr(boq_measurement, "supervisor_approved_quantity", None)
                    if boq_measurement is not None
                    else None
                ),
            }
            if payment_row.get("payment_item_is_active") is False:
                warnings.append(_payment_warning("INACTIVE_BOQ_ITEM", "Linked payment BOQ item is inactive.", payment_row))
                continue
            if payment_row.get("supervisor_approved_quantity") is None:
                if row_is_verified:
                    warnings.append(
                        _payment_warning(
                            "MISSING_VERIFIED_QUANTITY",
                            "Verified BOQ item has no supervisor approved quantity.",
                            payment_row,
                        )
                    )
                continue
            line = _payment_line_from_measurement(payment_row)
            for code in str(line.get("warnings") or "").split(","):
                if code:
                    warnings.append(_payment_warning(code, f"Payment work report warning: {code}.", payment_row))
            lines.append(line)
    timing.mark("build_lines")

    item_totals: dict[int, float] = {}
    item_contract_qty: dict[int, float | None] = {}
    item_rows: dict[int, dict[str, Any]] = {}
    for line in lines:
        item_id = int(line.get("payment_contract_item_id") or 0)
        if item_id <= 0:
            continue
        item_totals[item_id] = round(item_totals.get(item_id, 0.0) + float(line.get("verified_quantity") or 0), 2)
        item_contract_qty[item_id] = _safe_round(line.get("contract_quantity"))
        item_rows[item_id] = line
    for item_id, total_quantity in item_totals.items():
        contract_quantity = item_contract_qty.get(item_id)
        if contract_quantity is not None and total_quantity > float(contract_quantity):
            row = item_rows[item_id]
            warnings.append(
                {
                    **_payment_warning(
                        "OVER_CONTRACT_QUANTITY",
                        "Verified cumulative quantity exceeds BOQ contract quantity.",
                        row,
                    ),
                    "verified_quantity": total_quantity,
                    "contract_quantity": contract_quantity,
                }
            )
    for line in lines:
        item_id = int(line.get("payment_contract_item_id") or 0)
        line["item_verified_quantity"] = item_totals.get(item_id, line.get("verified_quantity"))
    timing.mark("item_totals")

    seed_items = (
        _payment_contract_item_seed_rows(
            db,
            user,
            bi_access=bi_access,
            filters=query_filters,
            source_rows=source_rows,
            payment_contract_item_id=payment_contract_item_id,
        )
        if normalized_group_by == "boq_item" and include_empty_boq
        else None
    )
    timing.mark("seed_empty_boq")
    report_rows = _payment_work_item_rows(lines, warnings, seed_items=seed_items) if normalized_group_by == "boq_item" else lines
    report_columns = PAYMENT_WORK_REPORT_ITEM_COLUMNS if normalized_group_by == "boq_item" else PAYMENT_WORK_REPORT_COLUMNS
    safe_page = max(1, int(page or 1))
    safe_page_size = max(1, min(5000, int(page_size or 100)))
    total = len(report_rows)
    pages = max(1, (total + safe_page_size - 1) // safe_page_size)
    if include_all_rows:
        page_lines = report_rows
    else:
        offset = (safe_page - 1) * safe_page_size
        page_lines = report_rows[offset : offset + safe_page_size]
    gross_values = [float(line.get("gross_amount") or 0) for line in lines if line.get("gross_amount") is not None]
    payload = {
        "ok": True,
        "group_by": normalized_group_by,
        "columns": [{"key": key, "label": label} for key, label in report_columns],
        "data": page_lines,
        "warnings": warnings,
        "summary": {
            "total": len(report_rows),
            "source_total": len(source_rows),
            "activity_line_count": len(lines),
            "warning_count": len(warnings),
            "missing_boq_count": len([item for item in warnings if item.get("code") == "MISSING_BOQ_ITEM"]),
            "unverified_count": len([item for item in warnings if item.get("code") == "UNVERIFIED_ACTIVITY"]),
            "unverified_source_count": unverified_source_count,
            "unit_mismatch_count": len([item for item in warnings if item.get("code") == "UNIT_MISMATCH"]),
            "over_contract_count": len([item for item in warnings if item.get("code") == "OVER_CONTRACT_QUANTITY"]),
            "verified_quantity": round(sum(float(line.get("verified_quantity") or 0) for line in lines), 2),
            "gross_amount": round(sum(gross_values), 2),
            "boq_item_count": len(
                {int(line.get("payment_contract_item_id") or 0) for line in lines if line.get("payment_contract_item_id")}
            ),
        },
        "pagination": {
            "page": safe_page,
            "page_size": safe_page_size,
            "total": total,
            "pages": pages,
            "has_prev": safe_page > 1,
            "has_next": safe_page < pages,
        },
    }
    timing.mark("paginate_and_summary")
    timing.finish(
        source_rows=len(source_rows),
        report_rows=total,
        page_rows=len(page_lines),
        row_count=len(page_lines),
        page_size=safe_page_size,
        lines=len(lines),
        warnings=len(warnings),
        group_by=normalized_group_by,
        include_empty_boq=include_empty_boq,
        include_all_rows=include_all_rows,
        response_bytes=timing.response_bytes(payload),
    )
    return payload


def payment_work_activities(
    db: Session,
    user: User | None,
    *,
    bi_access: PowerBiReportAccess | None = None,
    filters: dict[str, Any] | None = None,
    page: int = 1,
    page_size: int = 100,
    include_all_rows: bool = False,
    include_boq_items: bool = True,
    include_summary: bool = True,
    include_qc: bool = True,
) -> dict[str, Any]:
    timing = _TimingProbe("project_control.payment_work_activities").watch_sql(db)
    query_filters = dict(filters or {})
    payment_contract_item_id = int(query_filters.pop("payment_contract_item_id", None) or 0) or None
    quick_filter = _norm(query_filters.pop("quick_filter", None)).lower() or "all"
    if quick_filter not in PAYMENT_WORK_QUICK_FILTERS:
        raise HTTPException(status_code=400, detail=f"Invalid quick_filter: {quick_filter}")
    effective_include_qc = include_qc or quick_filter in PAYMENT_WORK_QC_REQUIRED_FILTERS or bool(
        _upper(query_filters.get("qc_status"))
    )
    light_page_payload = (
        _payment_work_measurement_page(
            db,
            user,
            bi_access=bi_access,
            filters=query_filters,
            quick_filter=quick_filter,
            page=page,
            page_size=page_size,
            include_qc=effective_include_qc,
        )
        if not include_all_rows
        and not include_boq_items
        and not include_summary
        and not payment_contract_item_id
        and quick_filter in {"all", "no_boq", "pending", "supervisor_done", "ready", "verified", "warning", "qc_failed"}
        else None
    )
    light_summary_rows = (
        _payment_work_summary_measurements(
            db,
            user,
            bi_access=bi_access,
            filters=query_filters,
            timing=timing,
            include_qc=effective_include_qc,
        )
        if light_page_payload is None
        and not include_all_rows
        and not include_boq_items
        and not include_summary
        else None
    )
    measurement_payload = (
        light_page_payload
        if light_page_payload is not None
        else {"data": light_summary_rows}
        if light_summary_rows is not None
        else list_activity_measurements(
            db,
            user,
            bi_access=bi_access,
            filters=query_filters,
            page=1,
            page_size=5000,
            include_all_rows=True,
        )
    )
    source_rows = list(measurement_payload.get("data") or [])
    timing.mark("load_measurements")
    rows: list[dict[str, Any]] = []
    for row in source_rows:
        active_items = _active_payment_item_summaries(row)
        if payment_contract_item_id:
            active_items = [
                item
                for item in active_items
                if _payment_item_id((item or {}).get("payment_contract_item_id")) == payment_contract_item_id
            ]
        if payment_contract_item_id and not active_items:
            continue
        rows.append({**row, "payment_contract_items": active_items})
    timing.mark("scope_payment_items")
    rows = _attach_payment_work_boq_items(db, rows) if include_boq_items else _attach_payment_work_boq_summary(db, rows)
    timing.mark("attach_boq_items")
    rows = [
        {**row, **_payment_work_row_state(row, include_qc_warning=effective_include_qc)}
        for row in rows
    ]
    rows.sort(
        key=lambda row: (
            _upper(row.get("project_code")),
            _upper(row.get("organization_name")),
            _upper(row.get("work_package")),
            _upper(row.get("activity_code")),
        )
    )
    timing.mark("state_and_sort")
    quick_filter_counts = _payment_work_quick_filter_counts(rows) if include_summary else {}
    if quick_filter != "all" and light_page_payload is None:
        rows = [row for row in rows if _payment_work_row_matches_quick_filter(row, quick_filter)]
    timing.mark("quick_filter")
    safe_page = max(1, int(page or 1))
    safe_page_size = max(1, min(5000, int(page_size or 100)))
    light_pagination = light_page_payload.get("pagination") if light_page_payload else None
    total = int(light_pagination.get("total") or 0) if isinstance(light_pagination, dict) else len(rows)
    pages = max(1, (total + safe_page_size - 1) // safe_page_size)
    if light_page_payload is not None:
        page_rows = rows
    elif include_all_rows:
        page_rows = rows
    else:
        offset = (safe_page - 1) * safe_page_size
        page_rows = rows[offset : offset + safe_page_size]
    summary: dict[str, Any] = {}
    boq_item_count = 0
    if include_summary:
        summary = _payment_work_activities_summary_payload(
            rows,
            source_total=len(source_rows),
            quick_filter=quick_filter,
            quick_filter_counts=quick_filter_counts,
            include_boq_items=include_boq_items,
        )
        summary["total"] = total
        boq_item_count = int(summary.get("boq_item_count") or 0)
    payload = {
        "ok": True,
        "data": page_rows if include_boq_items else [_payment_work_row_without_boq_items(row) for row in page_rows],
        "summary": summary,
        "pagination": {
            "page": safe_page,
            "page_size": safe_page_size,
            "total": total,
            "pages": pages,
            "has_prev": safe_page > 1,
            "has_next": safe_page < pages,
        },
    }
    timing.mark("summary_inputs")
    timing.finish(
        source_rows=len(source_rows),
        filtered_rows=total,
        page_rows=len(page_rows),
        row_count=len(page_rows),
        page_size=safe_page_size,
        boq_items=boq_item_count,
        quick_filter=quick_filter,
        include_all_rows=include_all_rows,
        include_boq_items=include_boq_items,
        include_summary=include_summary,
        include_qc=effective_include_qc,
        response_bytes=timing.response_bytes(payload),
    )
    return payload


def payment_work_activities_summary(
    db: Session,
    user: User | None,
    *,
    bi_access: PowerBiReportAccess | None = None,
    filters: dict[str, Any] | None = None,
) -> dict[str, Any]:
    timing = _TimingProbe("project_control.payment_work_activities_summary").watch_sql(db)
    query_filters = dict(filters or {})
    payment_contract_item_id = int(query_filters.pop("payment_contract_item_id", None) or 0) or None
    quick_filter = _norm(query_filters.pop("quick_filter", None)).lower() or "all"
    if quick_filter not in PAYMENT_WORK_QUICK_FILTERS:
        raise HTTPException(status_code=400, detail=f"Invalid quick_filter: {quick_filter}")
    fast_payload = _payment_work_filtered_summary_fast_payload(
        db,
        user,
        bi_access=bi_access,
        filters=query_filters,
        payment_contract_item_id=payment_contract_item_id,
        quick_filter=quick_filter,
        timing=timing,
    )
    if fast_payload is not None:
        summary = fast_payload.get("summary") or {}
        timing.finish(
            source_rows=summary.get("source_total"),
            filtered_rows=summary.get("total"),
            row_count=summary.get("total"),
            quick_filter=quick_filter,
            boq_items=summary.get("boq_item_count"),
            include_summary=True,
            include_boq_items=False,
            fast_summary=True,
            response_bytes=timing.response_bytes(fast_payload),
        )
        return fast_payload
    source_rows = _payment_work_summary_measurements(
        db,
        user,
        bi_access=bi_access,
        filters=query_filters,
        timing=timing,
    )
    source_total = len(source_rows)
    rows: list[dict[str, Any]] = []
    for row in source_rows:
        active_items = _active_payment_item_summaries(row)
        if payment_contract_item_id:
            active_items = [
                item
                for item in active_items
                if _payment_item_id((item or {}).get("payment_contract_item_id")) == payment_contract_item_id
            ]
        if payment_contract_item_id and not active_items:
            continue
        rows.append({**row, "payment_contract_items": active_items})
    timing.mark("scope_payment_items")
    rows = _attach_payment_work_boq_summary(db, rows)
    timing.mark("attach_boq_summary")
    rows = [{**row, **_payment_work_row_state(row)} for row in rows]
    rows.sort(
        key=lambda row: (
            _upper(row.get("project_code")),
            _upper(row.get("organization_name")),
            _upper(row.get("work_package")),
            _upper(row.get("activity_code")),
        )
    )
    timing.mark("state_and_sort")
    quick_filter_counts = _payment_work_quick_filter_counts(rows)
    if quick_filter != "all":
        rows = [row for row in rows if _payment_work_row_matches_quick_filter(row, quick_filter)]
    timing.mark("quick_filter")
    summary = _payment_work_activities_summary_payload(
        rows,
        source_total=source_total,
        quick_filter=quick_filter,
        quick_filter_counts=quick_filter_counts,
        include_boq_items=False,
    )
    payload = {
        "ok": True,
        "summary": summary,
    }
    timing.mark("summary")
    timing.finish(
        source_rows=source_total,
        filtered_rows=len(rows),
        row_count=len(rows),
        quick_filter=quick_filter,
        boq_items=summary.get("boq_item_count"),
        include_summary=True,
        include_boq_items=False,
        response_bytes=timing.response_bytes(payload),
    )
    return payload


def get_payment_work_activity_boq(
    db: Session,
    user: User,
    row_id: int,
) -> dict[str, Any]:
    timing = _TimingProbe("project_control.get_payment_work_activity_boq").watch_sql(db)
    row = load_activity_row_for_update(db, user, row_id)
    timing.mark("load_row")
    group_rows = _activity_group_rows_for_row(db, user, row)
    timing.mark("load_group_rows")
    activity_payload = serialize_activity_measurement_group(db, group_rows)
    timing.mark("serialize_group")
    payment_payload = _attach_payment_work_boq_items(db, [activity_payload])[0]
    payload = {**payment_payload, **_payment_work_row_state(payment_payload), "boq_items_loaded": True}
    timing.mark("attach_boq_items")
    timing.finish(
        row_id=row_id,
        source_rows=len(group_rows),
        row_count=1,
        boq_items=len(payload.get("boq_items") or []),
        include_summary=False,
        include_boq_items=True,
        response_bytes=timing.response_bytes(payload),
    )
    return payload


def payment_work_report_csv_text(
    db: Session,
    user: User | None,
    *,
    bi_access: PowerBiReportAccess | None = None,
    filters: dict[str, Any] | None = None,
    group_by: str | None = None,
    include_empty_boq: bool = False,
) -> str:
    payload = payment_work_report(
        db,
        user,
        bi_access=bi_access,
        filters=filters,
        include_all_rows=True,
        page=1,
        page_size=5000,
        group_by=group_by,
        include_empty_boq=include_empty_boq,
    )
    out = StringIO()
    columns = [
        (str(column.get("key") or ""), str(column.get("label") or column.get("key") or ""))
        for column in payload.get("columns") or []
        if column.get("key")
    ]
    writer = csv.DictWriter(out, fieldnames=[key for key, _label in columns], extrasaction="ignore")
    writer.writerow({key: label for key, label in columns})
    for row in payload.get("data") or []:
        writer.writerow({key: row.get(key) for key, _label in columns})
    return out.getvalue()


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
        "specialist_approved_quantity",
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
                "specialist_approved_quantity",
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
            if field == "specialist_approved_quantity":
                state.specialist_approved_quantity = value
                state.specialist_approved_at = now
                state.specialist_approved_by_user_id = getattr(user, "id", None)
                touched_value = True
                continue
            if field == "supervisor_approved_quantity":
                state.supervisor_approved_quantity = value
                state.supervisor_approved_at = now
                state.supervisor_approved_by_user_id = getattr(user, "id", None)
                touched_value = True
                continue
            setattr(state, field, value)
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


def update_payment_work_boq_measurement(
    db: Session,
    row_id: int,
    payment_contract_item_id: int,
    payload: dict[str, Any],
    user: User,
) -> dict[str, Any]:
    row = load_activity_row_for_update(db, user, row_id)
    state = _load_measurement_state(db, row, create=True, user=user)
    if state is None:
        raise HTTPException(status_code=400, detail="Activity measurement state cannot be resolved.")
    if _upper(state.measurement_status) == "VERIFIED":
        raise HTTPException(status_code=409, detail="Verified measurement BOQ rows cannot be edited.")

    item_id = int(payment_contract_item_id or 0)
    active_item_ids = {
        int(getattr(item, "id", 0) or 0)
        for item in _activity_payment_contract_items(db, row)
        if getattr(item, "is_active", False)
    }
    if item_id <= 0 or item_id not in active_item_ids:
        raise HTTPException(status_code=404, detail="Active BOQ item is not linked to this activity.")

    measurement = _load_activity_boq_measurement(db, row, item_id, create=True, user=user)
    if measurement is None:
        raise HTTPException(status_code=400, detail="BOQ measurement row cannot be resolved.")

    now = datetime.utcnow()
    touched = False
    if "specialist_approved_quantity" in payload:
        value = _safe_float(payload.get("specialist_approved_quantity"))
        measurement.specialist_approved_quantity = value
        measurement.specialist_approved_at = now if value is not None else None
        measurement.specialist_approved_by_user_id = getattr(user, "id", None) if value is not None else None
        touched = True
    dimension_fields = [field for field in BOQ_DIMENSION_FIELDS if field in payload]
    for field in dimension_fields:
        value = _safe_float(payload.get(field))
        setattr(
            measurement,
            field,
            _boq_measurement_count_value(value) if field == "measurement_count" else value,
        )
        touched = True
    if dimension_fields:
        value = _calculate_boq_supervisor_quantity_from_dimensions(measurement)
        if value < -1e-9:
            db.rollback()
            raise HTTPException(status_code=400, detail="Deduction quantity cannot exceed calculated BOQ quantity.")
        measurement.supervisor_approved_quantity = max(value, 0.0)
        measurement.supervisor_approved_at = now
        measurement.supervisor_approved_by_user_id = getattr(user, "id", None)
        touched = True
    elif "supervisor_approved_quantity" in payload:
        value = _safe_float(payload.get("supervisor_approved_quantity"))
        measurement.supervisor_approved_quantity = value
        measurement.supervisor_approved_at = now if value is not None else None
        measurement.supervisor_approved_by_user_id = getattr(user, "id", None) if value is not None else None
        touched = True

    if touched:
        measurement.status_code = _boq_measurement_status(
            measurement.specialist_approved_quantity,
            measurement.supervisor_approved_quantity,
        )
        measurement.work_package = _activity_measurement_key(db, row)[1]
        measurement.activity_code = _upper(getattr(row, "activity_code", None)) or None
        measurement.activity_title = getattr(row, "activity_title", None)
        measurement.updated_at = now
        if _upper(state.measurement_status) == "DRAFT":
            state.measurement_status = "MEASURED"
        state.measurement_updated_at = now
        state.measurement_updated_by_user_id = getattr(user, "id", None)
        state.updated_at = now

    db.commit()
    group_rows = _activity_group_rows_for_row(db, user, row)
    activity_payload = serialize_activity_measurement_group(db, group_rows)
    payment_payload = _attach_payment_work_boq_items(db, [activity_payload])[0]
    return {**payment_payload, **_payment_work_row_state(payment_payload)}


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
    if target_status == "REOPEN":
        if _upper(state.measurement_status) != "VERIFIED":
            raise HTTPException(status_code=400, detail="Only verified measurement rows can be reopened.")
        if not resolve_effective_access(user).is_system_admin:
            raise HTTPException(status_code=403, detail="Only system administrators can reopen verified measurement rows.")
        if is_payment_source_locked(
            db,
            project_code=state.project_code,
            discipline_code=state.discipline_code,
            measurement_key=state.measurement_key,
        ):
            raise HTTPException(
                status_code=409,
                detail="This verified payment work is locked by a submitted or approved payment statement.",
            )
        now = datetime.utcnow()
        state.measurement_status = "MEASURED"
        state.measurement_updated_at = now
        state.measurement_updated_by_user_id = getattr(user, "id", None)
        state.updated_at = now
        db.commit()
        group_rows = _activity_group_rows_for_row(db, user, row)
        return serialize_activity_measurement_group(db, group_rows)
    if target_status != "VERIFIED":
        raise HTTPException(status_code=400, detail="Only VERIFIED or REOPEN transition is supported.")
    active_items = [
        item
        for item in _activity_payment_contract_items(db, row)
        if getattr(item, "is_active", False) and int(getattr(item, "id", 0) or 0) > 0
    ]
    if not active_items:
        raise HTTPException(
            status_code=400,
            detail="At least one active BOQ item is required before verification.",
        )
    missing_items: list[str] = []
    for item in active_items:
        measurement = _load_activity_boq_measurement(db, row, int(item.id or 0))
        if measurement is None or getattr(measurement, "supervisor_approved_quantity", None) is None:
            missing_items.append(_upper(getattr(item, "item_code", None)) or str(getattr(item, "id", "")))
    if missing_items:
        raise HTTPException(
            status_code=400,
            detail=(
                "supervisor_approved_quantity is required for all linked BOQ items before verification: "
                + ", ".join(missing_items)
            ),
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
