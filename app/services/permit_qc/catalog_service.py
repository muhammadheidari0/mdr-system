from __future__ import annotations

from typing import Any

from sqlalchemy import inspect, or_
from sqlalchemy.orm import Session, joinedload

from app.api.dependencies import (
    User,
    apply_organization_query_filters,
    apply_scope_query_filters,
    has_permission_for_user,
)
from app.db.models import (
    Block,
    Discipline,
    Level,
    Organization,
    OrganizationContract,
    PermitQcControlItem,
    PermitQcPermit,
    PermitQcTemplate,
    PermitQcTemplateAssignment,
    PermitQcTopic,
    Project,
    SiteLogActivityCatalog,
)
from app.services.access_control import resolve_effective_access
from app.services.permit_qc.approval_route_service import (
    approval_route_candidates,
    dedupe_approval_route_options,
    serialize_approval_route_option,
)
from app.services.permit_qc.assignment_service import (
    eligible_templates_for_permit_scope,
    permit_scope_options,
    serialize_template_assignment,
)
from app.services.permit_qc.control_item_service import serialize_control_item
from app.services.permit_qc.constants import (
    CONSULTANT_REVIEWABLE_STATUSES,
    CONTRACTOR_CANCEL_STATUSES,
    CONTRACTOR_MUTABLE_STATUSES,
    PERMIT_STATUSES,
)
from app.services.permit_qc.permit_workflow_service import (
    contract_block_label,
    contract_owner_org_id,
    permit_allowed_actions,
)
from app.services.permit_qc.template_service import serialize_template
from app.services.permit_qc.topic_service import (
    ensure_topic_category_schema,
    serialize_topic,
    topic_code,
)


def _norm(value: Any) -> str:
    return str(value or "").strip()


def _upper(value: Any) -> str:
    return _norm(value).upper()


def _effective_role(user: User) -> str:
    return str(resolve_effective_access(user).effective_role or "").strip().lower()


def _is_system_admin(user: User) -> bool:
    return _effective_role(user) in {"system_admin", "admin"}


def _db_has_table(db: Session, table_name: str) -> bool:
    try:
        return bool(inspect(db.get_bind()).has_table(table_name))
    except Exception:
        return False


def serialize_organization_option(row: Organization) -> dict[str, Any]:
    contracts = sorted(
        list(getattr(row, "contracts", []) or []),
        key=lambda item: (int(getattr(item, "sort_order", 0) or 0), int(getattr(item, "id", 0) or 0)),
    )
    return {
        "id": row.id,
        "code": row.code,
        "name": row.name,
        "org_type": row.org_type,
        "contracts": [
            {
                "id": contract.id,
                "organization_id": contract.organization_id,
                "contract_number": contract.contract_number,
                "subject": contract.subject,
                "block_id": contract.block_id,
                "block_name": contract_block_label(contract.block),
            }
            for contract in contracts
        ],
    }


def serialize_project_option(row: Project) -> dict[str, Any]:
    label = _norm(getattr(row, "name_p", None)) or _norm(getattr(row, "name_e", None)) or _norm(getattr(row, "code", None))
    return {"code": row.code, "name": label}


def serialize_discipline_option(row: Discipline) -> dict[str, Any]:
    label = _norm(getattr(row, "name_p", None)) or _norm(getattr(row, "name_e", None)) or _norm(getattr(row, "code", None))
    return {"code": row.code, "name": label}


def serialize_block_option(row: Block) -> dict[str, Any]:
    label = _norm(getattr(row, "name_p", None)) or _norm(getattr(row, "name_e", None)) or _norm(getattr(row, "code", None))
    return {
        "id": row.id,
        "project_code": row.project_code,
        "code": row.code,
        "value": label,
        "name": label,
        "label": label,
        "name_e": row.name_e,
        "name_p": row.name_p,
        "sort_order": row.sort_order,
    }


def serialize_floor_option(row: Level) -> dict[str, Any]:
    code = _upper(getattr(row, "code", None))
    label_name = _norm(getattr(row, "name_p", None)) or _norm(getattr(row, "name_e", None))
    label = " - ".join(part for part in [code, label_name] if part) or code
    return {
        "code": code,
        "value": code,
        "name": label,
        "label": label,
        "name_e": row.name_e,
        "name_p": row.name_p,
        "sort_order": row.sort_order,
    }


def work_package_options(
    db: Session,
    *,
    project_code: str | None = None,
    discipline_code: str | None = None,
    organization_id: int | None = None,
    organization_contract_id: int | None = None,
) -> list[dict[str, Any]]:
    """Return Permit/QC work-package options from the site-log activity catalog.

    `discipline_code` is accepted for API compatibility but does not filter the
    activity catalog today. The project argument is the work project selected in
    the permit work/location step, not template-assignment eligibility.
    """

    _ = discipline_code
    values: dict[str, dict[str, Any]] = {}
    activity_query = db.query(SiteLogActivityCatalog).filter(
        SiteLogActivityCatalog.is_active.is_(True),
        SiteLogActivityCatalog.work_package.isnot(None),
    )
    project_value = _upper(project_code)
    if project_value:
        activity_query = activity_query.filter(SiteLogActivityCatalog.project_code == project_value)
    if organization_contract_id:
        activity_query = activity_query.filter(SiteLogActivityCatalog.organization_contract_id == int(organization_contract_id))
    elif organization_id:
        activity_query = activity_query.filter(
            or_(
                SiteLogActivityCatalog.organization_id == int(organization_id),
                SiteLogActivityCatalog.organization_id.is_(None),
            )
        )
    for row in activity_query.order_by(SiteLogActivityCatalog.sort_order.asc(), SiteLogActivityCatalog.id.asc()).limit(500).all():
        value = _upper(row.work_package)
        if not value or value in values:
            continue
        values[value] = {
            "value": value,
            "label": f"{value} - پکیج کاری فعالیت",
            "source": "site_log_activity_catalog",
            "source_label": "کاتالوگ فعالیت",
            "project_code": row.project_code,
            "organization_id": row.organization_id,
            "organization_contract_id": row.organization_contract_id,
        }

    for item in values.values():
        value = str(item.get("value") or "")
        item["label"] = f"{value} - پکیج کاری فعالیت"
        item["source_label"] = "کاتالوگ فعالیت"

    return sorted(values.values(), key=lambda item: str(item.get("value") or ""))


def permit_catalog(
    db: Session,
    *,
    user: User,
    module: str,
    project_code: str | None,
    discipline_code: str | None,
    work_project_code: str | None,
    topic_code_value: str | None,
    work_package: str | None,
    contractor_org_id: int | None,
    organization_contract_id: int | None,
    permit_statuses: tuple[str, ...] | None = None,
    contractor_mutable_statuses: set[str] | None = None,
    contractor_cancel_statuses: set[str] | None = None,
    consultant_reviewable_statuses: set[str] | None = None,
) -> dict[str, Any]:
    ensure_topic_category_schema(db)
    status_values = permit_statuses or PERMIT_STATUSES
    mutable_statuses = contractor_mutable_statuses or CONTRACTOR_MUTABLE_STATUSES
    cancel_statuses = contractor_cancel_statuses or CONTRACTOR_CANCEL_STATUSES
    reviewable_statuses = consultant_reviewable_statuses or CONSULTANT_REVIEWABLE_STATUSES

    query = db.query(PermitQcPermit)
    query = apply_scope_query_filters(
        query,
        db,
        user,
        project_column=PermitQcPermit.project_code,
        discipline_column=None,
    )
    if module == "contractor":
        query = apply_organization_query_filters(
            query,
            db,
            user,
            organization_column=PermitQcPermit.contractor_org_id,
        )
    else:
        user_org_id = int(getattr(user, "organization_id", 0) or 0)
        if not _is_system_admin(user) and user_org_id > 0:
            query = query.filter(
                or_(
                    PermitQcPermit.consultant_org_id == user_org_id,
                    PermitQcPermit.consultant_org_id.is_(None),
                )
            )

    project_value = _upper(project_code)
    work_project_value = _upper(work_project_code) or project_value
    discipline_value = _upper(discipline_code)
    if project_value:
        query = query.filter(PermitQcPermit.project_code == project_value)
    topic_value = topic_code(topic_code_value)
    work_value = _upper(work_package) or None
    if topic_value:
        query = query.filter(PermitQcPermit.topic_code == topic_value)

    rows = query.all()
    counters = {status: 0 for status in status_values}
    for row in rows:
        status = _upper(row.status_code)
        if status in counters:
            counters[status] += 1

    requested_contractor_org_id = int(contractor_org_id or 0) or None
    if module == "contractor":
        requested_contractor_org_id = int(getattr(user, "organization_id", 0) or 0) or requested_contractor_org_id
    if organization_contract_id and not requested_contractor_org_id:
        requested_contractor_org_id = contract_owner_org_id(db, organization_contract_id)
    if organization_contract_id and requested_contractor_org_id:
        contract_owner_id = contract_owner_org_id(db, organization_contract_id)
        if contract_owner_id and int(contract_owner_id) != int(requested_contractor_org_id):
            from fastapi import HTTPException

            raise HTTPException(status_code=403, detail="Selected contract is not available for this contractor.")

    template_scope_assignments: list[PermitQcTemplateAssignment] = []
    if module == "contractor" and project_value:
        templates, template_scope_assignments = eligible_templates_for_permit_scope(
            db,
            project_code=project_value,
            discipline_code=None,
            topic_code=topic_value,
            work_package=work_value,
            contractor_org_id=requested_contractor_org_id,
            organization_contract_id=organization_contract_id,
        )
    elif module == "contractor":
        template_query = db.query(PermitQcTemplate).filter(PermitQcTemplate.is_active.is_(True))
        if project_value:
            template_query = template_query.filter(
                or_(PermitQcTemplate.project_code == project_value, PermitQcTemplate.project_code.is_(None))
            )
        if topic_value:
            template_query = template_query.filter(
                or_(PermitQcTemplate.topic_code == topic_value, PermitQcTemplate.topic_code.is_(None))
            )
        templates = template_query.order_by(PermitQcTemplate.is_default.desc(), PermitQcTemplate.id.desc()).all()
    else:
        templates = []
    default_template = next((row for row in templates if bool(row.is_default)), None)

    org_query = (
        db.query(Organization)
        .options(joinedload(Organization.contracts).joinedload(OrganizationContract.block))
        .filter(Organization.is_active.is_(True))
    )
    if module == "contractor" and not _is_system_admin(user):
        user_org_id = int(getattr(user, "organization_id", 0) or 0)
        org_query = org_query.filter(
            or_(
                Organization.id == user_org_id,
                Organization.org_type.in_(["consultant", "employer"]),
            )
        )
    elif module == "consultant" and not _is_system_admin(user):
        user_org_id = int(getattr(user, "organization_id", 0) or 0)
        if user_org_id > 0:
            org_query = org_query.filter(Organization.id == user_org_id)
    organizations = org_query.order_by(Organization.org_type.asc(), Organization.name.asc(), Organization.id.asc()).all()

    project_query = db.query(Project)
    project_query = apply_scope_query_filters(project_query, db, user, project_column=Project.code)
    projects = project_query.order_by(Project.code.asc()).limit(500).all()
    discipline_query = db.query(Discipline)
    discipline_query = apply_scope_query_filters(
        discipline_query,
        db,
        user,
        discipline_column=Discipline.code,
    )
    disciplines = discipline_query.order_by(Discipline.code.asc()).limit(500).all()

    block_query = db.query(Block).filter(Block.is_active.is_(True))
    if work_project_value:
        block_query = block_query.filter(Block.project_code == work_project_value)
    else:
        block_query = apply_scope_query_filters(
            block_query,
            db,
            user,
            project_column=Block.project_code,
            discipline_column=None,
        )
    blocks = (
        block_query
        .order_by(Block.project_code.asc(), Block.sort_order.asc(), Block.code.asc())
        .limit(500)
        .all()
    )
    floors = db.query(Level).order_by(Level.sort_order.asc(), Level.code.asc()).limit(500).all()

    work_packages = work_package_options(
        db,
        project_code=work_project_value,
        discipline_code=None,
        organization_id=requested_contractor_org_id,
        organization_contract_id=organization_contract_id,
    )
    approval_route_rows = approval_route_candidates(
        db,
        contractor_org_id=requested_contractor_org_id,
        project_code=project_value,
        organization_contract_id=organization_contract_id,
        permit_only=True,
    )
    approver_organizations = dedupe_approval_route_options(approval_route_rows)
    approval_routes_required = (
        module == "contractor"
        and _db_has_table(db, "organization_approval_routes")
        and int(requested_contractor_org_id or 0) > 0
    )
    scope_options = (
        permit_scope_options(
            db,
            contractor_org_id=requested_contractor_org_id,
            topic_code=topic_value,
            organization_contract_id=organization_contract_id,
        )
        if module == "contractor"
        else []
    )
    control_items = (
        db.query(PermitQcControlItem)
        .filter(PermitQcControlItem.is_active.is_(True))
        .order_by(PermitQcControlItem.sort_order.asc(), PermitQcControlItem.code.asc(), PermitQcControlItem.id.asc())
        .all()
    )
    topics = (
        db.query(PermitQcTopic)
        .filter(PermitQcTopic.is_active.is_(True))
        .order_by(PermitQcTopic.sort_order.asc(), PermitQcTopic.code.asc(), PermitQcTopic.id.asc())
        .all()
    )
    assignments: list[PermitQcTemplateAssignment] = []
    if has_permission_for_user(db, user, "permit_qc:template_manage"):
        assignments = (
            db.query(PermitQcTemplateAssignment)
            .options(
                joinedload(PermitQcTemplateAssignment.template),
                joinedload(PermitQcTemplateAssignment.contractor_org),
                joinedload(PermitQcTemplateAssignment.organization_contract),
            )
            .order_by(
                PermitQcTemplateAssignment.is_active.desc(),
                PermitQcTemplateAssignment.priority.desc(),
                PermitQcTemplateAssignment.id.desc(),
            )
            .limit(500)
            .all()
        )

    return {
        "ok": True,
        "module_key": module,
        "statuses": list(status_values),
        "actions": permit_allowed_actions(
            db,
            user,
            None,
            module_key=module,
            contractor_mutable_statuses=mutable_statuses,
            contractor_cancel_statuses=cancel_statuses,
            consultant_reviewable_statuses=reviewable_statuses,
        ),
        "badge_counters": {
            "total": len(rows),
            **{key.lower(): value for key, value in counters.items()},
        },
        "template_summary": {
            "active_count": len(templates),
            "default_template_id": getattr(default_template, "id", None),
            "default_template_name": getattr(default_template, "name", None),
            "scope_assignment_count": len(template_scope_assignments),
        },
        "projects": [serialize_project_option(row) for row in projects],
        "disciplines": [serialize_discipline_option(row) for row in disciplines],
        "templates": [serialize_template(row) for row in templates],
        "permit_scope_options": scope_options,
        "organizations": [serialize_organization_option(row) for row in organizations],
        "approval_routes": [serialize_approval_route_option(row) for row in approval_route_rows],
        "approver_organizations": approver_organizations if module == "contractor" else [],
        "approval_routes_required": approval_routes_required,
        "approval_routes_missing": bool(approval_routes_required and not approver_organizations),
        "work_packages": work_packages,
        "blocks": [serialize_block_option(row) for row in blocks],
        "floors": [serialize_floor_option(row) for row in floors],
        "floor_catalog": [serialize_floor_option(row) for row in floors],
        "topics": [serialize_topic(row) for row in topics],
        "control_items": [serialize_control_item(row) for row in control_items] if module == "contractor" else [],
        "template_assignments": [serialize_template_assignment(row) for row in assignments],
    }
