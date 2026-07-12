from __future__ import annotations

from dataclasses import dataclass
from math import ceil
from typing import Any

from fastapi import HTTPException
from sqlalchemy import and_, case, func, or_
from sqlalchemy.orm import Session, load_only, selectinload

from app.db.models import (
    Organization,
    OrganizationContract,
    PaymentContractItem,
    PermitQcTemplate,
    PermitQcTemplateAssignment,
    Project,
    SiteLogActivityCatalog,
    SiteLogActivityPaymentItem,
    SiteLogActivityPmsMapping,
    SiteLogActivityPmsStep,
    SiteLogPmsTemplate,
    SiteLogPmsTemplateStep,
)


def _norm(value: Any) -> str:
    return str(value or "").strip()


def _upper(value: Any) -> str:
    return _norm(value).upper()


def _truthy_int(value: Any) -> int | None:
    try:
        number = int(value or 0)
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


@dataclass(frozen=True)
class ActivityCatalogFilters:
    project_code: str | None = None
    organization_id: int | None = None
    organization_contract_id: int | None = None
    pms_status: str | None = None
    pms_template_id: int | None = None
    boq_status: str | None = None
    default_unit: str | None = None
    default_location: str | None = None
    direction_location: str | None = None
    floor: str | None = None
    reference_search: str | None = None
    work_package: str | None = None
    search: str | None = None
    status: str | None = None
    page: int | None = None
    page_size: int | None = None
    sort_by: str | None = None
    sort_dir: str | None = None


def serialize_pms_step(row: SiteLogPmsTemplateStep | SiteLogActivityPmsStep) -> dict[str, Any]:
    return {
        "id": int(getattr(row, "id", 0) or 0),
        "step_code": _upper(getattr(row, "step_code", None)),
        "step_title": _norm(getattr(row, "step_title", None)),
        "weight_pct": float(getattr(row, "weight_pct", 0) or 0),
        "sort_order": int(getattr(row, "sort_order", 0) or 0),
        "is_active": bool(getattr(row, "is_active", False)),
    }


def _active_template_steps(template: SiteLogPmsTemplate) -> list[SiteLogPmsTemplateStep]:
    return [
        step
        for step in sorted(template.steps or [], key=lambda item: (int(item.sort_order or 0), int(item.id or 0)))
        if bool(step.is_active)
    ]


def _template_weight_total(template: SiteLogPmsTemplate) -> float:
    return round(sum(float(step.weight_pct or 0) for step in _active_template_steps(template)), 6)


def serialize_pms_template(row: SiteLogPmsTemplate, *, include_steps: bool = True) -> dict[str, Any]:
    steps = sorted(row.steps or [], key=lambda item: (int(item.sort_order or 0), int(item.id or 0)))
    active_steps = [step for step in steps if bool(step.is_active)]
    payload: dict[str, Any] = {
        "id": int(row.id or 0),
        "code": _upper(row.code),
        "title": _norm(row.title),
        "description": _norm(row.description) or None,
        "version": int(row.version or 1),
        "sort_order": int(row.sort_order or 0),
        "is_active": bool(row.is_active),
        "active_step_count": len(active_steps),
        "weight_total": _template_weight_total(row),
    }
    if include_steps:
        payload["steps"] = [serialize_pms_step(step) for step in steps]
    return payload


def serialize_activity_pms_summary(mapping: SiteLogActivityPmsMapping | None) -> dict[str, Any]:
    if not mapping:
        return {
            "pms_mapping_id": None,
            "pms_template_id": None,
            "pms_template_code": None,
            "pms_template_title": None,
            "pms_snapshot_version": None,
            "pms_template_version": None,
            "pms_status": "none",
            "pms_status_label": "بدون PMS",
            "pms_steps": [],
        }
    template = mapping.template
    template_version = int(getattr(template, "version", None) or mapping.snapshot_version or 1)
    snapshot_version = int(mapping.snapshot_version or 1)
    status = "stale" if template_version != snapshot_version else "mapped"
    steps = [
        serialize_pms_step(step)
        for step in sorted(mapping.steps or [], key=lambda item: (int(item.sort_order or 0), int(item.id or 0)))
        if bool(step.is_active)
    ]
    return {
        "pms_mapping_id": int(mapping.id or 0),
        "pms_template_id": int(mapping.template_id or 0),
        "pms_template_code": _upper(mapping.template_code),
        "pms_template_title": _norm(mapping.template_title),
        "pms_snapshot_version": snapshot_version,
        "pms_template_version": template_version,
        "pms_status": status,
        "pms_status_label": "قدیمی شده" if status == "stale" else "دارای PMS",
        "pms_steps": steps,
    }


def _activity_scope_code(organization_id: int | None, organization_contract_id: int | None) -> str:
    if organization_contract_id:
        return "contract"
    if organization_id:
        return "organization"
    return "project"


def _organization_contract_block_label(block: Any) -> str | None:
    if not block:
        return None
    primary = _norm(getattr(block, "code", None)) or _upper(getattr(block, "project_code", None))
    name = _norm(getattr(block, "name_e", None)) or _norm(getattr(block, "name_p", None))
    if not primary:
        return name or None
    return f"{primary} - {name}" if name else primary


def _serialize_activity_payment_item(item: PaymentContractItem | None) -> dict[str, Any] | None:
    if not item:
        return None
    contract = getattr(item, "organization_contract", None)
    organization = getattr(item, "organization", None)
    return {
        "id": int(item.id or 0),
        "payment_contract_item_id": int(item.id or 0),
        "payment_item_code": _norm(getattr(item, "item_code", None)) or None,
        "payment_item_title": _norm(getattr(item, "title", None)) or None,
        "payment_unit": _norm(getattr(item, "unit", None)) or None,
        "payment_unit_rate": (
            float(getattr(item, "unit_rate", 0))
            if getattr(item, "unit_rate", None) is not None
            else None
        ),
        "payment_contract_quantity": (
            float(getattr(item, "contract_quantity", 0))
            if getattr(item, "contract_quantity", None) is not None
            else None
        ),
        "payment_item_is_active": bool(getattr(item, "is_active", False)),
        "project_code": _upper(getattr(item, "project_code", None)),
        "organization_id": int(getattr(item, "organization_id", 0) or 0) or None,
        "organization_name": _norm(getattr(organization, "name", None)) or None,
        "organization_contract_id": int(getattr(item, "organization_contract_id", 0) or 0) or None,
        "contract_number": _norm(getattr(contract, "contract_number", None)) or None,
        "contract_subject": _norm(getattr(contract, "subject", None)) or None,
    }


def _activity_payment_items(row: SiteLogActivityCatalog) -> list[dict[str, Any]]:
    links = sorted(
        list(getattr(row, "payment_item_links", []) or []),
        key=lambda link: int(getattr(link, "id", 0) or 0),
    )
    items = [
        item
        for item in (_serialize_activity_payment_item(getattr(link, "payment_contract_item", None)) for link in links)
        if item
    ]
    if not items:
        legacy = _serialize_activity_payment_item(getattr(row, "payment_contract_item", None))
        if legacy:
            items.append(legacy)
    return items


def serialize_activity_catalog_row(row: SiteLogActivityCatalog) -> dict[str, Any]:
    contract = row.organization_contract
    payment_item = getattr(row, "payment_contract_item", None)
    payment_items = _activity_payment_items(row)
    primary_payment = payment_items[0] if payment_items else None
    scope_code = _activity_scope_code(row.organization_id, row.organization_contract_id)
    permit_assignments = getattr(row, "_permit_qc_template_assignments", [])
    permit_titles = [
        _norm(item.get("template_name"))
        for item in permit_assignments
        if isinstance(item, dict) and _norm(item.get("template_name"))
    ]
    return {
        "id": int(row.id or 0),
        "project_code": _upper(row.project_code),
        "project_name": _norm(getattr(getattr(row, "project", None), "name_e", None))
        or _norm(getattr(getattr(row, "project", None), "name_p", None))
        or _upper(row.project_code),
        "organization_id": int(row.organization_id or 0) or None,
        "organization_name": _norm(getattr(getattr(row, "organization", None), "name", None)) or None,
        "organization_contract_id": int(row.organization_contract_id or 0) or None,
        "contract_number": _norm(getattr(contract, "contract_number", None)) or None,
        "contract_subject": _norm(getattr(contract, "subject", None)) or None,
        "payment_contract_item_id": int((primary_payment or {}).get("payment_contract_item_id") or row.payment_contract_item_id or 0) or None,
        "payment_item_code": (primary_payment or {}).get("payment_item_code") or _norm(getattr(payment_item, "item_code", None)) or None,
        "payment_item_title": (primary_payment or {}).get("payment_item_title") or _norm(getattr(payment_item, "title", None)) or None,
        "payment_unit": (primary_payment or {}).get("payment_unit") or _norm(getattr(payment_item, "unit", None)) or None,
        "payment_unit_rate": (primary_payment or {}).get("payment_unit_rate"),
        "payment_contract_items": payment_items,
        "payment_contract_item_count": len(payment_items),
        "activity_code": _upper(row.activity_code),
        "activity_title": _norm(row.activity_title),
        "activity_type": _norm(row.activity_type) or None,
        "activity_type_code": _norm(row.activity_type_code) or None,
        "floor": _norm(row.floor) or None,
        "wbs_code": _norm(row.wbs_code) or None,
        "work_package": _norm(row.work_package) or None,
        "default_quantity": float(row.default_quantity) if row.default_quantity is not None else None,
        "default_location": _norm(row.default_location) or None,
        "direction_location": _norm(row.direction_location) or None,
        "default_unit": _norm(row.default_unit) or None,
        "sort_order": int(row.sort_order or 0),
        "is_active": bool(row.is_active),
        "scope_code": scope_code,
        "scope_label": "سطح قرارداد" if scope_code == "contract" else "سطح سازمان" if scope_code == "organization" else "سطح پروژه",
        "permit_qc_template_assignments": permit_assignments,
        "permit_qc_template_title": " / ".join(permit_titles[:2]) if permit_titles else None,
        "permit_qc_template_count": len(permit_assignments),
        **serialize_activity_pms_summary(getattr(row, "pms_mapping", None)),
    }


def activity_catalog_row_or_404(db: Session, item_id: int) -> SiteLogActivityCatalog:
    row = (
        db.query(SiteLogActivityCatalog)
        .options(*_activity_row_options())
        .filter(SiteLogActivityCatalog.id == int(item_id))
        .first()
    )
    if not row:
        raise HTTPException(status_code=404, detail="Activity catalog item not found")
    return row


def _chunks(values: list[int], size: int = 500):
    for index in range(0, len(values), size):
        yield values[index : index + size]


def load_activity_catalog_rows_by_ids(
    db: Session,
    activity_ids: list[int],
    *,
    chunk_size: int = 500,
) -> list[SiteLogActivityCatalog]:
    unique_ids = list(dict.fromkeys(int(item) for item in activity_ids if int(item or 0) > 0))
    if not unique_ids:
        return []
    rows_by_id: dict[int, SiteLogActivityCatalog] = {}
    for chunk in _chunks(unique_ids, max(1, int(chunk_size or 500))):
        rows = (
            db.query(SiteLogActivityCatalog)
            .options(*_activity_row_options())
            .filter(SiteLogActivityCatalog.id.in_(chunk))
            .all()
        )
        rows_by_id.update({int(row.id or 0): row for row in rows})
    return [rows_by_id[item] for item in unique_ids if item in rows_by_id]


def load_activity_catalog_ids(db: Session, filters: ActivityCatalogFilters) -> list[int]:
    rows = (
        _sort_query(_apply_filters(_activity_filter_query(db), filters), filters)
        .with_entities(SiteLogActivityCatalog.id)
        .all()
    )
    return [int(row[0] or 0) for row in rows if int(row[0] or 0) > 0]


def load_pms_templates(db: Session, *, active_only: bool = False) -> list[SiteLogPmsTemplate]:
    query = db.query(SiteLogPmsTemplate).options(selectinload(SiteLogPmsTemplate.steps))
    if active_only:
        query = query.filter(SiteLogPmsTemplate.is_active == True)
    return query.order_by(
        SiteLogPmsTemplate.sort_order.asc(),
        SiteLogPmsTemplate.code.asc(),
        SiteLogPmsTemplate.id.asc(),
    ).all()


def _serialize_permit_assignment_summary(row: PermitQcTemplateAssignment) -> dict[str, Any]:
    template = getattr(row, "template", None)
    return {
        "id": int(row.id or 0),
        "template_id": int(row.template_id or 0),
        "template_code": _upper(getattr(template, "code", None)) or None,
        "template_name": _norm(getattr(template, "name", None)) or None,
        "project_code": _upper(row.project_code) or None,
        "discipline_code": _upper(row.discipline_code) or None,
        "work_package": _upper(row.work_package) or None,
        "priority": int(row.priority or 0),
    }


def _attach_permit_qc_template_summaries(db: Session, rows: list[SiteLogActivityCatalog]) -> None:
    keys = {
        (_upper(row.project_code), _upper(row.work_package))
        for row in rows
        if _upper(row.project_code) and _upper(row.work_package)
    }
    if not keys:
        for row in rows:
            setattr(row, "_permit_qc_template_assignments", [])
        return

    project_codes = {project_code for project_code, _ in keys}
    work_packages = {work_package for _, work_package in keys}
    assignments = (
        db.query(PermitQcTemplateAssignment)
        .join(PermitQcTemplate, PermitQcTemplate.id == PermitQcTemplateAssignment.template_id)
        .options(selectinload(PermitQcTemplateAssignment.template))
        .filter(
            PermitQcTemplateAssignment.is_active == True,
            PermitQcTemplate.is_active == True,
            PermitQcTemplateAssignment.work_package.in_(work_packages),
            or_(
                PermitQcTemplateAssignment.project_code.in_(project_codes),
                PermitQcTemplateAssignment.project_code.is_(None),
            ),
        )
        .order_by(PermitQcTemplateAssignment.priority.desc(), PermitQcTemplateAssignment.id.desc())
        .all()
    )

    for row in rows:
        project_code = _upper(row.project_code)
        work_package = _upper(row.work_package)
        if not project_code or not work_package:
            setattr(row, "_permit_qc_template_assignments", [])
            continue
        organization_id = int(row.organization_id or 0) or None
        contract_id = int(row.organization_contract_id or 0) or None
        matched: list[dict[str, Any]] = []
        for assignment in assignments:
            if _upper(assignment.work_package) != work_package:
                continue
            assignment_project = _upper(assignment.project_code)
            if assignment_project and assignment_project != project_code:
                continue
            assignment_org = int(assignment.contractor_org_id or 0) or None
            if assignment_org and assignment_org != organization_id:
                continue
            assignment_contract = int(assignment.organization_contract_id or 0) or None
            if assignment_contract and assignment_contract != contract_id:
                continue
            matched.append(_serialize_permit_assignment_summary(assignment))
        setattr(row, "_permit_qc_template_assignments", matched[:3])


def _activity_row_options():
    return (
        load_only(
            SiteLogActivityCatalog.id,
            SiteLogActivityCatalog.project_code,
            SiteLogActivityCatalog.organization_id,
            SiteLogActivityCatalog.organization_contract_id,
            SiteLogActivityCatalog.payment_contract_item_id,
            SiteLogActivityCatalog.activity_code,
            SiteLogActivityCatalog.activity_title,
            SiteLogActivityCatalog.activity_type,
            SiteLogActivityCatalog.activity_type_code,
            SiteLogActivityCatalog.floor,
            SiteLogActivityCatalog.wbs_code,
            SiteLogActivityCatalog.work_package,
            SiteLogActivityCatalog.default_quantity,
            SiteLogActivityCatalog.default_location,
            SiteLogActivityCatalog.direction_location,
            SiteLogActivityCatalog.default_unit,
            SiteLogActivityCatalog.sort_order,
            SiteLogActivityCatalog.is_active,
        ),
        selectinload(SiteLogActivityCatalog.project).load_only(Project.code, Project.name_e, Project.name_p),
        selectinload(SiteLogActivityCatalog.organization).load_only(Organization.id, Organization.name, Organization.org_type),
        selectinload(SiteLogActivityCatalog.organization_contract).load_only(
            OrganizationContract.id,
            OrganizationContract.contract_number,
            OrganizationContract.subject,
            OrganizationContract.organization_id,
        ),
        selectinload(SiteLogActivityCatalog.payment_contract_item).load_only(
            PaymentContractItem.id,
            PaymentContractItem.item_code,
            PaymentContractItem.title,
            PaymentContractItem.unit,
            PaymentContractItem.unit_rate,
        ),
        selectinload(SiteLogActivityCatalog.payment_item_links)
        .selectinload(SiteLogActivityPaymentItem.payment_contract_item)
        .load_only(
            PaymentContractItem.id,
            PaymentContractItem.project_code,
            PaymentContractItem.organization_id,
            PaymentContractItem.organization_contract_id,
            PaymentContractItem.item_code,
            PaymentContractItem.title,
            PaymentContractItem.unit,
            PaymentContractItem.contract_quantity,
            PaymentContractItem.unit_rate,
            PaymentContractItem.is_active,
        ),
        selectinload(SiteLogActivityCatalog.pms_mapping)
        .load_only(
            SiteLogActivityPmsMapping.id,
            SiteLogActivityPmsMapping.template_id,
            SiteLogActivityPmsMapping.template_code,
            SiteLogActivityPmsMapping.template_title,
            SiteLogActivityPmsMapping.snapshot_version,
        )
        .selectinload(SiteLogActivityPmsMapping.template)
        .load_only(SiteLogPmsTemplate.id, SiteLogPmsTemplate.code, SiteLogPmsTemplate.title, SiteLogPmsTemplate.version),
        selectinload(SiteLogActivityCatalog.pms_mapping)
        .selectinload(SiteLogActivityPmsMapping.steps)
        .load_only(
            SiteLogActivityPmsStep.id,
            SiteLogActivityPmsStep.step_code,
            SiteLogActivityPmsStep.step_title,
            SiteLogActivityPmsStep.weight_pct,
            SiteLogActivityPmsStep.sort_order,
            SiteLogActivityPmsStep.is_active,
        ),
    )


def _activity_filter_query(db: Session):
    return (
        db.query(SiteLogActivityCatalog)
        .outerjoin(Organization, SiteLogActivityCatalog.organization_id == Organization.id)
        .outerjoin(OrganizationContract, SiteLogActivityCatalog.organization_contract_id == OrganizationContract.id)
        .outerjoin(PaymentContractItem, SiteLogActivityCatalog.payment_contract_item_id == PaymentContractItem.id)
        .outerjoin(
            SiteLogActivityPmsMapping,
            SiteLogActivityPmsMapping.activity_catalog_id == SiteLogActivityCatalog.id,
        )
        .outerjoin(SiteLogPmsTemplate, SiteLogPmsTemplate.id == SiteLogActivityPmsMapping.template_id)
    )


def _apply_filters(query, filters: ActivityCatalogFilters):
    project_code = _upper(filters.project_code) or None
    if project_code:
        query = query.filter(SiteLogActivityCatalog.project_code == project_code)
    if filters.organization_id is not None:
        query = query.filter(SiteLogActivityCatalog.organization_id == int(filters.organization_id))
    if filters.organization_contract_id is not None:
        query = query.filter(SiteLogActivityCatalog.organization_contract_id == int(filters.organization_contract_id))

    status_filter = _norm(filters.status).lower()
    if status_filter == "active":
        query = query.filter(SiteLogActivityCatalog.is_active == True)
    elif status_filter == "inactive":
        query = query.filter(SiteLogActivityCatalog.is_active == False)

    work_package_filter = _norm(filters.work_package)
    if work_package_filter:
        query = query.filter(SiteLogActivityCatalog.work_package.ilike(f"%{work_package_filter}%"))
    unit_filter = _norm(filters.default_unit)
    if unit_filter:
        query = query.filter(SiteLogActivityCatalog.default_unit.ilike(f"%{unit_filter}%"))
    location_filter = _norm(filters.default_location)
    if location_filter:
        query = query.filter(SiteLogActivityCatalog.default_location.ilike(f"%{location_filter}%"))
    direction_filter = _norm(filters.direction_location)
    if direction_filter:
        query = query.filter(SiteLogActivityCatalog.direction_location.ilike(f"%{direction_filter}%"))
    floor_filter = _norm(filters.floor)
    if floor_filter:
        query = query.filter(SiteLogActivityCatalog.floor.ilike(f"%{floor_filter}%"))

    boq_status = _norm(filters.boq_status).lower()
    if boq_status:
        has_boq_condition = or_(
            SiteLogActivityCatalog.payment_contract_item_id.isnot(None),
            SiteLogActivityCatalog.payment_item_links.any(),
        )
        if boq_status in {"with", "with_boq", "has", "has_boq", "linked"}:
            query = query.filter(has_boq_condition)
        elif boq_status in {"none", "without", "without_boq", "no_boq", "missing"}:
            query = query.filter(~has_boq_condition)

    reference_filter = _norm(filters.reference_search)
    if reference_filter:
        like = f"%{reference_filter}%"
        query = query.filter(
            or_(
                Organization.name.ilike(like),
                OrganizationContract.contract_number.ilike(like),
                OrganizationContract.subject.ilike(like),
                SiteLogActivityCatalog.activity_type.ilike(like),
                SiteLogActivityCatalog.activity_type_code.ilike(like),
                SiteLogActivityCatalog.floor.ilike(like),
                SiteLogActivityCatalog.wbs_code.ilike(like),
                SiteLogActivityCatalog.work_package.ilike(like),
                SiteLogActivityCatalog.project_code.ilike(like),
            )
        )

    search = _norm(filters.search)
    if search:
        like = f"%{search}%"
        query = query.filter(
            or_(
                SiteLogActivityCatalog.activity_code.ilike(like),
                SiteLogActivityCatalog.activity_title.ilike(like),
                SiteLogActivityCatalog.activity_type.ilike(like),
                SiteLogActivityCatalog.activity_type_code.ilike(like),
                SiteLogActivityCatalog.floor.ilike(like),
                SiteLogActivityCatalog.wbs_code.ilike(like),
                SiteLogActivityCatalog.work_package.ilike(like),
                SiteLogActivityCatalog.default_unit.ilike(like),
                SiteLogActivityCatalog.default_location.ilike(like),
                SiteLogActivityCatalog.direction_location.ilike(like),
                SiteLogActivityPmsMapping.template_code.ilike(like),
                SiteLogActivityPmsMapping.template_title.ilike(like),
                PaymentContractItem.item_code.ilike(like),
                PaymentContractItem.title.ilike(like),
                SiteLogActivityCatalog.payment_item_links.any(
                    SiteLogActivityPaymentItem.payment_contract_item.has(
                        or_(
                            PaymentContractItem.item_code.ilike(like),
                            PaymentContractItem.title.ilike(like),
                        )
                    )
                ),
                Organization.name.ilike(like),
                OrganizationContract.contract_number.ilike(like),
                OrganizationContract.subject.ilike(like),
            )
        )

    template_filter = _truthy_int(filters.pms_template_id)
    if template_filter:
        query = query.filter(SiteLogActivityPmsMapping.template_id == template_filter)

    pms_status = _norm(filters.pms_status).lower()
    template_version = func.coalesce(SiteLogPmsTemplate.version, SiteLogActivityPmsMapping.snapshot_version, 1)
    if pms_status in {"none", "without", "without_pms"}:
        query = query.filter(SiteLogActivityPmsMapping.id.is_(None))
    elif pms_status in {"mapped", "with", "with_pms"}:
        query = query.filter(SiteLogActivityPmsMapping.id.isnot(None))
    elif pms_status == "stale":
        query = query.filter(
            and_(
                SiteLogActivityPmsMapping.id.isnot(None),
                template_version != SiteLogActivityPmsMapping.snapshot_version,
            )
        )

    return query


def _sort_query(query, filters: ActivityCatalogFilters):
    sort_map = {
        "project_code": SiteLogActivityCatalog.project_code,
        "activity_code": SiteLogActivityCatalog.activity_code,
        "activity_title": SiteLogActivityCatalog.activity_title,
        "work_package": SiteLogActivityCatalog.work_package,
        "sort_order": SiteLogActivityCatalog.sort_order,
        "is_active": SiteLogActivityCatalog.is_active,
        "pms_template": SiteLogActivityPmsMapping.template_code,
        "id": SiteLogActivityCatalog.id,
    }
    sort_key = _norm(filters.sort_by).lower()
    sort_column = sort_map.get(sort_key)
    if sort_column is None:
        return query.order_by(
            SiteLogActivityCatalog.project_code.asc(),
            SiteLogActivityCatalog.sort_order.asc(),
            SiteLogActivityCatalog.activity_code.asc(),
            SiteLogActivityCatalog.id.asc(),
        )
    direction = _norm(filters.sort_dir).lower()
    first = sort_column.desc() if direction == "desc" else sort_column.asc()
    return query.order_by(first, SiteLogActivityCatalog.id.asc())


def _summary_for_query(query) -> dict[str, int]:
    template_version = func.coalesce(SiteLogPmsTemplate.version, SiteLogActivityPmsMapping.snapshot_version, 1)
    stale_condition = and_(
        SiteLogActivityPmsMapping.id.isnot(None),
        template_version != SiteLogActivityPmsMapping.snapshot_version,
    )
    row = (
        query.order_by(None)
        .with_entities(
            func.count(SiteLogActivityCatalog.id),
            func.sum(case((SiteLogActivityCatalog.is_active == True, 1), else_=0)),
            func.sum(case((SiteLogActivityCatalog.is_active == False, 1), else_=0)),
            func.sum(case((SiteLogActivityPmsMapping.id.is_(None), 1), else_=0)),
            func.sum(case((and_(SiteLogActivityPmsMapping.id.isnot(None), ~stale_condition), 1), else_=0)),
            func.sum(case((stale_condition, 1), else_=0)),
            func.max(SiteLogActivityCatalog.sort_order),
        )
        .one()
    )
    total = int(row[0] or 0)
    active = int(row[1] or 0)
    inactive = int(row[2] or 0)
    none = int(row[3] or 0)
    mapped = int(row[4] or 0)
    stale = int(row[5] or 0)
    max_sort_order = int(row[6] or 0)
    return {
        "activity_total": total,
        "active": active,
        "inactive": inactive,
        "max_sort_order": max_sort_order,
        "pms_total": total,
        "mapped": mapped,
        "none": none,
        "stale": stale,
    }


def _pagination(filters: ActivityCatalogFilters, total: int) -> dict[str, int] | None:
    if filters.page is None and filters.page_size is None:
        return None
    page_size = min(max(int(filters.page_size or 50), 1), 500)
    total_pages = max(1, ceil(total / page_size))
    page = min(max(int(filters.page or 1), 1), total_pages)
    start = 0 if total == 0 else (page - 1) * page_size
    return {
        "page": page,
        "page_size": page_size,
        "total": total,
        "total_pages": total_pages,
        "from": 0 if total == 0 else start + 1,
        "to": min(total, start + page_size),
        "offset": start,
    }


def _duplicate_activity_codes(db: Session, *, project_code: str | None = None) -> list[dict[str, Any]]:
    query = db.query(
        SiteLogActivityCatalog.project_code,
        SiteLogActivityCatalog.activity_code,
        func.count(SiteLogActivityCatalog.id).label("row_count"),
    )
    project = _upper(project_code)
    if project:
        query = query.filter(SiteLogActivityCatalog.project_code == project)
    groups = (
        query.group_by(SiteLogActivityCatalog.project_code, SiteLogActivityCatalog.activity_code)
        .having(func.count(SiteLogActivityCatalog.id) > 1)
        .order_by(SiteLogActivityCatalog.project_code.asc(), SiteLogActivityCatalog.activity_code.asc())
        .limit(50)
        .all()
    )
    payload: list[dict[str, Any]] = []
    for group_project, group_code, count in groups:
        rows = (
            db.query(SiteLogActivityCatalog)
            .options(
                selectinload(SiteLogActivityCatalog.organization).load_only(Organization.id, Organization.name),
                selectinload(SiteLogActivityCatalog.organization_contract).load_only(
                    OrganizationContract.id,
                    OrganizationContract.contract_number,
                ),
            )
            .filter(
                SiteLogActivityCatalog.project_code == group_project,
                SiteLogActivityCatalog.activity_code == group_code,
            )
            .order_by(SiteLogActivityCatalog.id.asc())
            .all()
        )
        payload.append(
            {
                "project_code": group_project,
                "activity_code": group_code,
                "count": int(count or 0),
                "ids": [int(row.id or 0) for row in rows if row.id],
                "items": [
                    {
                        "id": int(row.id or 0),
                        "activity_title": row.activity_title,
                        "scope_code": _activity_scope_code(row.organization_id, row.organization_contract_id),
                        "organization_id": row.organization_id,
                        "organization_name": getattr(getattr(row, "organization", None), "name", None),
                        "organization_contract_id": row.organization_contract_id,
                        "contract_number": getattr(getattr(row, "organization_contract", None), "contract_number", None),
                        "is_active": bool(row.is_active),
                    }
                    for row in rows
                ],
            }
        )
    return payload


def _projects_payload(db: Session) -> list[dict[str, Any]]:
    rows = db.query(Project).filter(Project.is_active == True).order_by(Project.code.asc()).all()
    return [{"code": row.code, "name": row.name_e or row.name_p or row.code} for row in rows]


def _organizations_payload(db: Session) -> list[dict[str, Any]]:
    rows = (
        db.query(Organization)
        .options(selectinload(Organization.contracts).selectinload(OrganizationContract.block))
        .filter(Organization.is_active == True)
        .order_by(Organization.name.asc())
        .all()
    )
    return [
        {
            "id": row.id,
            "name": row.name,
            "org_type": row.org_type,
            "contracts": [
                {
                    "id": contract.id,
                    "contract_number": contract.contract_number,
                    "subject": contract.subject,
                    "block_id": contract.block_id,
                    "block_code": getattr(getattr(contract, "block", None), "code", None),
                    "block_project_code": getattr(getattr(contract, "block", None), "project_code", None),
                    "block_label": _organization_contract_block_label(getattr(contract, "block", None)),
                    "sort_order": contract.sort_order,
                    "created_at": contract.created_at.isoformat() if contract.created_at else None,
                }
                for contract in sorted(
                    list(row.contracts or []),
                    key=lambda item: (int(item.sort_order or 0), int(item.id or 0)),
                )
            ],
        }
        for row in rows
    ]


def _payment_contract_items_payload(db: Session, filters: ActivityCatalogFilters) -> list[dict[str, Any]]:
    query = db.query(PaymentContractItem).options(
        selectinload(PaymentContractItem.organization),
        selectinload(PaymentContractItem.organization_contract),
    )
    project_code = _upper(filters.project_code)
    if project_code:
        query = query.filter(PaymentContractItem.project_code == project_code)
    if filters.organization_id is not None:
        query = query.filter(PaymentContractItem.organization_id == int(filters.organization_id))
    if filters.organization_contract_id is not None:
        query = query.filter(PaymentContractItem.organization_contract_id == int(filters.organization_contract_id))
    rows = (
        query.order_by(
            PaymentContractItem.project_code.asc(),
            PaymentContractItem.sort_order.asc(),
            PaymentContractItem.item_code.asc(),
            PaymentContractItem.id.asc(),
        )
        .limit(1000)
        .all()
    )
    return [
        {
            "id": int(row.id or 0),
            "project_code": _upper(row.project_code),
            "organization_id": int(row.organization_id or 0) or None,
            "organization_name": _norm(getattr(getattr(row, "organization", None), "name", None)) or None,
            "organization_contract_id": int(row.organization_contract_id or 0) or None,
            "contract_number": _norm(getattr(getattr(row, "organization_contract", None), "contract_number", None)) or None,
            "contract_subject": _norm(getattr(getattr(row, "organization_contract", None), "subject", None)) or None,
            "item_code": _upper(row.item_code),
            "title": _norm(row.title),
            "unit": _norm(row.unit) or None,
            "contract_quantity": float(row.contract_quantity) if row.contract_quantity is not None else None,
            "unit_rate": float(row.unit_rate) if row.unit_rate is not None else None,
            "is_active": bool(row.is_active),
        }
        for row in rows
    ]


def load_activity_catalog_payload(db: Session, filters: ActivityCatalogFilters) -> dict[str, Any]:
    filtered_query = _apply_filters(_activity_filter_query(db), filters)
    summary = _summary_for_query(filtered_query)
    total = int(summary["activity_total"])
    pagination = _pagination(filters, total)

    rows_query = _sort_query(filtered_query.options(*_activity_row_options()), filters)
    if pagination:
        rows_query = rows_query.offset(pagination["offset"]).limit(pagination["page_size"])
    rows = rows_query.all()
    _attach_permit_qc_template_summaries(db, rows)

    payload: dict[str, Any] = {
        "items": [serialize_activity_catalog_row(row) for row in rows],
        "total": total,
        "activity_summary": {
            "total": total,
            "active": int(summary["active"]),
            "inactive": int(summary["inactive"]),
            "max_sort_order": int(summary["max_sort_order"]),
        },
        "pms_summary": {
            "total": int(summary["pms_total"]),
            "mapped": int(summary["mapped"]),
            "none": int(summary["none"]),
            "stale": int(summary["stale"]),
        },
        "duplicate_activity_codes": _duplicate_activity_codes(db, project_code=filters.project_code),
        "pms_templates": [serialize_pms_template(row) for row in load_pms_templates(db)],
        "payment_contract_items": _payment_contract_items_payload(db, filters),
        "projects": _projects_payload(db),
        "organizations": _organizations_payload(db),
    }
    if pagination:
        payload["pagination"] = {key: value for key, value in pagination.items() if key != "offset"}
    return payload
