from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import date, datetime, time
from io import StringIO
from typing import Any
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import and_, func, or_
from sqlalchemy.orm import Session, joinedload, selectinload

from app.api.dependencies import User, apply_organization_query_filters, apply_scope_query_filters
from app.db.models import (
    Organization,
    OrganizationContract,
    PaymentContractItem,
    PaymentContractItemPmsRule,
    PaymentStatement,
    PaymentStatementLine,
    PaymentStatementLineSource,
    ProjectControlActivityBoqMeasurement,
    ProjectControlActivityMeasurementState,
    SiteLogActivityCatalog,
    SiteLogActivityPaymentItem,
    SiteLogActivityPmsMapping,
)


STATEMENT_STATUSES = {"DRAFT", "SUBMITTED", "APPROVED", "CANCELLED"}
ACTIVE_STATEMENT_STATUSES = {"DRAFT", "SUBMITTED", "APPROVED"}
LOCKING_STATEMENT_STATUSES = {"SUBMITTED", "APPROVED"}
SOURCE_STATUS_FILTERS = {"READY", "MEASURED", "RESERVED", "MISSING_QUANTITY", "DRAFT", "REVIEW", "ALL"}
DRAFTABLE_SOURCE_STATUSES = {"READY", "MEASURED"}
PMS_DRAFTABLE_GATE_STATUSES = {"NO_RULE", "UNLOCKED"}
PMS_REVIEW_GATE_STATUSES = {"MISSING_PMS", "NOT_UNLOCKED"}


@dataclass(frozen=True)
class PaymentSource:
    source_key: str
    boq_measurement_id: int
    measurement_state_id: int
    project_code: str
    discipline_code: str
    measurement_key: str
    work_package: str | None
    activity_code: str | None
    activity_title: str | None
    organization_id: int | None
    organization_name: str | None
    organization_contract_id: int | None
    contract_number: str | None
    contract_subject: str | None
    payment_contract_item_id: int
    payment_item_code: str | None
    payment_item_title: str | None
    payment_unit: str | None
    contract_quantity: float | None
    unit_rate: float | None
    quantity: float | None
    gross_amount: float | None
    measurement_status: str
    qc_status: str | None
    source_status: str
    is_draft_ready: bool
    verified_at: datetime | None
    verified_by_user_id: int | None
    pms_rule_id: int | None = None
    pms_mapping_id: int | None = None
    pms_template_code: str | None = None
    pms_template_title: str | None = None
    pms_template_version: int | None = None
    pms_step_code: str | None = None
    pms_step_title: str | None = None
    pms_gate_status: str = "NO_RULE"
    reserved_statement_id: int | None = None
    reserved_statement_no: str | None = None
    reserved_status_code: str | None = None


@dataclass(frozen=True)
class PmsGateResult:
    pms_rule_id: int | None
    pms_mapping_id: int | None
    pms_template_code: str | None
    pms_template_title: str | None
    pms_template_version: int | None
    pms_step_code: str | None
    pms_step_title: str | None
    pms_gate_status: str


def _norm(value: Any) -> str:
    return str(value or "").strip()


def _upper(value: Any) -> str:
    return _norm(value).upper()


def _safe_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if parsed == parsed else None


def _safe_round(value: Any, digits: int = 2) -> float | None:
    parsed = _safe_float(value)
    return round(parsed, digits) if parsed is not None else None


def _to_iso(value: Any) -> str | None:
    if isinstance(value, datetime):
        return value.isoformat()
    return None


def _date_start(value: date | datetime | str | None) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value
    if isinstance(value, date):
        return datetime.combine(value, time.min)
    raw = _norm(value)
    if not raw:
        return None
    try:
        return datetime.fromisoformat(raw[:10])
    except Exception:
        return None


def _date_end(value: date | datetime | str | None) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value
    if isinstance(value, date):
        return datetime.combine(value, time.max)
    start = _date_start(value)
    return datetime.combine(start.date(), time.max) if start else None


def _source_key(project_code: Any, discipline_code: Any, measurement_key: Any, item_id: Any) -> str:
    return "|".join(
        [
            _upper(project_code),
            _upper(discipline_code) or "GENERAL",
            _norm(measurement_key),
            str(int(item_id or 0)),
        ]
    )


def _statement_status(value: Any) -> str:
    status = _upper(value) or "DRAFT"
    return status if status in STATEMENT_STATUSES else "DRAFT"


def _source_filter(value: Any) -> str:
    status = _upper(value) or "READY"
    return status if status in SOURCE_STATUS_FILTERS else "READY"


def _source_status(measurement_status: Any, quantity: Any, reservation: dict[str, Any] | None) -> str:
    if reservation:
        return "RESERVED"
    status = _upper(measurement_status) or "DRAFT"
    if status == "VERIFIED":
        return "READY" if quantity is not None else "MISSING_QUANTITY"
    if status == "MEASURED":
        return "MEASURED"
    return "DRAFT"


def _is_draft_ready(source_status: Any, quantity: Any) -> bool:
    return _upper(source_status) in DRAFTABLE_SOURCE_STATUSES and _safe_float(quantity) is not None


def _source_verified_at_expr():
    return func.coalesce(
        ProjectControlActivityMeasurementState.measurement_updated_at,
        ProjectControlActivityBoqMeasurement.supervisor_approved_at,
        ProjectControlActivityBoqMeasurement.updated_at,
    )


def _source_query(db: Session, user: User, filters: dict[str, Any] | None = None):
    query_filters = dict(filters or {})
    query = (
        db.query(
            ProjectControlActivityBoqMeasurement.id.label("boq_measurement_id"),
            ProjectControlActivityMeasurementState.id.label("measurement_state_id"),
            ProjectControlActivityBoqMeasurement.project_code.label("project_code"),
            ProjectControlActivityBoqMeasurement.discipline_code.label("discipline_code"),
            ProjectControlActivityBoqMeasurement.measurement_key.label("measurement_key"),
            ProjectControlActivityBoqMeasurement.work_package.label("work_package"),
            ProjectControlActivityBoqMeasurement.activity_code.label("activity_code"),
            ProjectControlActivityBoqMeasurement.activity_title.label("activity_title"),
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
            ProjectControlActivityBoqMeasurement.supervisor_approved_quantity.label("quantity"),
            ProjectControlActivityMeasurementState.measurement_status.label("measurement_status"),
            ProjectControlActivityMeasurementState.qc_status.label("qc_status"),
            ProjectControlActivityMeasurementState.supervisor_pms_step_code.label("supervisor_pms_step_code"),
            ProjectControlActivityMeasurementState.supervisor_pms_step_title.label("supervisor_pms_step_title"),
            _source_verified_at_expr().label("verified_at"),
            ProjectControlActivityMeasurementState.measurement_updated_by_user_id.label("verified_by_user_id"),
        )
        .select_from(ProjectControlActivityBoqMeasurement)
        .join(
            ProjectControlActivityMeasurementState,
            and_(
                ProjectControlActivityMeasurementState.project_code
                == ProjectControlActivityBoqMeasurement.project_code,
                ProjectControlActivityMeasurementState.discipline_code
                == ProjectControlActivityBoqMeasurement.discipline_code,
                ProjectControlActivityMeasurementState.measurement_key
                == ProjectControlActivityBoqMeasurement.measurement_key,
            ),
        )
        .join(PaymentContractItem, PaymentContractItem.id == ProjectControlActivityBoqMeasurement.payment_contract_item_id)
        .outerjoin(Organization, Organization.id == PaymentContractItem.organization_id)
        .outerjoin(OrganizationContract, OrganizationContract.id == PaymentContractItem.organization_contract_id)
        .filter(
            PaymentContractItem.is_active == True,
        )
    )
    source_status = _source_filter(query_filters.get("source_status"))
    measurement_status_expr = func.upper(func.coalesce(ProjectControlActivityMeasurementState.measurement_status, "DRAFT"))
    supervisor_has_quantity = ProjectControlActivityBoqMeasurement.supervisor_approved_quantity.is_not(None)
    if source_status == "READY":
        query = query.filter(measurement_status_expr == "VERIFIED", supervisor_has_quantity)
    elif source_status == "RESERVED":
        query = query.filter(supervisor_has_quantity)
    elif source_status == "MEASURED":
        query = query.filter(measurement_status_expr == "MEASURED")
    elif source_status == "MISSING_QUANTITY":
        query = query.filter(
            measurement_status_expr == "VERIFIED",
            ProjectControlActivityBoqMeasurement.supervisor_approved_quantity.is_(None),
        )
    elif source_status == "DRAFT":
        query = query.filter(measurement_status_expr == "DRAFT")
    query = apply_scope_query_filters(
        query,
        db,
        user,
        project_column=ProjectControlActivityBoqMeasurement.project_code,
        discipline_column=ProjectControlActivityBoqMeasurement.discipline_code,
    )
    query = apply_organization_query_filters(query, db, user, organization_column=PaymentContractItem.organization_id)

    project_code = _upper(query_filters.get("project_code"))
    if project_code:
        query = query.filter(ProjectControlActivityBoqMeasurement.project_code == project_code)
    discipline_code = _upper(query_filters.get("discipline_code"))
    if discipline_code:
        query = query.filter(ProjectControlActivityBoqMeasurement.discipline_code == discipline_code)
    organization_id = int(query_filters.get("organization_id") or 0)
    if organization_id > 0:
        query = query.filter(PaymentContractItem.organization_id == organization_id)
    organization_ids = [
        int(item)
        for item in str(query_filters.get("organization_ids") or "").replace(";", ",").split(",")
        if item.strip().isdigit()
    ]
    if organization_ids:
        query = query.filter(PaymentContractItem.organization_id.in_(organization_ids))
    organization_contract_id = int(query_filters.get("organization_contract_id") or 0)
    if organization_contract_id > 0:
        query = query.filter(PaymentContractItem.organization_contract_id == organization_contract_id)
    payment_contract_item_id = int(query_filters.get("payment_contract_item_id") or 0)
    if payment_contract_item_id > 0:
        query = query.filter(PaymentContractItem.id == payment_contract_item_id)

    date_from = _date_start(query_filters.get("date_from") or query_filters.get("period_from"))
    if date_from:
        query = query.filter(_source_verified_at_expr() >= date_from)
    date_to = _date_end(query_filters.get("date_to") or query_filters.get("period_to"))
    if date_to:
        query = query.filter(_source_verified_at_expr() <= date_to)

    search = _norm(query_filters.get("search"))
    if search:
        like = f"%{search}%"
        query = query.filter(
            or_(
                ProjectControlActivityBoqMeasurement.measurement_key.ilike(like),
                ProjectControlActivityBoqMeasurement.activity_code.ilike(like),
                ProjectControlActivityBoqMeasurement.activity_title.ilike(like),
                PaymentContractItem.item_code.ilike(like),
                PaymentContractItem.title.ilike(like),
                Organization.name.ilike(like),
                OrganizationContract.contract_number.ilike(like),
                OrganizationContract.subject.ilike(like),
            )
        )

    return query.order_by(
        PaymentContractItem.project_code.asc(),
        PaymentContractItem.organization_contract_id.asc(),
        PaymentContractItem.sort_order.asc(),
        PaymentContractItem.item_code.asc(),
        ProjectControlActivityBoqMeasurement.measurement_key.asc(),
    )


def _reserved_source_map(db: Session, filters: dict[str, Any] | None = None) -> dict[str, dict[str, Any]]:
    query_filters = dict(filters or {})
    query = (
        db.query(
            PaymentStatementLineSource.project_code,
            PaymentStatementLineSource.discipline_code,
            PaymentStatementLineSource.measurement_key,
            PaymentStatementLineSource.payment_contract_item_id,
            PaymentStatement.id.label("statement_id"),
            PaymentStatement.statement_no,
            PaymentStatement.status_code,
        )
        .join(PaymentStatementLine, PaymentStatementLine.id == PaymentStatementLineSource.statement_line_id)
        .join(PaymentStatement, PaymentStatement.id == PaymentStatementLine.statement_id)
        .filter(PaymentStatement.status_code.in_(ACTIVE_STATEMENT_STATUSES))
    )
    project_code = _upper(query_filters.get("project_code"))
    if project_code:
        query = query.filter(PaymentStatementLineSource.project_code == project_code)
    discipline_code = _upper(query_filters.get("discipline_code"))
    if discipline_code:
        query = query.filter(PaymentStatementLineSource.discipline_code == discipline_code)
    organization_contract_id = int(query_filters.get("organization_contract_id") or 0)
    if organization_contract_id > 0:
        query = query.filter(PaymentStatement.organization_contract_id == organization_contract_id)
    payment_contract_item_id = int(query_filters.get("payment_contract_item_id") or 0)
    if payment_contract_item_id > 0:
        query = query.filter(PaymentStatementLineSource.payment_contract_item_id == payment_contract_item_id)

    reserved: dict[str, dict[str, Any]] = {}
    for row in query.all():
        key = _source_key(row.project_code, row.discipline_code, row.measurement_key, row.payment_contract_item_id)
        reserved[key] = {
            "statement_id": int(row.statement_id or 0),
            "statement_no": _norm(row.statement_no) or None,
            "status_code": _statement_status(row.status_code),
        }
    return reserved


def _active_pms_rule_map(db: Session, item_ids: set[int]) -> dict[int, list[PaymentContractItemPmsRule]]:
    safe_ids = {int(item_id) for item_id in item_ids if int(item_id or 0) > 0}
    if not safe_ids:
        return {}
    rows = (
        db.query(PaymentContractItemPmsRule)
        .filter(
            PaymentContractItemPmsRule.payment_contract_item_id.in_(safe_ids),
            PaymentContractItemPmsRule.is_active == True,
        )
        .order_by(
            PaymentContractItemPmsRule.payment_contract_item_id.asc(),
            PaymentContractItemPmsRule.unlock_step_sort_order.asc(),
            PaymentContractItemPmsRule.id.asc(),
        )
        .all()
    )
    out: dict[int, list[PaymentContractItemPmsRule]] = {}
    for row in rows:
        out.setdefault(int(row.payment_contract_item_id or 0), []).append(row)
    return out


def _source_activity_pms_mapping(
    db: Session,
    *,
    project_code: str | None,
    activity_code: str | None,
    payment_contract_item_id: int | None,
    cache: dict[tuple[str, str, int], SiteLogActivityPmsMapping | None] | None = None,
) -> SiteLogActivityPmsMapping | None:
    project = _upper(project_code)
    activity = _upper(activity_code)
    item_id = int(payment_contract_item_id or 0)
    if not project or not activity or item_id <= 0:
        return None
    key = (project, activity, item_id)
    if cache is not None and key in cache:
        return cache[key]
    row = (
        db.query(SiteLogActivityCatalog)
        .options(
            joinedload(SiteLogActivityCatalog.pms_mapping).joinedload(SiteLogActivityPmsMapping.template),
            joinedload(SiteLogActivityCatalog.pms_mapping).selectinload(SiteLogActivityPmsMapping.steps),
        )
        .outerjoin(
            SiteLogActivityPaymentItem,
            SiteLogActivityPaymentItem.activity_catalog_id == SiteLogActivityCatalog.id,
        )
        .filter(
            SiteLogActivityCatalog.project_code == project,
            func.upper(SiteLogActivityCatalog.activity_code) == activity,
            or_(
                SiteLogActivityCatalog.payment_contract_item_id == item_id,
                SiteLogActivityPaymentItem.payment_contract_item_id == item_id,
            ),
        )
        .order_by(SiteLogActivityCatalog.id.asc())
        .first()
    )
    mapping = getattr(row, "pms_mapping", None) if row is not None else None
    if cache is not None:
        cache[key] = mapping
    return mapping


def _mapping_step_info(mapping: SiteLogActivityPmsMapping | None, step_code: str | None) -> dict[str, Any] | None:
    target = _upper(step_code)
    if not mapping or not target:
        return None
    for step in sorted(getattr(mapping, "steps", []) or [], key=lambda item: (int(getattr(item, "sort_order", 0) or 0), int(getattr(item, "id", 0) or 0))):
        if _upper(getattr(step, "step_code", None)) == target:
            return {
                "step_code": target,
                "step_title": _norm(getattr(step, "step_title", None)) or None,
                "sort_order": int(getattr(step, "sort_order", 0) or 0),
            }
    return None


def _evaluate_pms_gate(
    rules: list[PaymentContractItemPmsRule],
    *,
    mapping: SiteLogActivityPmsMapping | None,
    supervisor_step_code: str | None,
    supervisor_step_title: str | None,
    consumed: bool = False,
) -> PmsGateResult:
    template = getattr(mapping, "template", None) if mapping is not None else None
    mapping_id = int(getattr(mapping, "id", 0) or 0) or None
    template_id = int(getattr(mapping, "template_id", 0) or 0) if mapping is not None else 0
    template_code = _upper(getattr(mapping, "template_code", None)) or None
    template_title = _norm(getattr(mapping, "template_title", None)) or None
    template_version = int(getattr(mapping, "snapshot_version", 0) or getattr(template, "version", 0) or 0) or None
    step_code = _upper(supervisor_step_code) or None
    step_info = _mapping_step_info(mapping, step_code)
    step_title = _norm(supervisor_step_title) or (step_info or {}).get("step_title") or None
    current_sort_order = (step_info or {}).get("sort_order")

    if consumed:
        return PmsGateResult(
            pms_rule_id=None,
            pms_mapping_id=mapping_id,
            pms_template_code=template_code,
            pms_template_title=template_title,
            pms_template_version=template_version,
            pms_step_code=step_code,
            pms_step_title=step_title,
            pms_gate_status="CONSUMED",
        )
    if not rules:
        return PmsGateResult(
            pms_rule_id=None,
            pms_mapping_id=mapping_id,
            pms_template_code=template_code,
            pms_template_title=template_title,
            pms_template_version=template_version,
            pms_step_code=step_code,
            pms_step_title=step_title,
            pms_gate_status="NO_RULE",
        )
    if not mapping_id or not template_code or not step_code:
        return PmsGateResult(
            pms_rule_id=None,
            pms_mapping_id=mapping_id,
            pms_template_code=template_code,
            pms_template_title=template_title,
            pms_template_version=template_version,
            pms_step_code=step_code,
            pms_step_title=step_title,
            pms_gate_status="MISSING_PMS",
        )

    for rule in rules:
        rule_template_id = int(rule.pms_template_id or 0)
        rule_template_code = _upper(rule.pms_template_code)
        same_template = (rule_template_id > 0 and rule_template_id == template_id) or (
            bool(rule_template_code) and rule_template_code == template_code
        )
        if not same_template:
            continue
        unlock_code = _upper(rule.unlock_step_code)
        unlock_sort_order = int(rule.unlock_step_sort_order) if rule.unlock_step_sort_order is not None else None
        code_match = bool(unlock_code and step_code == unlock_code)
        order_match = (
            current_sort_order is not None
            and unlock_sort_order is not None
            and int(current_sort_order) >= int(unlock_sort_order)
        )
        if code_match or order_match:
            return PmsGateResult(
                pms_rule_id=int(rule.id or 0) or None,
                pms_mapping_id=mapping_id,
                pms_template_code=template_code,
                pms_template_title=template_title,
                pms_template_version=template_version,
                pms_step_code=step_code,
                pms_step_title=step_title,
                pms_gate_status="UNLOCKED",
            )

    return PmsGateResult(
        pms_rule_id=None,
        pms_mapping_id=mapping_id,
        pms_template_code=template_code,
        pms_template_title=template_title,
        pms_template_version=template_version,
        pms_step_code=step_code,
        pms_step_title=step_title,
        pms_gate_status="NOT_UNLOCKED",
    )


def _payment_sources(
    db: Session,
    user: User,
    *,
    filters: dict[str, Any] | None = None,
    include_reserved: bool = False,
    source_keys: list[str] | None = None,
) -> list[PaymentSource]:
    wanted_keys = {_norm(key) for key in (source_keys or []) if _norm(key)}
    source_status_filter = _source_filter((filters or {}).get("source_status"))
    reserved = _reserved_source_map(db, filters)
    source_query_filters = dict(filters or {})
    if include_reserved and source_status_filter == "READY":
        source_query_filters["source_status"] = "ALL"
    query_rows = _source_query(db, user, source_query_filters).all()
    active_rules = _active_pms_rule_map(
        db,
        {int(getattr(row, "payment_contract_item_id", 0) or 0) for row in query_rows},
    )
    pms_mapping_cache: dict[tuple[str, str, int], SiteLogActivityPmsMapping | None] = {}
    sources: list[PaymentSource] = []
    for row in query_rows:
        key = _source_key(row.project_code, row.discipline_code, row.measurement_key, row.payment_contract_item_id)
        if wanted_keys and key not in wanted_keys:
            continue
        reservation = reserved.get(key)
        quantity = _safe_float(row.quantity)
        source_status = _source_status(row.measurement_status, quantity, reservation)
        item_id = int(row.payment_contract_item_id or 0)
        mapping = _source_activity_pms_mapping(
            db,
            project_code=row.project_code,
            activity_code=row.activity_code,
            payment_contract_item_id=item_id,
            cache=pms_mapping_cache,
        )
        pms_gate = _evaluate_pms_gate(
            active_rules.get(item_id, []),
            mapping=mapping,
            supervisor_step_code=getattr(row, "supervisor_pms_step_code", None),
            supervisor_step_title=getattr(row, "supervisor_pms_step_title", None),
            consumed=bool(reservation),
        )
        is_draft_ready = _is_draft_ready(source_status, quantity) and pms_gate.pms_gate_status in PMS_DRAFTABLE_GATE_STATUSES
        if source_status_filter == "READY" and source_status != "READY":
            if not (include_reserved and source_status == "RESERVED"):
                continue
        if source_status_filter == "RESERVED" and source_status != "RESERVED":
            continue
        if source_status_filter == "MEASURED" and source_status != "MEASURED":
            continue
        if source_status_filter == "MISSING_QUANTITY" and source_status != "MISSING_QUANTITY":
            continue
        if source_status_filter == "DRAFT" and source_status != "DRAFT":
            continue
        if source_status_filter == "REVIEW" and pms_gate.pms_gate_status not in PMS_REVIEW_GATE_STATUSES:
            continue
        if source_status_filter in {"READY", "MEASURED"} and pms_gate.pms_gate_status not in PMS_DRAFTABLE_GATE_STATUSES:
            if not (include_reserved and source_status == "RESERVED"):
                continue
        if reservation and not include_reserved and source_status_filter not in {"RESERVED", "ALL"}:
            continue
        unit_rate = _safe_round(row.unit_rate)
        gross_amount = round(quantity * unit_rate, 2) if quantity is not None and unit_rate is not None else None
        sources.append(
            PaymentSource(
                source_key=key,
                boq_measurement_id=int(row.boq_measurement_id or 0),
                measurement_state_id=int(row.measurement_state_id or 0),
                project_code=_upper(row.project_code),
                discipline_code=_upper(row.discipline_code) or "GENERAL",
                measurement_key=_norm(row.measurement_key),
                work_package=_norm(row.work_package) or None,
                activity_code=_upper(row.activity_code) or None,
                activity_title=_norm(row.activity_title) or None,
                organization_id=int(row.organization_id or 0) or None,
                organization_name=_norm(row.organization_name) or None,
                organization_contract_id=int(row.organization_contract_id or 0) or None,
                contract_number=_norm(row.contract_number) or None,
                contract_subject=_norm(row.contract_subject) or None,
                payment_contract_item_id=item_id,
                payment_item_code=_upper(row.payment_item_code) or None,
                payment_item_title=_norm(row.payment_item_title) or None,
                payment_unit=_norm(row.payment_unit) or None,
                contract_quantity=_safe_round(row.contract_quantity),
                unit_rate=unit_rate,
                quantity=round(quantity, 2) if quantity is not None else None,
                gross_amount=gross_amount,
                measurement_status=_upper(row.measurement_status) or "DRAFT",
                qc_status=_upper(row.qc_status) or None,
                source_status=source_status,
                is_draft_ready=is_draft_ready,
                verified_at=row.verified_at if isinstance(row.verified_at, datetime) else None,
                verified_by_user_id=int(row.verified_by_user_id or 0) or None,
                pms_rule_id=pms_gate.pms_rule_id,
                pms_mapping_id=pms_gate.pms_mapping_id,
                pms_template_code=pms_gate.pms_template_code,
                pms_template_title=pms_gate.pms_template_title,
                pms_template_version=pms_gate.pms_template_version,
                pms_step_code=pms_gate.pms_step_code,
                pms_step_title=pms_gate.pms_step_title,
                pms_gate_status=pms_gate.pms_gate_status,
                reserved_statement_id=reservation.get("statement_id") if reservation else None,
                reserved_statement_no=reservation.get("statement_no") if reservation else None,
                reserved_status_code=reservation.get("status_code") if reservation else None,
            )
        )
    return sources


def _serialize_source(source: PaymentSource) -> dict[str, Any]:
    return {
        "source_key": source.source_key,
        "boq_measurement_id": source.boq_measurement_id,
        "measurement_state_id": source.measurement_state_id,
        "project_code": source.project_code,
        "discipline_code": source.discipline_code,
        "measurement_key": source.measurement_key,
        "work_package": source.work_package,
        "activity_code": source.activity_code,
        "activity_title": source.activity_title,
        "organization_id": source.organization_id,
        "organization_name": source.organization_name,
        "organization_contract_id": source.organization_contract_id,
        "contract_number": source.contract_number,
        "contract_subject": source.contract_subject,
        "payment_contract_item_id": source.payment_contract_item_id,
        "payment_item_code": source.payment_item_code,
        "payment_item_title": source.payment_item_title,
        "payment_unit": source.payment_unit,
        "contract_quantity": source.contract_quantity,
        "unit_rate": source.unit_rate,
        "quantity": source.quantity,
        "gross_amount": source.gross_amount,
        "measurement_status": source.measurement_status,
        "qc_status": source.qc_status,
        "source_status": source.source_status,
        "is_draft_ready": bool(source.is_draft_ready),
        "verified_at": _to_iso(source.verified_at),
        "pms_rule_id": source.pms_rule_id,
        "pms_mapping_id": source.pms_mapping_id,
        "pms_template_code": source.pms_template_code,
        "pms_template_title": source.pms_template_title,
        "pms_template_version": source.pms_template_version,
        "pms_step_code": source.pms_step_code,
        "pms_step_title": source.pms_step_title,
        "pms_gate_status": source.pms_gate_status,
        "reserved_statement_id": source.reserved_statement_id,
        "reserved_statement_no": source.reserved_statement_no,
        "reserved_status_code": source.reserved_status_code,
        "warnings": ",".join(_source_warnings(source)),
    }


def _source_warnings(source: PaymentSource) -> list[str]:
    warnings: list[str] = []
    if source.unit_rate is None:
        warnings.append("MISSING_RATE")
    if source.contract_quantity is not None and source.quantity is not None and source.quantity > float(source.contract_quantity):
        warnings.append("OVER_CONTRACT_QUANTITY")
    if source.reserved_statement_id:
        warnings.append("RESERVED")
    if source.source_status == "MEASURED":
        warnings.append("PENDING_VERIFY")
    if source.source_status == "MISSING_QUANTITY":
        warnings.append("MISSING_VERIFIED_QUANTITY")
    if source.pms_gate_status == "MISSING_PMS":
        warnings.append("MISSING_PMS")
    if source.pms_gate_status == "NOT_UNLOCKED":
        warnings.append("PMS_NOT_UNLOCKED")
    return warnings


def list_eligible_lines(
    db: Session,
    user: User,
    *,
    filters: dict[str, Any] | None = None,
    include_reserved: bool = False,
) -> dict[str, Any]:
    source_status = _source_filter((filters or {}).get("source_status"))
    sources = _payment_sources(db, user, filters=filters, include_reserved=include_reserved)
    rows = [_serialize_source(source) for source in sources]
    warnings = [code for row in rows for code in str(row.get("warnings") or "").split(",") if code]
    by_source_status: dict[str, int] = {}
    by_pms_gate_status: dict[str, int] = {}
    for row in rows:
        status = _upper(row.get("source_status")) or "READY"
        by_source_status[status] = by_source_status.get(status, 0) + 1
        pms_status = _upper(row.get("pms_gate_status")) or "NO_RULE"
        by_pms_gate_status[pms_status] = by_pms_gate_status.get(pms_status, 0) + 1
    return {
        "ok": True,
        "data": rows,
        "summary": {
            "source_status": source_status,
            "total": len(rows),
            "source_count": len(rows),
            "quantity": round(sum(float(row.get("quantity") or 0) for row in rows), 2),
            "gross_amount": round(sum(float(row.get("gross_amount") or 0) for row in rows if row.get("gross_amount") is not None), 2),
            "warning_count": len(warnings),
            "missing_rate_count": len([code for code in warnings if code == "MISSING_RATE"]),
            "reserved_count": len([row for row in rows if row.get("reserved_statement_id")]),
            "ready_count": len([row for row in rows if row.get("is_draft_ready") is True]),
            "by_source_status": by_source_status,
            "by_pms_gate_status": by_pms_gate_status,
        },
    }


def contract_hub_payload(db: Session, user: User, *, filters: dict[str, Any] | None = None) -> dict[str, Any]:
    query_filters = dict(filters or {})
    item_query = (
        db.query(PaymentContractItem)
        .options(
            joinedload(PaymentContractItem.organization),
            joinedload(PaymentContractItem.organization_contract),
            selectinload(PaymentContractItem.pms_rules),
        )
        .filter(PaymentContractItem.is_active == True)
    )
    item_query = apply_scope_query_filters(item_query, db, user, project_column=PaymentContractItem.project_code)
    item_query = apply_organization_query_filters(item_query, db, user, organization_column=PaymentContractItem.organization_id)
    if _upper(query_filters.get("project_code")):
        item_query = item_query.filter(PaymentContractItem.project_code == _upper(query_filters.get("project_code")))
    if int(query_filters.get("organization_id") or 0) > 0:
        item_query = item_query.filter(PaymentContractItem.organization_id == int(query_filters.get("organization_id") or 0))
    if int(query_filters.get("organization_contract_id") or 0) > 0:
        item_query = item_query.filter(
            PaymentContractItem.organization_contract_id == int(query_filters.get("organization_contract_id") or 0)
        )

    items = item_query.order_by(
        PaymentContractItem.project_code.asc(),
        PaymentContractItem.organization_contract_id.asc(),
        PaymentContractItem.sort_order.asc(),
        PaymentContractItem.item_code.asc(),
    ).all()
    sources = _payment_sources(db, user, filters=query_filters, include_reserved=True)
    source_by_item: dict[int, list[PaymentSource]] = {}
    for source in sources:
        source_by_item.setdefault(source.payment_contract_item_id, []).append(source)

    rows: list[dict[str, Any]] = []
    for item in items:
        item_id = int(item.id or 0)
        item_sources = source_by_item.get(item_id, [])
        available_sources = [source for source in item_sources if not source.reserved_statement_id]
        reserved_sources = [source for source in item_sources if source.reserved_statement_id]
        contract_quantity = _safe_round(item.contract_quantity)
        unit_rate = _safe_round(item.unit_rate)
        verified_quantity = round(sum(float(source.quantity or 0) for source in item_sources), 2)
        available_quantity = round(sum(float(source.quantity or 0) for source in available_sources), 2)
        gross_amount = round(
            sum(float(source.gross_amount or 0) for source in item_sources if source.gross_amount is not None),
            2,
        )
        remaining_quantity = (
            round(float(contract_quantity) - float(verified_quantity), 2)
            if contract_quantity is not None
            else None
        )
        rows.append(
            {
                "project_code": _upper(item.project_code),
                "organization_id": int(item.organization_id or 0) or None,
                "organization_name": _norm(getattr(getattr(item, "organization", None), "name", None)) or None,
                "organization_contract_id": int(item.organization_contract_id or 0) or None,
                "contract_number": _norm(getattr(getattr(item, "organization_contract", None), "contract_number", None))
                or None,
                "contract_subject": _norm(getattr(getattr(item, "organization_contract", None), "subject", None))
                or None,
                "payment_contract_item_id": item_id,
                "payment_item_code": _upper(item.item_code),
                "payment_item_title": _norm(item.title),
                "payment_unit": _norm(item.unit) or None,
                "contract_quantity": contract_quantity,
                "unit_rate": unit_rate,
                "contract_amount": (
                    round(float(contract_quantity) * float(unit_rate), 2)
                    if contract_quantity is not None and unit_rate is not None
                    else None
                ),
                "verified_quantity": verified_quantity,
                "available_quantity": available_quantity,
                "reserved_quantity": round(sum(float(source.quantity or 0) for source in reserved_sources), 2),
                "remaining_quantity": remaining_quantity,
                "gross_amount": gross_amount,
                "source_count": len(item_sources),
                "available_source_count": len(available_sources),
                "reserved_source_count": len(reserved_sources),
                "warning_count": sum(len(_source_warnings(source)) for source in item_sources),
                "pms_rule_count": len(
                    [rule for rule in (getattr(item, "pms_rules", []) or []) if bool(getattr(rule, "is_active", False))]
                ),
                "pms_template_codes": sorted(
                    {
                        _upper(getattr(rule, "pms_template_code", None))
                        for rule in (getattr(item, "pms_rules", []) or [])
                        if bool(getattr(rule, "is_active", False)) and _upper(getattr(rule, "pms_template_code", None))
                    }
                ),
            }
        )

    return {
        "ok": True,
        "data": rows,
        "summary": {
            "total": len(rows),
            "boq_item_count": len(rows),
            "source_count": sum(int(row.get("source_count") or 0) for row in rows),
            "available_source_count": sum(int(row.get("available_source_count") or 0) for row in rows),
            "contract_amount": round(sum(float(row.get("contract_amount") or 0) for row in rows), 2),
            "gross_amount": round(sum(float(row.get("gross_amount") or 0) for row in rows), 2),
            "available_quantity": round(sum(float(row.get("available_quantity") or 0) for row in rows), 2),
            "warning_count": sum(int(row.get("warning_count") or 0) for row in rows),
        },
    }


def _next_statement_no(project_code: str, contract_id: int | None) -> str:
    stamp = datetime.utcnow().strftime("%Y%m%d%H%M%S")
    suffix = uuid4().hex[:6].upper()
    return f"SV-{_upper(project_code) or 'PRJ'}-{int(contract_id or 0)}-{stamp}-{suffix}"


def _previous_quantity_for_item(db: Session, item_id: int) -> float:
    value = (
        db.query(
            func.coalesce(
                func.sum(
                    func.coalesce(
                        PaymentStatementLine.period_quantity,
                        PaymentStatementLine.consultant_verified_quantity,
                        PaymentStatementLine.contractor_period_quantity,
                        0.0,
                    )
                ),
                0.0,
            )
        )
        .join(PaymentStatement, PaymentStatement.id == PaymentStatementLine.statement_id)
        .filter(
            PaymentStatement.status_code.in_(ACTIVE_STATEMENT_STATUSES),
            PaymentStatementLine.payment_contract_item_id == item_id,
        )
        .scalar()
    )
    return round(float(value or 0), 2)


def create_statement(
    db: Session,
    user: User,
    *,
    payload: dict[str, Any],
) -> dict[str, Any]:
    filters = dict(payload.get("filters") or {})
    for key in ("project_code", "organization_id", "organization_contract_id", "date_from", "date_to"):
        if payload.get(key) not in (None, ""):
            filters[key] = payload.get(key)
    source_keys = [str(item or "").strip() for item in payload.get("source_keys") or [] if str(item or "").strip()]
    sources = [
        source
        for source in _payment_sources(db, user, filters=filters, include_reserved=False, source_keys=source_keys)
        if source.is_draft_ready
    ]
    if source_keys and len({source.source_key for source in sources}) != len(set(source_keys)):
        raise HTTPException(
            status_code=400,
            detail="Some selected payment sources are no longer draft-ready or are blocked by PMS unlock rules.",
        )
    if not sources:
        raise HTTPException(status_code=400, detail="No draft-ready, unreserved payment sources are eligible for this statement.")

    project_codes = {source.project_code for source in sources}
    contract_ids = {int(source.organization_contract_id or 0) for source in sources}
    if len(project_codes) != 1 or len(contract_ids) != 1:
        raise HTTPException(status_code=400, detail="A payment statement must be created for one project and one contract.")

    project_code = next(iter(project_codes))
    contract_id = next(iter(contract_ids)) or None
    organization_ids = {int(source.organization_id or 0) for source in sources if int(source.organization_id or 0) > 0}
    organization_id = next(iter(organization_ids)) if len(organization_ids) == 1 else None
    period_from = _date_start(payload.get("period_from") or filters.get("date_from"))
    period_to = _date_end(payload.get("period_to") or filters.get("date_to"))
    now = datetime.utcnow()
    statement = PaymentStatement(
        statement_no=_norm(payload.get("statement_no")) or _next_statement_no(project_code, contract_id),
        project_code=project_code,
        organization_id=organization_id,
        organization_contract_id=contract_id,
        period_from=period_from,
        period_to=period_to,
        status_code="DRAFT",
        note=_norm(payload.get("note")) or None,
        created_at=now,
        updated_at=now,
    )
    db.add(statement)
    db.flush()

    sources_by_item: dict[int, list[PaymentSource]] = {}
    for source in sources:
        sources_by_item.setdefault(source.payment_contract_item_id, []).append(source)

    gross_values: list[float] = []
    for index, (item_id, item_sources) in enumerate(sorted(sources_by_item.items()), start=1):
        first = item_sources[0]
        previous_quantity = _previous_quantity_for_item(db, item_id)
        period_quantity = round(sum(float(source.quantity or 0) for source in item_sources), 2)
        cumulative_quantity = round(previous_quantity + period_quantity, 2)
        period_amount = (
            round(sum(float(source.gross_amount or 0) for source in item_sources), 2)
            if first.unit_rate is not None
            else None
        )
        cumulative_amount = (
            round(cumulative_quantity * float(first.unit_rate), 2) if first.unit_rate is not None else None
        )
        if period_amount is not None:
            gross_values.append(period_amount)
        line = PaymentStatementLine(
            statement_id=int(statement.id or 0),
            payment_contract_item_id=item_id,
            activity_code=first.activity_code,
            activity_title=first.activity_title,
            item_code=first.payment_item_code,
            item_title=first.payment_item_title,
            unit=first.payment_unit,
            contract_quantity=first.contract_quantity,
            unit_rate=first.unit_rate,
            contractor_cumulative_quantity=cumulative_quantity,
            contractor_period_quantity=period_quantity,
            consultant_verified_quantity=period_quantity,
            previous_cumulative_quantity=previous_quantity,
            period_quantity=period_quantity,
            cumulative_quantity=cumulative_quantity,
            period_gross_amount=period_amount,
            cumulative_gross_amount=cumulative_amount,
            source_count=len(item_sources),
            gross_amount=period_amount,
            sort_order=index,
            created_at=now,
            updated_at=now,
        )
        db.add(line)
        db.flush()
        for source in item_sources:
            db.add(
                PaymentStatementLineSource(
                    statement_line_id=int(line.id or 0),
                    boq_measurement_id=source.boq_measurement_id,
                    measurement_state_id=source.measurement_state_id,
                    project_code=source.project_code,
                    discipline_code=source.discipline_code,
                    measurement_key=source.measurement_key,
                    work_package=source.work_package,
                    activity_code=source.activity_code,
                    activity_title=source.activity_title,
                    payment_contract_item_id=source.payment_contract_item_id,
                    pms_rule_id=source.pms_rule_id,
                    pms_mapping_id=source.pms_mapping_id,
                    pms_template_code=source.pms_template_code,
                    pms_template_title=source.pms_template_title,
                    pms_template_version=source.pms_template_version,
                    pms_step_code=source.pms_step_code,
                    pms_step_title=source.pms_step_title,
                    pms_gate_status=source.pms_gate_status,
                    supervisor_approved_quantity=source.quantity,
                    unit_rate=source.unit_rate,
                    gross_amount=source.gross_amount,
                    verified_at=source.verified_at,
                    verified_by_user_id=source.verified_by_user_id,
                    created_at=now,
                )
            )
    statement.gross_amount = round(sum(gross_values), 2)
    statement.updated_at = now
    db.commit()
    return {"ok": True, "data": get_statement(db, user, int(statement.id or 0))["data"]}


def _serialize_line(line: PaymentStatementLine, include_sources: bool = False) -> dict[str, Any]:
    row = {
        "id": int(line.id or 0),
        "payment_contract_item_id": int(line.payment_contract_item_id or 0) or None,
        "activity_code": line.activity_code,
        "activity_title": line.activity_title,
        "item_code": line.item_code,
        "item_title": line.item_title,
        "unit": line.unit,
        "contract_quantity": _safe_round(line.contract_quantity),
        "unit_rate": _safe_round(line.unit_rate),
        "previous_cumulative_quantity": _safe_round(line.previous_cumulative_quantity),
        "period_quantity": _safe_round(line.period_quantity or line.consultant_verified_quantity),
        "cumulative_quantity": _safe_round(line.cumulative_quantity or line.contractor_cumulative_quantity),
        "period_gross_amount": _safe_round(line.period_gross_amount or line.gross_amount),
        "cumulative_gross_amount": _safe_round(line.cumulative_gross_amount),
        "source_count": int(line.source_count or len(getattr(line, "sources", []) or []) or 0),
        "gross_amount": _safe_round(line.gross_amount),
        "note": line.note,
        "sort_order": int(line.sort_order or 0),
    }
    if include_sources:
        row["sources"] = [
            {
                "id": int(source.id or 0),
                "source_key": _source_key(
                    source.project_code,
                    source.discipline_code,
                    source.measurement_key,
                    source.payment_contract_item_id,
                ),
                "boq_measurement_id": int(source.boq_measurement_id or 0) or None,
                "measurement_state_id": int(source.measurement_state_id or 0) or None,
                "project_code": source.project_code,
                "discipline_code": source.discipline_code,
                "measurement_key": source.measurement_key,
                "work_package": source.work_package,
                "activity_code": source.activity_code,
                "activity_title": source.activity_title,
                "payment_contract_item_id": int(source.payment_contract_item_id or 0) or None,
                "pms_rule_id": int(source.pms_rule_id or 0) or None,
                "pms_mapping_id": int(source.pms_mapping_id or 0) or None,
                "pms_template_code": source.pms_template_code,
                "pms_template_title": source.pms_template_title,
                "pms_template_version": int(source.pms_template_version or 0) or None,
                "pms_step_code": source.pms_step_code,
                "pms_step_title": source.pms_step_title,
                "pms_gate_status": source.pms_gate_status,
                "supervisor_approved_quantity": _safe_round(source.supervisor_approved_quantity),
                "unit_rate": _safe_round(source.unit_rate),
                "gross_amount": _safe_round(source.gross_amount),
                "verified_at": _to_iso(source.verified_at),
            }
            for source in sorted(line.sources or [], key=lambda item: int(item.id or 0))
        ]
    return row


def _serialize_statement(statement: PaymentStatement, include_lines: bool = False) -> dict[str, Any]:
    contract = getattr(statement, "organization_contract", None)
    org = getattr(statement, "organization", None)
    row = {
        "id": int(statement.id or 0),
        "statement_no": statement.statement_no,
        "project_code": statement.project_code,
        "organization_id": int(statement.organization_id or 0) or None,
        "organization_name": _norm(getattr(org, "name", None)) or None,
        "organization_contract_id": int(statement.organization_contract_id or 0) or None,
        "contract_number": _norm(getattr(contract, "contract_number", None)) or None,
        "contract_subject": _norm(getattr(contract, "subject", None)) or None,
        "period_from": _to_iso(statement.period_from),
        "period_to": _to_iso(statement.period_to),
        "status_code": _statement_status(statement.status_code),
        "submitted_at": _to_iso(statement.submitted_at),
        "consultant_reviewed_at": _to_iso(statement.consultant_reviewed_at),
        "gross_amount": _safe_round(statement.gross_amount),
        "note": statement.note,
        "created_at": _to_iso(statement.created_at),
        "updated_at": _to_iso(statement.updated_at),
        "line_count": len(getattr(statement, "lines", []) or []),
    }
    if include_lines:
        row["lines"] = [_serialize_line(line, include_sources=True) for line in sorted(statement.lines or [], key=lambda item: int(item.sort_order or 0))]
    return row


def list_statements(db: Session, user: User, *, filters: dict[str, Any] | None = None) -> dict[str, Any]:
    query_filters = dict(filters or {})
    query = db.query(PaymentStatement).options(
        joinedload(PaymentStatement.organization),
        joinedload(PaymentStatement.organization_contract),
        selectinload(PaymentStatement.lines),
    )
    query = apply_scope_query_filters(query, db, user, project_column=PaymentStatement.project_code)
    query = apply_organization_query_filters(query, db, user, organization_column=PaymentStatement.organization_id)
    if _upper(query_filters.get("project_code")):
        query = query.filter(PaymentStatement.project_code == _upper(query_filters.get("project_code")))
    if int(query_filters.get("organization_id") or 0) > 0:
        query = query.filter(PaymentStatement.organization_id == int(query_filters.get("organization_id") or 0))
    if int(query_filters.get("organization_contract_id") or 0) > 0:
        query = query.filter(PaymentStatement.organization_contract_id == int(query_filters.get("organization_contract_id") or 0))
    status_code = _upper(query_filters.get("status_code"))
    if status_code:
        query = query.filter(PaymentStatement.status_code == status_code)
    rows = query.order_by(PaymentStatement.created_at.desc(), PaymentStatement.id.desc()).limit(500).all()
    return {
        "ok": True,
        "data": [_serialize_statement(row) for row in rows],
        "summary": {
            "total": len(rows),
            "gross_amount": round(sum(float(row.gross_amount or 0) for row in rows), 2),
            "draft": len([row for row in rows if _statement_status(row.status_code) == "DRAFT"]),
            "submitted": len([row for row in rows if _statement_status(row.status_code) == "SUBMITTED"]),
            "approved": len([row for row in rows if _statement_status(row.status_code) == "APPROVED"]),
            "cancelled": len([row for row in rows if _statement_status(row.status_code) == "CANCELLED"]),
        },
    }


def get_statement(db: Session, user: User, statement_id: int) -> dict[str, Any]:
    query = (
        db.query(PaymentStatement)
        .options(
            joinedload(PaymentStatement.organization),
            joinedload(PaymentStatement.organization_contract),
            selectinload(PaymentStatement.lines).selectinload(PaymentStatementLine.sources),
        )
        .filter(PaymentStatement.id == int(statement_id or 0))
    )
    query = apply_scope_query_filters(query, db, user, project_column=PaymentStatement.project_code)
    query = apply_organization_query_filters(query, db, user, organization_column=PaymentStatement.organization_id)
    statement = query.first()
    if not statement:
        raise HTTPException(status_code=404, detail="Payment statement not found.")
    return {"ok": True, "data": _serialize_statement(statement, include_lines=True)}


def _validate_statement_pms_unlock_for_submit(db: Session, statement: PaymentStatement) -> None:
    lines = list(getattr(statement, "lines", []) or [])
    sources = [source for line in lines for source in (getattr(line, "sources", []) or [])]
    active_rules = _active_pms_rule_map(
        db,
        {int(getattr(source, "payment_contract_item_id", 0) or 0) for source in sources},
    )
    pms_mapping_cache: dict[tuple[str, str, int], SiteLogActivityPmsMapping | None] = {}
    errors: list[str] = []
    for source in sources:
        item_id = int(getattr(source, "payment_contract_item_id", 0) or 0)
        rules = active_rules.get(item_id, [])
        measurement_state = getattr(source, "measurement_state", None)
        mapping = _source_activity_pms_mapping(
            db,
            project_code=getattr(source, "project_code", None),
            activity_code=getattr(source, "activity_code", None),
            payment_contract_item_id=item_id,
            cache=pms_mapping_cache,
        )
        result = _evaluate_pms_gate(
            rules,
            mapping=mapping,
            supervisor_step_code=getattr(measurement_state, "supervisor_pms_step_code", None),
            supervisor_step_title=getattr(measurement_state, "supervisor_pms_step_title", None),
            consumed=False,
        )
        if result.pms_gate_status not in PMS_DRAFTABLE_GATE_STATUSES:
            errors.append(
                f"{_norm(getattr(source, 'measurement_key', None)) or source.id}: {result.pms_gate_status}"
            )
            continue
        source.pms_rule_id = result.pms_rule_id
        source.pms_mapping_id = result.pms_mapping_id
        source.pms_template_code = result.pms_template_code
        source.pms_template_title = result.pms_template_title
        source.pms_template_version = result.pms_template_version
        source.pms_step_code = result.pms_step_code
        source.pms_step_title = result.pms_step_title
        source.pms_gate_status = result.pms_gate_status
    if errors:
        raise HTTPException(
            status_code=409,
            detail=f"Payment statement sources are blocked by current PMS unlock rules: {', '.join(errors[:10])}",
        )


def transition_statement(db: Session, user: User, statement_id: int, target: str) -> dict[str, Any]:
    statement = (
        db.query(PaymentStatement)
        .options(
            selectinload(PaymentStatement.lines)
            .selectinload(PaymentStatementLine.sources)
            .joinedload(PaymentStatementLineSource.measurement_state)
        )
        .filter(PaymentStatement.id == int(statement_id or 0))
        .first()
    )
    if not statement:
        raise HTTPException(status_code=404, detail="Payment statement not found.")
    current = _statement_status(statement.status_code)
    target_status = _upper(target)
    now = datetime.utcnow()
    if target_status == "SUBMITTED":
        if current != "DRAFT":
            raise HTTPException(status_code=400, detail="Only DRAFT payment statements can be submitted.")
        _validate_statement_pms_unlock_for_submit(db, statement)
        statement.status_code = "SUBMITTED"
        statement.contractor_submitted_by_id = getattr(user, "id", None)
        statement.submitted_at = now
    elif target_status == "APPROVED":
        if current != "SUBMITTED":
            raise HTTPException(status_code=400, detail="Only SUBMITTED payment statements can be approved.")
        statement.status_code = "APPROVED"
        statement.consultant_reviewed_by_id = getattr(user, "id", None)
        statement.consultant_reviewed_at = now
    elif target_status == "CANCELLED":
        if current == "APPROVED":
            raise HTTPException(status_code=400, detail="Approved payment statements cannot be cancelled.")
        statement.status_code = "CANCELLED"
    elif target_status == "REOPEN_DRAFT":
        if current != "SUBMITTED":
            raise HTTPException(status_code=400, detail="Only SUBMITTED payment statements can be reopened to DRAFT.")
        statement.status_code = "DRAFT"
    else:
        raise HTTPException(status_code=400, detail="Unsupported payment statement transition.")
    statement.updated_at = now
    db.commit()
    return get_statement(db, user, int(statement.id or 0))


def statement_csv_text(db: Session, user: User, statement_id: int) -> str:
    payload = get_statement(db, user, statement_id)["data"]
    out = StringIO()
    columns = [
        ("statement_no", "Statement No"),
        ("status_code", "Status"),
        ("project_code", "Project"),
        ("contract_number", "Contract"),
        ("item_code", "BOQ Code"),
        ("item_title", "BOQ Title"),
        ("unit", "Unit"),
        ("contract_quantity", "Contract Quantity"),
        ("previous_cumulative_quantity", "Previous Cumulative"),
        ("period_quantity", "This Period"),
        ("cumulative_quantity", "Cumulative"),
        ("unit_rate", "Unit Rate"),
        ("period_gross_amount", "Period Amount"),
        ("cumulative_gross_amount", "Cumulative Amount"),
        ("source_count", "Sources"),
        ("pms_template_codes", "PMS Templates"),
        ("pms_step_codes", "PMS Steps"),
        ("pms_gate_statuses", "PMS Gate Statuses"),
    ]
    writer = csv.DictWriter(out, fieldnames=[key for key, _label in columns], extrasaction="ignore")
    writer.writerow({key: label for key, label in columns})
    base = {
        "statement_no": payload.get("statement_no"),
        "status_code": payload.get("status_code"),
        "project_code": payload.get("project_code"),
        "contract_number": payload.get("contract_number"),
    }
    for line in payload.get("lines") or []:
        source_rows = list((line or {}).get("sources") or [])
        pms_template_codes = sorted({_upper(source.get("pms_template_code")) for source in source_rows if _upper(source.get("pms_template_code"))})
        pms_step_codes = sorted({_upper(source.get("pms_step_code")) for source in source_rows if _upper(source.get("pms_step_code"))})
        pms_gate_statuses = sorted({_upper(source.get("pms_gate_status")) for source in source_rows if _upper(source.get("pms_gate_status"))})
        writer.writerow(
            {
                **base,
                **dict(line or {}),
                "pms_template_codes": ";".join(pms_template_codes),
                "pms_step_codes": ";".join(pms_step_codes),
                "pms_gate_statuses": ";".join(pms_gate_statuses),
            }
        )
    return out.getvalue()


def is_payment_source_locked(
    db: Session,
    *,
    project_code: str,
    discipline_code: str,
    measurement_key: str,
) -> bool:
    return (
        db.query(PaymentStatementLineSource.id)
        .join(PaymentStatementLine, PaymentStatementLine.id == PaymentStatementLineSource.statement_line_id)
        .join(PaymentStatement, PaymentStatement.id == PaymentStatementLine.statement_id)
        .filter(
            PaymentStatement.status_code.in_(LOCKING_STATEMENT_STATUSES),
            PaymentStatementLineSource.project_code == _upper(project_code),
            PaymentStatementLineSource.discipline_code == (_upper(discipline_code) or "GENERAL"),
            PaymentStatementLineSource.measurement_key == _norm(measurement_key),
        )
        .first()
        is not None
    )
