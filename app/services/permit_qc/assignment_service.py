from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from fastapi import HTTPException
from sqlalchemy import or_
from sqlalchemy.orm import Session, joinedload

from app.db.models import (
    Discipline,
    Organization,
    OrganizationContract,
    PermitQcTemplate,
    PermitQcTemplateAssignment,
    PermitQcTemplateStation,
    PermitQcTopic,
    Project,
)


def _upper(value: Any) -> str:
    return str(value or "").strip().upper()


def _topic_code(value: Any) -> str | None:
    return _upper(value) or None


def _to_iso(value: object) -> str | None:
    return value.isoformat() if hasattr(value, "isoformat") else None


def _ensure_topic_exists(db: Session, topic_code: str | None) -> str | None:
    value = _topic_code(topic_code)
    if not value:
        return None
    exists = db.query(PermitQcTopic.id).filter(PermitQcTopic.code == value).first()
    if not exists:
        raise HTTPException(status_code=404, detail="Permit/QC topic not found")
    return value


def _ensure_organization_exists(db: Session, organization_id: int | None, *, field_name: str) -> int | None:
    if not organization_id:
        return None
    exists = db.query(Organization.id).filter(Organization.id == int(organization_id)).first()
    if not exists:
        raise HTTPException(status_code=404, detail=f"{field_name} organization not found")
    return int(organization_id)


def _load_template_or_404(db: Session, template_id: int) -> PermitQcTemplate:
    row = db.query(PermitQcTemplate).filter(PermitQcTemplate.id == int(template_id)).first()
    if not row:
        raise HTTPException(status_code=404, detail="Permit/QC template not found")
    return row


def assignment_scope_values(
    payload_project_code: str | None,
    payload_discipline_code: str | None,
    assignment: Any | None,
) -> tuple[str | None, str | None]:
    """Resolve the effective project/discipline for a permit assignment.

    Assignment values are locks. If an assignment has a project or discipline,
    it wins over the payload. If a project is intentionally generic on the
    assignment, the payload project from the permit work/location step is used.
    """

    return (
        _upper(getattr(assignment, "project_code", None)) or _upper(payload_project_code) or None,
        _upper(getattr(assignment, "discipline_code", None)) or _upper(payload_discipline_code) or None,
    )


def template_assignment_effective_topic(row: PermitQcTemplateAssignment | None) -> str | None:
    if row is None:
        return None
    return _topic_code(getattr(row, "topic_code", None)) or _topic_code(
        getattr(getattr(row, "template", None), "topic_code", None)
    )


def serialize_template_assignment(row: PermitQcTemplateAssignment) -> dict[str, Any]:
    contract = getattr(row, "organization_contract", None)
    return {
        "id": row.id,
        "template_id": row.template_id,
        "template_name": getattr(getattr(row, "template", None), "name", None),
        "project_code": row.project_code,
        "discipline_code": row.discipline_code,
        "topic_code": row.topic_code,
        "work_package": row.work_package,
        "contractor_org_id": row.contractor_org_id,
        "contractor_org_name": getattr(getattr(row, "contractor_org", None), "name", None),
        "organization_contract_id": row.organization_contract_id,
        "contract_number": getattr(contract, "contract_number", None),
        "contract_subject": getattr(contract, "subject", None),
        "priority": int(row.priority or 0),
        "is_active": bool(row.is_active),
        "created_by_id": row.created_by_id,
        "updated_by_id": row.updated_by_id,
        "created_at": _to_iso(row.created_at),
        "updated_at": _to_iso(row.updated_at),
    }


def _contract_block_label(block: Any | None) -> str | None:
    if not block:
        return None
    parts = [
        getattr(block, "code", None),
        getattr(block, "name", None),
    ]
    label = " - ".join(str(item).strip() for item in parts if str(item or "").strip())
    return label or None


def _contract_owner_org_id(db: Session, organization_contract_id: int | None) -> int | None:
    contract_value = int(organization_contract_id or 0) or None
    if not contract_value:
        return None
    row = (
        db.query(OrganizationContract.organization_id)
        .filter(OrganizationContract.id == contract_value)
        .first()
    )
    return int(row[0]) if row and row[0] else None


def serialize_permit_scope_option(row: PermitQcTemplateAssignment) -> dict[str, Any]:
    template = getattr(row, "template", None)
    contract = getattr(row, "organization_contract", None)
    stations = sorted(
        list(getattr(template, "stations", []) or []),
        key=lambda item: (int(item.sort_order or 0), int(item.id or 0)),
    )
    topic_code = template_assignment_effective_topic(row)
    return {
        "id": int(row.id or 0),
        "template_assignment_id": int(row.id or 0),
        "template_id": int(row.template_id or 0),
        "template_code": getattr(template, "code", None),
        "template_name": getattr(template, "name", None),
        "topic_code": topic_code,
        "project_code": row.project_code,
        "discipline_code": row.discipline_code,
        "work_package": row.work_package,
        "work_package_locked": bool(_upper(row.work_package)),
        "contractor_org_id": row.contractor_org_id,
        "contractor_org_name": getattr(getattr(row, "contractor_org", None), "name", None),
        "organization_contract_id": row.organization_contract_id,
        "contract_number": getattr(contract, "contract_number", None),
        "contract_subject": getattr(contract, "subject", None),
        "contract_block": _contract_block_label(getattr(contract, "block", None)) if contract else None,
        "priority": int(row.priority or 0),
        "is_active": bool(row.is_active),
        "station_count": len(stations),
        "check_count": sum(len(station.checks or []) for station in stations),
        "project_locked": bool(_upper(row.project_code)),
        "can_create": bool(_upper(row.discipline_code)),
    }


def permit_scope_options(
    db: Session,
    *,
    contractor_org_id: int | None,
    topic_code: str | None = None,
    organization_contract_id: int | None = None,
) -> list[dict[str, Any]]:
    contractor_value = int(contractor_org_id or 0) or None
    topic_value = _topic_code(topic_code)
    contract_value = int(organization_contract_id or 0) or None
    query = (
        db.query(PermitQcTemplateAssignment)
        .join(PermitQcTemplate, PermitQcTemplate.id == PermitQcTemplateAssignment.template_id)
        .options(
            joinedload(PermitQcTemplateAssignment.template).joinedload(PermitQcTemplate.stations).joinedload(
                PermitQcTemplateStation.checks
            ),
            joinedload(PermitQcTemplateAssignment.contractor_org),
            joinedload(PermitQcTemplateAssignment.organization_contract).joinedload(OrganizationContract.block),
        )
        .filter(
            PermitQcTemplateAssignment.is_active.is_(True),
            PermitQcTemplate.is_active.is_(True),
            PermitQcTemplateAssignment.discipline_code.isnot(None),
        )
    )
    if contractor_value:
        query = query.filter(
            or_(
                PermitQcTemplateAssignment.contractor_org_id == contractor_value,
                PermitQcTemplateAssignment.contractor_org_id.is_(None),
            )
        )
    if contract_value:
        query = query.filter(
            or_(
                PermitQcTemplateAssignment.organization_contract_id == contract_value,
                PermitQcTemplateAssignment.organization_contract_id.is_(None),
            )
        )

    rows: list[PermitQcTemplateAssignment] = []
    for row in query.order_by(PermitQcTemplateAssignment.priority.desc(), PermitQcTemplateAssignment.id.desc()).limit(500).all():
        if topic_value and template_assignment_effective_topic(row) != topic_value:
            continue
        if contractor_value and int(row.organization_contract_id or 0):
            owner_id = _contract_owner_org_id(db, int(row.organization_contract_id))
            if owner_id and int(owner_id) != int(contractor_value):
                continue
        rows.append(row)
    return [serialize_permit_scope_option(row) for row in rows]


def load_template_assignment_or_404(db: Session, assignment_id: int | None) -> PermitQcTemplateAssignment | None:
    assignment_value = int(assignment_id or 0) or None
    if not assignment_value:
        return None
    row = (
        db.query(PermitQcTemplateAssignment)
        .options(
            joinedload(PermitQcTemplateAssignment.template).joinedload(PermitQcTemplate.stations).joinedload(
                PermitQcTemplateStation.checks
            ),
            joinedload(PermitQcTemplateAssignment.contractor_org),
            joinedload(PermitQcTemplateAssignment.organization_contract).joinedload(OrganizationContract.block),
        )
        .filter(
            PermitQcTemplateAssignment.id == assignment_value,
            PermitQcTemplateAssignment.is_active.is_(True),
        )
        .first()
    )
    if not row or not getattr(row, "template", None) or not bool(row.template.is_active):
        raise HTTPException(status_code=404, detail="Active template assignment not found")
    return row


@dataclass(frozen=True)
class AssignmentPreviewScope:
    assignment: PermitQcTemplateAssignment | None
    assignment_contract_id: int | None
    assignment_work_package: str | None
    payload_work_package: str | None
    project_code: str | None
    discipline_code: str | None
    preview_template: PermitQcTemplate | None
    effective_topic_code: str | None
    scope_incomplete: bool


def prepare_assignment_preview_scope(
    db: Session,
    *,
    template_id: int | None = None,
    template_assignment_id: int | None = None,
    project_code: str | None = None,
    discipline_code: str | None = None,
    topic_code: str | None = None,
    work_package: str | None = None,
    organization_contract_id: int | None = None,
) -> AssignmentPreviewScope:
    requested_assignment = load_template_assignment_or_404(db, template_assignment_id)
    if requested_assignment and template_id and int(template_id) != int(requested_assignment.template_id or 0):
        raise HTTPException(status_code=400, detail="Selected template does not match the selected assignment.")
    assignment_contract_id = int(getattr(requested_assignment, "organization_contract_id", 0) or 0) or None
    if assignment_contract_id and organization_contract_id and int(organization_contract_id) != assignment_contract_id:
        raise HTTPException(status_code=400, detail="Selected contract does not match the selected template assignment.")
    assignment_work_package = _upper(getattr(requested_assignment, "work_package", None)) or None
    payload_work_package = _upper(work_package) or None
    if assignment_work_package and payload_work_package and assignment_work_package != payload_work_package:
        raise HTTPException(status_code=400, detail="Selected work package does not match the selected template assignment.")

    scope_project, scope_discipline = assignment_scope_values(project_code, discipline_code, requested_assignment)
    scope_incomplete = not bool(scope_project and scope_discipline)
    preview_template = None
    if scope_incomplete:
        preview_template_id = template_id or getattr(requested_assignment, "template_id", None)
        preview_template = _load_template_or_404(db, int(preview_template_id)) if preview_template_id else None
    effective_topic_code = (
        _topic_code(getattr(preview_template, "topic_code", None))
        or template_assignment_effective_topic(requested_assignment)
        or _topic_code(topic_code)
    )
    return AssignmentPreviewScope(
        assignment=requested_assignment,
        assignment_contract_id=assignment_contract_id,
        assignment_work_package=assignment_work_package,
        payload_work_package=payload_work_package,
        project_code=scope_project,
        discipline_code=scope_discipline,
        preview_template=preview_template,
        effective_topic_code=effective_topic_code,
        scope_incomplete=scope_incomplete,
    )


def validate_assignment_for_contractor(
    db: Session,
    assignment: PermitQcTemplateAssignment | None,
    *,
    contractor_org_id: int | None,
) -> None:
    if assignment is None:
        return
    contractor_value = int(contractor_org_id or 0) or None
    if int(assignment.contractor_org_id or 0) and int(assignment.contractor_org_id or 0) != int(contractor_value or 0):
        raise HTTPException(status_code=403, detail="Selected template assignment is not available for this contractor.")
    if int(assignment.organization_contract_id or 0):
        owner = (
            db.query(OrganizationContract.organization_id)
            .filter(OrganizationContract.id == int(assignment.organization_contract_id))
            .first()
        )
        owner_id = int(owner[0] or 0) if owner else None
        if contractor_value and owner_id and int(owner_id) != int(contractor_value):
            raise HTTPException(status_code=403, detail="Selected template assignment contract is not available for this contractor.")


def assignment_matches_permit_scope(
    row: PermitQcTemplateAssignment,
    *,
    project_code: str,
    discipline_code: str,
    topic_code: str | None = None,
    work_package: str | None = None,
    contractor_org_id: int | None = None,
    organization_contract_id: int | None = None,
) -> bool:
    project_value = _upper(project_code)
    discipline_value = _upper(discipline_code)
    topic_value = _topic_code(topic_code)
    work_value = _upper(work_package) or None
    contractor_value = int(contractor_org_id or 0) or None
    contract_value = int(organization_contract_id or 0) or None

    if _upper(row.project_code) and _upper(row.project_code) != project_value:
        return False
    if _upper(row.discipline_code) and _upper(row.discipline_code) != discipline_value:
        return False
    effective_topic = template_assignment_effective_topic(row)
    if topic_value and effective_topic and effective_topic != topic_value:
        return False
    if _upper(row.work_package) and _upper(row.work_package) != work_value:
        return False
    if int(row.contractor_org_id or 0) and int(row.contractor_org_id or 0) != int(contractor_value or 0):
        return False
    if int(row.organization_contract_id or 0) and int(row.organization_contract_id or 0) != int(contract_value or 0):
        return False
    return True


def template_assignment_rank(
    row: PermitQcTemplateAssignment,
    *,
    project_code: str,
    discipline_code: str,
    topic_code: str | None,
    work_package: str | None,
    contractor_org_id: int | None,
    organization_contract_id: int | None,
) -> tuple[int, int, int, int]:
    project_value = _upper(project_code)
    discipline_value = _upper(discipline_code)
    topic_value = _topic_code(topic_code)
    work_value = _upper(work_package) or None
    contractor_value = int(contractor_org_id or 0) or None
    contract_value = int(organization_contract_id or 0) or None
    effective_topic = _topic_code(row.topic_code) or _topic_code(
        getattr(getattr(row, "template", None), "topic_code", None)
    )
    category = 0
    if contract_value and int(row.organization_contract_id or 0) == contract_value:
        category = 5
    elif (
        contractor_value
        and work_value
        and int(row.contractor_org_id or 0) == contractor_value
        and _upper(row.work_package) == work_value
    ):
        category = 4
    elif work_value and _upper(row.work_package) == work_value:
        category = 3
    elif topic_value and effective_topic == topic_value:
        category = 2
    elif _upper(row.project_code) == project_value or _upper(row.discipline_code) == discipline_value:
        category = 1
    specificity = sum(
        1
        for value in (
            row.project_code,
            row.discipline_code,
            effective_topic,
            row.work_package,
            row.contractor_org_id,
            row.organization_contract_id,
        )
        if value not in (None, "")
    )
    return (category, int(row.priority or 0), specificity, int(row.id or 0))


def matching_template_assignments_for_scope(
    db: Session,
    *,
    project_code: str,
    discipline_code: str,
    topic_code: str | None = None,
    work_package: str | None = None,
    contractor_org_id: int | None = None,
    organization_contract_id: int | None = None,
) -> list[PermitQcTemplateAssignment]:
    project_value = _upper(project_code)
    discipline_value = _upper(discipline_code)
    topic_value = _topic_code(topic_code)
    work_value = _upper(work_package) or None
    contractor_value = int(contractor_org_id or 0) or None
    contract_value = int(organization_contract_id or 0) or None
    assignment_query = (
        db.query(PermitQcTemplateAssignment)
        .join(PermitQcTemplate, PermitQcTemplate.id == PermitQcTemplateAssignment.template_id)
        .options(joinedload(PermitQcTemplateAssignment.template))
        .filter(
            PermitQcTemplateAssignment.is_active.is_(True),
            PermitQcTemplate.is_active.is_(True),
            or_(
                PermitQcTemplateAssignment.project_code == project_value,
                PermitQcTemplateAssignment.project_code.is_(None),
            ),
            or_(
                PermitQcTemplateAssignment.discipline_code == discipline_value,
                PermitQcTemplateAssignment.discipline_code.is_(None),
            ),
        )
    )
    if work_value:
        assignment_query = assignment_query.filter(
            or_(
                PermitQcTemplateAssignment.work_package == work_value,
                PermitQcTemplateAssignment.work_package.is_(None),
            )
        )
    else:
        assignment_query = assignment_query.filter(PermitQcTemplateAssignment.work_package.is_(None))
    if contractor_value:
        assignment_query = assignment_query.filter(
            or_(
                PermitQcTemplateAssignment.contractor_org_id == contractor_value,
                PermitQcTemplateAssignment.contractor_org_id.is_(None),
            )
        )
    else:
        assignment_query = assignment_query.filter(PermitQcTemplateAssignment.contractor_org_id.is_(None))
    if contract_value:
        assignment_query = assignment_query.filter(
            or_(
                PermitQcTemplateAssignment.organization_contract_id == contract_value,
                PermitQcTemplateAssignment.organization_contract_id.is_(None),
            )
        )
    else:
        assignment_query = assignment_query.filter(PermitQcTemplateAssignment.organization_contract_id.is_(None))

    assignments: list[PermitQcTemplateAssignment] = []
    for row in assignment_query.all():
        effective_topic = _topic_code(row.topic_code) or _topic_code(
            getattr(getattr(row, "template", None), "topic_code", None)
        )
        if topic_value and effective_topic and effective_topic != topic_value:
            continue
        assignments.append(row)
    assignments.sort(
        key=lambda row: template_assignment_rank(
            row,
            project_code=project_value,
            discipline_code=discipline_value,
            topic_code=topic_value,
            work_package=work_value,
            contractor_org_id=contractor_value,
            organization_contract_id=contract_value,
        ),
        reverse=True,
    )
    return assignments


def _legacy_template_candidates_for_scope(
    db: Session,
    *,
    project_code: str,
    discipline_code: str,
    topic_code: str | None = None,
) -> list[PermitQcTemplate]:
    project_value = _upper(project_code)
    discipline_value = _upper(discipline_code)
    topic_value = _topic_code(topic_code)

    rows_query = (
        db.query(PermitQcTemplate)
        .filter(
            PermitQcTemplate.is_active.is_(True),
            or_(PermitQcTemplate.project_code == project_value, PermitQcTemplate.project_code.is_(None)),
            or_(
                PermitQcTemplate.discipline_code == discipline_value,
                PermitQcTemplate.discipline_code.is_(None),
            ),
        )
    )
    if topic_value:
        rows_query = rows_query.filter(or_(PermitQcTemplate.topic_code == topic_value, PermitQcTemplate.topic_code.is_(None)))
    rows = rows_query.all()

    def _score(row: PermitQcTemplate) -> tuple[int, int]:
        score = 0
        if _upper(row.project_code) == project_value:
            score += 4
        if _upper(row.discipline_code) == discipline_value:
            score += 2
        if topic_value and _upper(row.topic_code) == topic_value:
            score += 3
        if bool(row.is_default):
            score += 1
        return score, int(row.id or 0)

    rows.sort(key=_score, reverse=True)
    return rows


def legacy_template_allows_scope(
    template: PermitQcTemplate,
    *,
    project_code: str,
    discipline_code: str,
    topic_code: str | None = None,
) -> bool:
    project_value = _upper(project_code)
    discipline_value = _upper(discipline_code)
    topic_value = _topic_code(topic_code)
    template_project = _upper(template.project_code)
    template_discipline = _upper(template.discipline_code)
    template_topic = _topic_code(template.topic_code)
    if template_project and template_project != project_value:
        return False
    if template_discipline and template_discipline != discipline_value:
        return False
    if topic_value:
        return not template_topic or template_topic == topic_value
    return True


def eligible_templates_for_permit_scope(
    db: Session,
    *,
    project_code: str,
    discipline_code: str,
    topic_code: str | None = None,
    work_package: str | None = None,
    contractor_org_id: int | None = None,
    organization_contract_id: int | None = None,
) -> tuple[list[PermitQcTemplate], list[PermitQcTemplateAssignment]]:
    assignments = matching_template_assignments_for_scope(
        db,
        project_code=project_code,
        discipline_code=discipline_code,
        topic_code=topic_code,
        work_package=work_package,
        contractor_org_id=contractor_org_id,
        organization_contract_id=organization_contract_id,
    )
    if assignments:
        seen: set[int] = set()
        templates: list[PermitQcTemplate] = []
        for assignment in assignments:
            template = assignment.template
            template_id = int(getattr(template, "id", 0) or assignment.template_id or 0)
            if not template or not template_id or template_id in seen:
                continue
            seen.add(template_id)
            templates.append(template)
        return templates, assignments
    return (
        _legacy_template_candidates_for_scope(
            db,
            project_code=project_code,
            discipline_code=discipline_code,
            topic_code=topic_code,
        ),
        [],
    )


def resolve_template_for_permit(
    db: Session,
    *,
    template_id: int | None,
    template_assignment_id: int | None = None,
    project_code: str,
    discipline_code: str,
    topic_code: str | None = None,
    work_package: str | None = None,
    contractor_org_id: int | None = None,
    organization_contract_id: int | None = None,
) -> PermitQcTemplate | None:
    template, _ = resolve_template_and_assignment_for_permit(
        db,
        template_id=template_id,
        template_assignment_id=template_assignment_id,
        project_code=project_code,
        discipline_code=discipline_code,
        topic_code=topic_code,
        work_package=work_package,
        contractor_org_id=contractor_org_id,
        organization_contract_id=organization_contract_id,
    )
    return template


def resolve_template_and_assignment_for_permit(
    db: Session,
    *,
    template_id: int | None,
    template_assignment_id: int | None = None,
    project_code: str,
    discipline_code: str,
    topic_code: str | None = None,
    work_package: str | None = None,
    contractor_org_id: int | None = None,
    organization_contract_id: int | None = None,
) -> tuple[PermitQcTemplate | None, PermitQcTemplateAssignment | None]:
    requested_template_id = int(template_id or 0) or None
    requested_assignment = load_template_assignment_or_404(db, template_assignment_id)
    requested_template: PermitQcTemplate | None = None
    if requested_template_id:
        requested_template = (
            db.query(PermitQcTemplate)
            .filter(
                PermitQcTemplate.id == requested_template_id,
                PermitQcTemplate.is_active.is_(True),
            )
            .first()
        )
        if not requested_template:
            raise HTTPException(status_code=404, detail="Active template not found")
    if requested_assignment:
        if requested_template_id and int(requested_assignment.template_id or 0) != requested_template_id:
            raise HTTPException(status_code=400, detail="Selected template does not match the selected assignment.")
        if not assignment_matches_permit_scope(
            requested_assignment,
            project_code=project_code,
            discipline_code=discipline_code,
            topic_code=topic_code,
            work_package=work_package,
            contractor_org_id=contractor_org_id,
            organization_contract_id=organization_contract_id,
        ):
            raise HTTPException(
                status_code=400,
                detail="Selected template assignment is not compatible with this permit scope.",
            )
        return requested_assignment.template, requested_assignment

    eligible_templates, assignments = eligible_templates_for_permit_scope(
        db,
        project_code=project_code,
        discipline_code=discipline_code,
        topic_code=topic_code,
        work_package=work_package,
        contractor_org_id=contractor_org_id,
        organization_contract_id=organization_contract_id,
    )
    if requested_template_id:
        matching_assignment = next(
            (row for row in assignments if int(row.template_id or 0) == requested_template_id),
            None,
        )
        if assignments and not matching_assignment:
            raise HTTPException(
                status_code=400,
                detail="Selected template is not assigned for this project/contract/topic/work package.",
            )
        if matching_assignment:
            return matching_assignment.template or requested_template, matching_assignment
        if requested_template and legacy_template_allows_scope(
            requested_template,
            project_code=project_code,
            discipline_code=discipline_code,
            topic_code=topic_code,
        ):
            return requested_template, None
        raise HTTPException(
            status_code=400,
            detail="Selected template is not compatible with this project/discipline/topic.",
        )

    if assignments:
        assignment = assignments[0]
        return assignment.template, assignment
    if eligible_templates:
        return eligible_templates[0], None
    return None, None


def upsert_template_assignment(
    db: Session,
    *,
    user_id: int | None,
    template_id: int,
    assignment_id: int | None = None,
    project_code: str | None = None,
    discipline_code: str | None = None,
    topic_code: str | None = None,
    work_package: str | None = None,
    contractor_org_id: int | None = None,
    organization_contract_id: int | None = None,
    priority: int = 0,
    is_active: bool = True,
) -> int:
    template = _load_template_or_404(db, int(template_id))
    project_value = _upper(project_code) or None
    discipline_value = _upper(discipline_code) or None
    topic_value = _ensure_topic_exists(db, topic_code) or _topic_code(getattr(template, "topic_code", None))
    if project_value and not db.query(Project.code).filter(Project.code == project_value).first():
        raise HTTPException(status_code=404, detail="Project not found")
    if discipline_value and not db.query(Discipline.code).filter(Discipline.code == discipline_value).first():
        raise HTTPException(status_code=404, detail="Discipline not found")

    contractor_value = _ensure_organization_exists(db, contractor_org_id, field_name="contractor")
    contract_id = None
    if organization_contract_id:
        contract = (
            db.query(OrganizationContract)
            .filter(OrganizationContract.id == int(organization_contract_id))
            .first()
        )
        if not contract:
            raise HTTPException(status_code=404, detail="Organization contract not found")
        if contractor_value and int(contract.organization_id or 0) != int(contractor_value):
            raise HTTPException(status_code=400, detail="Selected contract does not belong to the contractor organization.")
        contractor_value = contractor_value or int(contract.organization_id or 0) or None
        contract_id = int(contract.id)

    if assignment_id:
        row = (
            db.query(PermitQcTemplateAssignment)
            .filter(PermitQcTemplateAssignment.id == int(assignment_id))
            .first()
        )
        if not row:
            raise HTTPException(status_code=404, detail="Template assignment not found")
    else:
        row = PermitQcTemplateAssignment(created_by_id=user_id, created_at=datetime.utcnow())
        db.add(row)

    row.template_id = int(template.id)
    row.project_code = project_value
    row.discipline_code = discipline_value
    row.topic_code = topic_value
    row.work_package = _upper(work_package) or None
    row.contractor_org_id = contractor_value
    row.organization_contract_id = contract_id
    row.priority = int(priority or 0)
    row.is_active = bool(is_active)
    row.updated_by_id = user_id
    row.updated_at = datetime.utcnow()
    db.commit()
    return int(row.id)


def list_template_assignments(
    db: Session,
    *,
    include_inactive: bool = False,
) -> list[PermitQcTemplateAssignment]:
    query = db.query(PermitQcTemplateAssignment).options(
        joinedload(PermitQcTemplateAssignment.template),
        joinedload(PermitQcTemplateAssignment.contractor_org),
        joinedload(PermitQcTemplateAssignment.organization_contract),
    )
    if not include_inactive:
        query = query.filter(PermitQcTemplateAssignment.is_active.is_(True))
    return (
        query.order_by(
            PermitQcTemplateAssignment.is_active.desc(),
            PermitQcTemplateAssignment.priority.desc(),
            PermitQcTemplateAssignment.id.desc(),
        )
        .all()
    )


def get_template_assignment_detail(
    db: Session,
    assignment_id: int,
) -> PermitQcTemplateAssignment | None:
    return (
        db.query(PermitQcTemplateAssignment)
        .options(
            joinedload(PermitQcTemplateAssignment.template),
            joinedload(PermitQcTemplateAssignment.contractor_org),
            joinedload(PermitQcTemplateAssignment.organization_contract),
        )
        .filter(PermitQcTemplateAssignment.id == int(assignment_id))
        .first()
    )
