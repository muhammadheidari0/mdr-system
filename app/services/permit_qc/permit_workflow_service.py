from __future__ import annotations

import json
from datetime import date, datetime
from typing import Any

from fastapi import HTTPException
from sqlalchemy import inspect, or_
from sqlalchemy.orm import Session, joinedload

from app.api.dependencies import (
    User,
    apply_organization_query_filters,
    apply_scope_query_filters,
    enforce_organization_access,
    enforce_scope_access,
)
from app.db.models import (
    Discipline,
    Organization,
    OrganizationContract,
    PermitQcPermit,
    PermitQcPermitAttachment,
    PermitQcPermitCheck,
    PermitQcPermitEvent,
    PermitQcPermitStation,
    PermitQcSequence,
    PermitQcTemplateAssignment,
    Project,
)
from app.services.access_control import resolve_effective_access
from app.services.permit_qc.approval_route_service import resolve_permit_approver_org_id
from app.services.permit_qc.assignment_service import (
    assignment_scope_values,
    load_template_assignment_or_404,
    prepare_assignment_preview_scope,
    resolve_template_and_assignment_for_permit,
    serialize_template_assignment,
    template_assignment_effective_topic,
    validate_assignment_for_contractor,
)
from app.services.permit_qc.constants import (
    CONSULTANT_REVIEWABLE_STATUSES,
    CONTRACTOR_CANCEL_STATUSES,
    CONTRACTOR_MUTABLE_STATUSES,
    CONTRACTOR_SUBMIT_STATUSES,
    PERMIT_STATUSES,
    PERMIT_STATUS_SET,
)
from app.services.permit_qc.review_service import allowed_actions as review_allowed_actions
from app.services.permit_qc.snapshot_service import build_station_snapshot
from app.services.permit_qc.template_service import get_template_detail, serialize_template
from app.services.permit_qc.topic_service import ensure_topic_exists, topic_code


def _norm(value: Any) -> str:
    return str(value or "").strip()


def _upper(value: Any) -> str:
    return _norm(value).upper()


def _effective_role(user: User) -> str:
    return str(resolve_effective_access(user).effective_role or "").strip().lower()


def _is_system_admin(user: User) -> bool:
    return _effective_role(user) in {"system_admin", "admin"}


def _to_iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _json_dumps(value: dict[str, Any] | None) -> str | None:
    if not value:
        return None
    return json.dumps(value, ensure_ascii=False)


def _module_key_or_400(value: str) -> str:
    module = str(value or "").strip().lower()
    if module not in {"contractor", "consultant"}:
        raise HTTPException(status_code=400, detail=f"Invalid module_key: {value}")
    return module


def _status_or_400(value: str, status_set: set[str]) -> str:
    status = _upper(value)
    if status not in status_set:
        raise HTTPException(status_code=400, detail=f"Invalid status_code: {value}")
    return status


def _db_has_table(db: Session, table_name: str) -> bool:
    try:
        return bool(inspect(db.get_bind()).has_table(table_name))
    except Exception:
        return False


def permit_sequence_day(value: datetime | None) -> date:
    return (value or datetime.utcnow()).date()


def next_permit_no(db: Session, *, project_code: str, permit_date: datetime | None) -> str:
    sequence_day = permit_sequence_day(permit_date)
    if not _db_has_table(db, "permit_qc_sequences"):
        prefix = f"{project_code}-PERMIT-{sequence_day.strftime('%Y%m%d')}-"
        sequence_value = (
            db.query(PermitQcPermit.id)
            .filter(
                PermitQcPermit.project_code == project_code,
                PermitQcPermit.permit_no.like(f"{prefix}%"),
            )
            .count()
            + 1
        )
        for _attempt in range(1000):
            permit_no = f"{prefix}{sequence_value:03d}"
            exists = (
                db.query(PermitQcPermit.id)
                .filter(
                    PermitQcPermit.project_code == project_code,
                    PermitQcPermit.permit_no == permit_no,
                )
                .first()
            )
            if not exists:
                return permit_no
            sequence_value += 1
        raise HTTPException(status_code=409, detail="Could not generate a unique permit number.")

    for _attempt in range(1000):
        sequence = (
            db.query(PermitQcSequence)
            .filter(
                PermitQcSequence.project_code == project_code,
                PermitQcSequence.sequence_date == sequence_day,
            )
            .with_for_update()
            .first()
        )
        if sequence is None:
            sequence = PermitQcSequence(
                project_code=project_code,
                sequence_date=sequence_day,
                next_value=2,
                updated_at=datetime.utcnow(),
            )
            db.add(sequence)
            sequence_value = 1
        else:
            sequence_value = max(1, int(sequence.next_value or 1))
            sequence.next_value = sequence_value + 1
            sequence.updated_at = datetime.utcnow()

        permit_no = f"{project_code}-PERMIT-{sequence_day.strftime('%Y%m%d')}-{sequence_value:03d}"
        exists = (
            db.query(PermitQcPermit.id)
            .filter(
                PermitQcPermit.project_code == project_code,
                PermitQcPermit.permit_no == permit_no,
            )
            .first()
        )
        if not exists:
            return permit_no

    raise HTTPException(status_code=409, detail="Could not generate a unique permit number.")


def require_project_and_discipline(db: Session, project_code: str, discipline_code: str) -> tuple[str, str]:
    project_value = _upper(project_code)
    discipline_value = _upper(discipline_code)
    if not project_value:
        raise HTTPException(status_code=400, detail="project_code is required")
    if not discipline_value:
        raise HTTPException(status_code=400, detail="discipline_code is required")

    project = db.query(Project.code).filter(Project.code == project_value).first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    discipline = db.query(Discipline.code).filter(Discipline.code == discipline_value).first()
    if not discipline:
        raise HTTPException(status_code=404, detail="Discipline not found")
    return project_value, discipline_value


def ensure_organization_exists(db: Session, organization_id: int | None, *, field_name: str) -> int | None:
    if not organization_id:
        return None
    org = db.query(Organization.id).filter(Organization.id == int(organization_id)).first()
    if not org:
        raise HTTPException(status_code=404, detail=f"{field_name} organization not found")
    return int(organization_id)


def contract_block_label(block: Any | None) -> str | None:
    if block is None:
        return None
    code = "/".join(
        part
        for part in [
            _norm(getattr(block, "project_code", None)),
            _norm(getattr(block, "code", None)),
        ]
        if part
    )
    name = _norm(getattr(block, "name_p", None)) or _norm(getattr(block, "name_e", None))
    if not code:
        return name or None
    return f"{code} - {name}" if name else code


def contract_snapshot(
    db: Session,
    organization_contract_id: int | None,
    *,
    contractor_org_id: int | None,
    fallback_number: str | None = None,
    fallback_subject: str | None = None,
    fallback_block: str | None = None,
) -> tuple[int | None, str | None, str | None, str | None]:
    if not organization_contract_id:
        return (
            None,
            _norm(fallback_number) or None,
            _norm(fallback_subject) or None,
            _norm(fallback_block) or None,
        )
    contract = (
        db.query(OrganizationContract)
        .options(joinedload(OrganizationContract.block))
        .filter(OrganizationContract.id == int(organization_contract_id))
        .first()
    )
    if not contract:
        raise HTTPException(status_code=404, detail="Organization contract not found")
    if contractor_org_id and int(contract.organization_id or 0) != int(contractor_org_id):
        raise HTTPException(status_code=400, detail="Selected contract does not belong to the contractor organization.")
    return (
        int(contract.id),
        _norm(contract.contract_number) or None,
        _norm(contract.subject) or None,
        contract_block_label(contract.block),
    )


def contract_owner_org_id(db: Session, organization_contract_id: int | None) -> int | None:
    if not organization_contract_id:
        return None
    row = (
        db.query(OrganizationContract.organization_id)
        .filter(OrganizationContract.id == int(organization_contract_id))
        .first()
    )
    if not row:
        return None
    return int(row[0] or 0) or None


def contractor_org_context(
    db: Session,
    user: User,
    module: str,
    *,
    organization_contract_id: int | None = None,
    requested_contractor_org_id: int | None = None,
) -> int | None:
    selected_contract_org_id = contract_owner_org_id(db, organization_contract_id)
    user_org_id = int(getattr(user, "organization_id", 0) or 0) or None
    requested_org_id = int(requested_contractor_org_id or 0) or None
    if module == "contractor":
        if _is_system_admin(user):
            return requested_org_id or selected_contract_org_id or user_org_id
        return user_org_id
    return requested_org_id or selected_contract_org_id


def load_permit_or_404(db: Session, permit_id: int) -> PermitQcPermit:
    row = (
        db.query(PermitQcPermit)
        .options(
            joinedload(PermitQcPermit.project),
            joinedload(PermitQcPermit.discipline),
            joinedload(PermitQcPermit.organization_contract).joinedload(OrganizationContract.block),
            joinedload(PermitQcPermit.template_assignment).joinedload(PermitQcTemplateAssignment.template),
            joinedload(PermitQcPermit.organization),
            joinedload(PermitQcPermit.contractor_org),
            joinedload(PermitQcPermit.consultant_org),
            joinedload(PermitQcPermit.created_by),
            joinedload(PermitQcPermit.updated_by),
            joinedload(PermitQcPermit.stations).joinedload(PermitQcPermitStation.checks),
            joinedload(PermitQcPermit.attachments).joinedload(PermitQcPermitAttachment.uploaded_by),
            joinedload(PermitQcPermit.events).joinedload(PermitQcPermitEvent.created_by),
        )
        .filter(PermitQcPermit.id == int(permit_id))
        .first()
    )
    if not row:
        raise HTTPException(status_code=404, detail="Permit not found")
    return row


def assignment_preview(
    db: Session,
    *,
    user: User,
    module: str,
    project_code: str | None,
    discipline_code: str | None,
    topic_code_value: str | None,
    work_package: str | None,
    contractor_org_id: int | None,
    organization_contract_id: int | None,
    template_id: int | None,
    template_assignment_id: int | None,
) -> dict[str, Any]:
    module_value = _module_key_or_400(module)
    preview_scope = prepare_assignment_preview_scope(
        db,
        template_id=template_id,
        template_assignment_id=template_assignment_id,
        project_code=project_code,
        discipline_code=discipline_code,
        topic_code=topic_code_value,
        work_package=work_package,
        organization_contract_id=organization_contract_id,
    )
    requested_assignment = preview_scope.assignment
    assignment_contract_id = preview_scope.assignment_contract_id
    assignment_work_package = preview_scope.assignment_work_package
    payload_work_package = preview_scope.payload_work_package
    scope_project = preview_scope.project_code
    scope_discipline = preview_scope.discipline_code

    if preview_scope.scope_incomplete:
        preview_template = preview_scope.preview_template
        if preview_template:
            if scope_project or scope_discipline:
                enforce_scope_access(db, user, project_code=scope_project, discipline_code=scope_discipline)
            contractor_org_value = contractor_org_context(
                db,
                user,
                module_value,
                organization_contract_id=organization_contract_id or assignment_contract_id,
                requested_contractor_org_id=contractor_org_id or getattr(requested_assignment, "contractor_org_id", None),
            )
            validate_assignment_for_contractor(db, requested_assignment, contractor_org_id=contractor_org_value)
            if module_value == "contractor" and contractor_org_value:
                enforce_organization_access(db, user, organization_id=contractor_org_value)
            organization_contract_value, contract_number, contract_subject, contract_block = contract_snapshot(
                db,
                organization_contract_id or assignment_contract_id,
                contractor_org_id=contractor_org_value,
            )
            return {
                "ok": True,
                "module_key": module_value,
                "project_code": scope_project,
                "discipline_code": scope_discipline,
                "topic_code": preview_scope.effective_topic_code,
                "work_package": payload_work_package or assignment_work_package,
                "contractor_org_id": contractor_org_value,
                "organization_contract_id": organization_contract_value,
                "contract_number": contract_number,
                "contract_subject": contract_subject,
                "contract_block": contract_block,
                "template": serialize_template(preview_template),
                "assignment": serialize_template_assignment(requested_assignment) if requested_assignment else None,
                "scope_incomplete": True,
            }

    project_value, discipline_value = require_project_and_discipline(db, scope_project or "", scope_discipline or "")
    enforce_scope_access(db, user, project_code=project_value, discipline_code=discipline_value)
    topic_value = ensure_topic_exists(
        db,
        topic_code_value or template_assignment_effective_topic(requested_assignment),
    )

    contractor_org_value = contractor_org_context(
        db,
        user,
        module_value,
        organization_contract_id=organization_contract_id or assignment_contract_id,
        requested_contractor_org_id=contractor_org_id or getattr(requested_assignment, "contractor_org_id", None),
    )
    validate_assignment_for_contractor(db, requested_assignment, contractor_org_id=contractor_org_value)
    if module_value == "contractor":
        enforce_organization_access(db, user, organization_id=contractor_org_value)
    elif contractor_org_value:
        ensure_organization_exists(db, contractor_org_value, field_name="contractor_org_id")
    organization_contract_value, contract_number, contract_subject, contract_block = contract_snapshot(
        db,
        organization_contract_id or assignment_contract_id,
        contractor_org_id=contractor_org_value,
    )
    template, assignment = resolve_template_and_assignment_for_permit(
        db,
        template_id=template_id or getattr(requested_assignment, "template_id", None),
        template_assignment_id=template_assignment_id,
        project_code=project_value,
        discipline_code=discipline_value,
        topic_code=topic_value,
        work_package=payload_work_package or assignment_work_package,
        contractor_org_id=contractor_org_value,
        organization_contract_id=organization_contract_value,
    )
    effective_topic_value = topic_code(getattr(template, "topic_code", None)) or topic_value
    return {
        "ok": True,
        "module_key": module_value,
        "project_code": project_value,
        "discipline_code": discipline_value,
        "topic_code": effective_topic_value,
        "work_package": payload_work_package or assignment_work_package,
        "contractor_org_id": contractor_org_value,
        "organization_contract_id": organization_contract_value,
        "contract_number": contract_number,
        "contract_subject": contract_subject,
        "contract_block": contract_block,
        "template": serialize_template(get_template_detail(db, int(template.id))) if template else None,
        "assignment": serialize_template_assignment(assignment) if assignment else None,
    }


def create_permit(db: Session, *, payload: Any, user: User) -> PermitQcPermit:
    requested_assignment = load_template_assignment_or_404(db, getattr(payload, "template_assignment_id", None))
    if requested_assignment and getattr(payload, "template_id", None) and int(payload.template_id) != int(requested_assignment.template_id or 0):
        raise HTTPException(status_code=400, detail="Selected template does not match the selected assignment.")

    assignment_contract_id = int(getattr(requested_assignment, "organization_contract_id", 0) or 0) or None
    if assignment_contract_id and getattr(payload, "organization_contract_id", None) and int(payload.organization_contract_id) != assignment_contract_id:
        raise HTTPException(status_code=400, detail="Selected contract does not match the selected template assignment.")
    organization_contract_input = getattr(payload, "organization_contract_id", None) or assignment_contract_id

    assignment_work_package = _upper(getattr(requested_assignment, "work_package", None)) or None
    payload_work_package = _upper(getattr(payload, "work_package", None)) or None
    if assignment_work_package and payload_work_package and assignment_work_package != payload_work_package:
        raise HTTPException(status_code=400, detail="Selected work package does not match the selected template assignment.")
    work_package_value = payload_work_package or assignment_work_package

    scope_project, scope_discipline = assignment_scope_values(
        getattr(payload, "project_code", None),
        getattr(payload, "discipline_code", None),
        requested_assignment,
    )
    project_value, discipline_value = require_project_and_discipline(
        db,
        scope_project or "",
        scope_discipline or "",
    )
    enforce_scope_access(
        db,
        user,
        project_code=project_value,
        discipline_code=discipline_value,
    )

    contractor_org_id = contractor_org_context(
        db,
        user,
        "contractor",
        organization_contract_id=organization_contract_input,
        requested_contractor_org_id=getattr(requested_assignment, "contractor_org_id", None),
    )
    validate_assignment_for_contractor(db, requested_assignment, contractor_org_id=contractor_org_id)
    enforce_organization_access(db, user, organization_id=contractor_org_id)

    topic_value = ensure_topic_exists(
        db,
        getattr(payload, "topic_code", None) or template_assignment_effective_topic(requested_assignment),
    )
    organization_contract_id, contract_number, contract_subject, contract_block = contract_snapshot(
        db,
        organization_contract_input,
        contractor_org_id=contractor_org_id,
        fallback_number=getattr(payload, "contract_number", None),
        fallback_subject=getattr(payload, "contract_subject", None),
        fallback_block=getattr(payload, "contract_block", None),
    )
    consultant_org_id = resolve_permit_approver_org_id(
        db,
        contractor_org_id=contractor_org_id,
        project_code=project_value,
        organization_contract_id=organization_contract_id,
        requested_approver_org_id=getattr(payload, "approver_org_id", None) or getattr(payload, "consultant_org_id", None),
    )

    permit_date_value = getattr(payload, "permit_date", None) or datetime.utcnow()
    permit_no_value = _norm(getattr(payload, "permit_no", None)) or next_permit_no(
        db,
        project_code=project_value,
        permit_date=permit_date_value,
    )
    exists = (
        db.query(PermitQcPermit.id)
        .filter(
            PermitQcPermit.project_code == project_value,
            PermitQcPermit.permit_no == permit_no_value,
        )
        .first()
    )
    if exists:
        raise HTTPException(status_code=409, detail="Permit number already exists for this project.")

    template, assignment = resolve_template_and_assignment_for_permit(
        db,
        template_id=getattr(payload, "template_id", None) or getattr(requested_assignment, "template_id", None),
        template_assignment_id=getattr(payload, "template_assignment_id", None),
        project_code=project_value,
        discipline_code=discipline_value,
        topic_code=topic_value,
        work_package=work_package_value,
        contractor_org_id=contractor_org_id,
        organization_contract_id=organization_contract_id,
    )
    if template:
        topic_value = topic_code(getattr(template, "topic_code", None)) or topic_value

    row = PermitQcPermit(
        permit_no=permit_no_value,
        permit_date=permit_date_value,
        title=_norm(getattr(payload, "title", None)) or _norm(getattr(template, "name", None)) or f"Permit QC {permit_no_value}",
        description=_norm(getattr(payload, "description", None)) or None,
        wall_name=_norm(getattr(payload, "wall_name", None)) or None,
        floor_label=_norm(getattr(payload, "floor_label", None)) or None,
        elevation_start=_norm(getattr(payload, "elevation_start", None)) or None,
        elevation_end=_norm(getattr(payload, "elevation_end", None)) or None,
        status_code="DRAFT",
        project_code=project_value,
        discipline_code=discipline_value,
        topic_code=topic_value,
        work_package=work_package_value,
        template_id=getattr(template, "id", None),
        template_assignment_id=getattr(assignment, "id", None),
        organization_id=contractor_org_id,
        contractor_org_id=contractor_org_id,
        consultant_org_id=consultant_org_id,
        organization_contract_id=organization_contract_id,
        contract_number=contract_number,
        contract_subject=contract_subject,
        contract_block=contract_block,
        created_by_id=getattr(user, "id", None),
        updated_by_id=getattr(user, "id", None),
        created_at=datetime.utcnow(),
        updated_at=datetime.utcnow(),
    )
    db.add(row)
    db.flush()
    record_event(
        db,
        permit_id=int(row.id),
        event_type="CREATE",
        created_by_id=getattr(user, "id", None),
        to_status_code="DRAFT",
    )
    db.commit()
    return load_permit_or_404(db, int(row.id))


def update_permit(
    db: Session,
    *,
    permit: PermitQcPermit,
    payload: Any,
    user: User,
    contractor_mutable_statuses: set[str] | None = None,
) -> PermitQcPermit:
    status = _upper(permit.status_code)
    mutable_statuses = contractor_mutable_statuses or CONTRACTOR_MUTABLE_STATUSES
    if status not in mutable_statuses:
        raise HTTPException(status_code=409, detail="Update is allowed only in DRAFT or RETURNED.")

    provided = set(payload.model_fields_set)
    if "permit_no" in provided:
        permit_no_value = _norm(payload.permit_no)
        if not permit_no_value:
            raise HTTPException(status_code=400, detail="permit_no cannot be empty")
        duplicate = (
            db.query(PermitQcPermit.id)
            .filter(
                PermitQcPermit.id != int(permit.id),
                PermitQcPermit.project_code == permit.project_code,
                PermitQcPermit.permit_no == permit_no_value,
            )
            .first()
        )
        if duplicate:
            raise HTTPException(status_code=409, detail="Permit number already exists for this project.")
        permit.permit_no = permit_no_value

    if "permit_date" in provided:
        permit.permit_date = payload.permit_date
    if "title" in provided:
        title_value = _norm(payload.title)
        if not title_value:
            raise HTTPException(status_code=400, detail="title cannot be empty")
        permit.title = title_value
    if "description" in provided:
        permit.description = _norm(payload.description) or None
    if "wall_name" in provided:
        permit.wall_name = _norm(payload.wall_name) or None
    if "floor_label" in provided:
        permit.floor_label = _norm(payload.floor_label) or None
    if "elevation_start" in provided:
        permit.elevation_start = _norm(payload.elevation_start) or None
    if "elevation_end" in provided:
        permit.elevation_end = _norm(payload.elevation_end) or None

    project_value = _upper(payload.project_code) if "project_code" in provided else _upper(permit.project_code)
    discipline_value = (
        _upper(payload.discipline_code) if "discipline_code" in provided else _upper(permit.discipline_code)
    )
    if "project_code" in provided or "discipline_code" in provided:
        project_value, discipline_value = require_project_and_discipline(
            db,
            project_value,
            discipline_value,
        )
        enforce_scope_access(
            db,
            user,
            project_code=project_value,
            discipline_code=discipline_value,
        )
        permit.project_code = project_value
        permit.discipline_code = discipline_value

    if {"consultant_org_id", "approver_org_id"} & provided:
        permit.consultant_org_id = resolve_permit_approver_org_id(
            db,
            contractor_org_id=int(permit.contractor_org_id or permit.organization_id or 0) or None,
            project_code=_upper(permit.project_code),
            organization_contract_id=permit.organization_contract_id,
            requested_approver_org_id=getattr(payload, "approver_org_id", None) or getattr(payload, "consultant_org_id", None),
        )

    if "work_package" in provided:
        permit.work_package = _upper(payload.work_package) or None
    if "topic_code" in provided:
        permit.topic_code = ensure_topic_exists(db, payload.topic_code)

    contract_fields = {"organization_contract_id", "contract_number", "contract_subject", "contract_block"}
    if contract_fields & provided:
        next_contract_id = (
            payload.organization_contract_id
            if "organization_contract_id" in provided
            else permit.organization_contract_id
        )
        contractor_context_org_id = int(permit.contractor_org_id or permit.organization_id or 0) or None
        if _is_system_admin(user) and next_contract_id:
            contractor_context_org_id = contract_owner_org_id(db, next_contract_id) or contractor_context_org_id
        organization_contract_id, contract_number, contract_subject, contract_block = contract_snapshot(
            db,
            next_contract_id,
            contractor_org_id=contractor_context_org_id,
            fallback_number=payload.contract_number if "contract_number" in provided else permit.contract_number,
            fallback_subject=payload.contract_subject if "contract_subject" in provided else permit.contract_subject,
            fallback_block=payload.contract_block if "contract_block" in provided else permit.contract_block,
        )
        if contractor_context_org_id:
            permit.contractor_org_id = contractor_context_org_id
            permit.organization_id = contractor_context_org_id
        permit.organization_contract_id = organization_contract_id
        permit.contract_number = contract_number
        permit.contract_subject = contract_subject
        permit.contract_block = contract_block

    if ({"project_code", "organization_contract_id"} & provided) and not ({"consultant_org_id", "approver_org_id"} & provided):
        permit.consultant_org_id = resolve_permit_approver_org_id(
            db,
            contractor_org_id=int(permit.contractor_org_id or permit.organization_id or 0) or None,
            project_code=_upper(permit.project_code),
            organization_contract_id=permit.organization_contract_id,
            requested_approver_org_id=permit.consultant_org_id,
        )

    assignment_fields = {
        "template_id",
        "template_assignment_id",
        "project_code",
        "discipline_code",
        "topic_code",
        "work_package",
        "organization_contract_id",
    }
    if assignment_fields & provided:
        if "template_id" in provided and not payload.template_id:
            permit.template_id = None
            permit.template_assignment_id = None
        else:
            requested_assignment = (
                load_template_assignment_or_404(db, payload.template_assignment_id)
                if "template_assignment_id" in provided and payload.template_assignment_id
                else None
            )
            if requested_assignment:
                if payload.template_id and int(payload.template_id) != int(requested_assignment.template_id or 0):
                    raise HTTPException(status_code=400, detail="Selected template does not match the selected assignment.")
                contractor_context_org_id = int(permit.contractor_org_id or permit.organization_id or 0) or None
                validate_assignment_for_contractor(
                    db,
                    requested_assignment,
                    contractor_org_id=contractor_context_org_id,
                )
                scope_project, scope_discipline = assignment_scope_values(
                    payload.project_code if "project_code" in provided else None,
                    payload.discipline_code if "discipline_code" in provided else None,
                    requested_assignment,
                )
                project_value, discipline_value = require_project_and_discipline(
                    db,
                    scope_project or "",
                    scope_discipline or "",
                )
                enforce_scope_access(db, user, project_code=project_value, discipline_code=discipline_value)
                permit.project_code = project_value
                permit.discipline_code = discipline_value
                assignment_work_package = _upper(requested_assignment.work_package) or None
                if assignment_work_package:
                    if (
                        "work_package" in provided
                        and _upper(payload.work_package)
                        and _upper(payload.work_package) != assignment_work_package
                    ):
                        raise HTTPException(
                            status_code=400,
                            detail="Selected work package does not match the selected template assignment.",
                        )
                    permit.work_package = assignment_work_package
                assignment_contract_id = int(requested_assignment.organization_contract_id or 0) or None
                if assignment_contract_id:
                    if (
                        "organization_contract_id" in provided
                        and payload.organization_contract_id
                        and int(payload.organization_contract_id) != assignment_contract_id
                    ):
                        raise HTTPException(
                            status_code=400,
                            detail="Selected contract does not match the selected template assignment.",
                        )
                    organization_contract_id, contract_number, contract_subject, contract_block = contract_snapshot(
                        db,
                        assignment_contract_id,
                        contractor_org_id=contractor_context_org_id,
                        fallback_number=permit.contract_number,
                        fallback_subject=permit.contract_subject,
                        fallback_block=permit.contract_block,
                    )
                    permit.organization_contract_id = organization_contract_id
                    permit.contract_number = contract_number
                    permit.contract_subject = contract_subject
                    permit.contract_block = contract_block
                permit.topic_code = ensure_topic_exists(
                    db,
                    payload.topic_code
                    if "topic_code" in provided
                    else template_assignment_effective_topic(requested_assignment),
                )
            template, assignment = resolve_template_and_assignment_for_permit(
                db,
                template_id=payload.template_id if "template_id" in provided else None,
                template_assignment_id=payload.template_assignment_id if "template_assignment_id" in provided else None,
                project_code=_upper(permit.project_code),
                discipline_code=_upper(permit.discipline_code),
                topic_code=permit.topic_code,
                work_package=permit.work_package,
                contractor_org_id=int(permit.contractor_org_id or permit.organization_id or 0) or None,
                organization_contract_id=permit.organization_contract_id,
            )
            permit.template_id = getattr(template, "id", None)
            permit.template_assignment_id = getattr(assignment, "id", None)
            if template:
                permit.topic_code = topic_code(getattr(template, "topic_code", None)) or permit.topic_code

    permit.updated_by_id = getattr(user, "id", None)
    permit.updated_at = datetime.utcnow()
    record_event(
        db,
        permit_id=int(permit.id),
        event_type="UPDATE",
        created_by_id=getattr(user, "id", None),
        from_status_code=permit.status_code,
        to_status_code=permit.status_code,
    )
    db.commit()
    return load_permit_or_404(db, int(permit.id))


def submit_permit(
    db: Session,
    *,
    permit: PermitQcPermit,
    user: User,
    contractor_submit_statuses: set[str] | None = None,
) -> PermitQcPermit:
    current = _upper(permit.status_code)
    submit_statuses = contractor_submit_statuses or CONTRACTOR_SUBMIT_STATUSES
    if current not in submit_statuses:
        raise HTTPException(status_code=409, detail="Submit is allowed only from DRAFT or RETURNED.")

    if not int(permit.consultant_org_id or 0):
        permit.consultant_org_id = resolve_permit_approver_org_id(
            db,
            contractor_org_id=int(permit.contractor_org_id or permit.organization_id or 0) or None,
            project_code=_upper(permit.project_code),
            organization_contract_id=permit.organization_contract_id,
            requested_approver_org_id=None,
        )

    if not list(permit.stations or []):
        template, assignment = resolve_template_and_assignment_for_permit(
            db,
            template_id=permit.template_id,
            project_code=_upper(permit.project_code),
            discipline_code=_upper(permit.discipline_code),
            topic_code=permit.topic_code,
            work_package=permit.work_package,
            contractor_org_id=int(permit.contractor_org_id or permit.organization_id or 0) or None,
            organization_contract_id=permit.organization_contract_id,
        )
        if not template:
            raise HTTPException(status_code=400, detail="No active template found for this permit.")
        permit.template_id = int(template.id)
        permit.template_assignment_id = getattr(assignment, "id", None) or permit.template_assignment_id
        permit.topic_code = topic_code(getattr(template, "topic_code", None)) or permit.topic_code
        build_station_snapshot(db, permit=permit, template=template)
        db.refresh(permit)

    if current == "RETURNED":
        for station in list(permit.stations or []):
            if _upper(station.status_code) == "RETURNED":
                station.status_code = "PENDING"
                station.reviewed_by_id = None
                station.reviewed_at = None
                station.review_note = None

    transition_permit_status(
        db,
        permit,
        to_status_code="SUBMITTED",
        event_type="SUBMIT" if current == "DRAFT" else "RESUBMIT",
        created_by_id=getattr(user, "id", None),
    )
    db.commit()
    return load_permit_or_404(db, int(permit.id))


def cancel_permit(
    db: Session,
    *,
    permit: PermitQcPermit,
    user: User,
    contractor_cancel_statuses: set[str] | None = None,
    note: str | None = None,
) -> PermitQcPermit:
    current = _upper(permit.status_code)
    cancel_statuses = contractor_cancel_statuses or CONTRACTOR_CANCEL_STATUSES
    if current not in cancel_statuses:
        raise HTTPException(status_code=409, detail="Cancel is not allowed for current permit status.")
    transition_permit_status(
        db,
        permit,
        to_status_code="CANCELLED",
        event_type="CANCEL",
        created_by_id=getattr(user, "id", None),
        note=note,
    )
    db.commit()
    return load_permit_or_404(db, int(permit.id))


def permit_allowed_actions(
    db: Session,
    user: User,
    permit: PermitQcPermit | None,
    *,
    module_key: str,
    contractor_mutable_statuses: set[str] | None = None,
    contractor_cancel_statuses: set[str] | None = None,
    consultant_reviewable_statuses: set[str] | None = None,
) -> dict[str, bool]:
    return review_allowed_actions(
        db,
        user,
        permit,
        module_key=_module_key_or_400(module_key),
        contractor_mutable_statuses=contractor_mutable_statuses or CONTRACTOR_MUTABLE_STATUSES,
        contractor_cancel_statuses=contractor_cancel_statuses or CONTRACTOR_CANCEL_STATUSES,
        consultant_reviewable_statuses=consultant_reviewable_statuses or CONSULTANT_REVIEWABLE_STATUSES,
    )


def list_permits(
    db: Session,
    *,
    user: User,
    module_key: str,
    status_code: str | None,
    project_code: str | None,
    discipline_code: str | None,
    topic_code_value: str | None,
    work_package: str | None,
    organization_contract_id: int | None,
    permit_no: str | None,
    q: str | None,
    date_from: datetime | None,
    date_to: datetime | None,
    skip: int,
    limit: int,
    permit_status_set: set[str] | None = None,
    contractor_mutable_statuses: set[str] | None = None,
    contractor_cancel_statuses: set[str] | None = None,
    consultant_reviewable_statuses: set[str] | None = None,
) -> dict[str, Any]:
    module = _module_key_or_400(module_key)
    status_set = permit_status_set or PERMIT_STATUS_SET
    mutable_statuses = contractor_mutable_statuses or CONTRACTOR_MUTABLE_STATUSES
    cancel_statuses = contractor_cancel_statuses or CONTRACTOR_CANCEL_STATUSES
    reviewable_statuses = consultant_reviewable_statuses or CONSULTANT_REVIEWABLE_STATUSES
    query = db.query(PermitQcPermit).options(joinedload(PermitQcPermit.stations))
    query = apply_scope_query_filters(
        query,
        db,
        user,
        project_column=PermitQcPermit.project_code,
        discipline_column=PermitQcPermit.discipline_code,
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

    status_value = _upper(status_code)
    if status_value:
        query = query.filter(PermitQcPermit.status_code == _status_or_400(status_value, status_set))
    project_value = _upper(project_code)
    if project_value:
        enforce_scope_access(db, user, project_code=project_value)
        query = query.filter(PermitQcPermit.project_code == project_value)
    discipline_value = _upper(discipline_code)
    if discipline_value:
        enforce_scope_access(db, user, discipline_code=discipline_value)
        query = query.filter(PermitQcPermit.discipline_code == discipline_value)
    topic_value = topic_code(topic_code_value)
    if topic_value:
        query = query.filter(PermitQcPermit.topic_code == topic_value)
    work_value = _upper(work_package)
    if work_value:
        query = query.filter(PermitQcPermit.work_package == work_value)
    if organization_contract_id:
        query = query.filter(PermitQcPermit.organization_contract_id == int(organization_contract_id))
    permit_no_value = _norm(permit_no)
    if permit_no_value:
        query = query.filter(PermitQcPermit.permit_no.ilike(f"%{permit_no_value}%"))
    search_value = _norm(q)
    if search_value:
        pattern = f"%{search_value}%"
        query = query.filter(
            or_(
                PermitQcPermit.permit_no.ilike(pattern),
                PermitQcPermit.title.ilike(pattern),
                PermitQcPermit.description.ilike(pattern),
                PermitQcPermit.project_code.ilike(pattern),
                PermitQcPermit.discipline_code.ilike(pattern),
                PermitQcPermit.topic_code.ilike(pattern),
                PermitQcPermit.work_package.ilike(pattern),
                PermitQcPermit.contract_number.ilike(pattern),
                PermitQcPermit.contract_subject.ilike(pattern),
                PermitQcPermit.contract_block.ilike(pattern),
                PermitQcPermit.wall_name.ilike(pattern),
                PermitQcPermit.floor_label.ilike(pattern),
            )
        )
    if date_from:
        query = query.filter(PermitQcPermit.permit_date >= date_from)
    if date_to:
        query = query.filter(PermitQcPermit.permit_date <= date_to)

    total = query.count()
    rows = (
        query.order_by(PermitQcPermit.created_at.desc(), PermitQcPermit.id.desc())
        .offset(skip)
        .limit(limit)
        .all()
    )

    return {
        "ok": True,
        "total": total,
        "data": [
            serialize_permit_summary(
                db,
                user,
                row,
                module_key=module,
                contractor_mutable_statuses=mutable_statuses,
                contractor_cancel_statuses=cancel_statuses,
                consultant_reviewable_statuses=reviewable_statuses,
            )
            for row in rows
        ],
    }


def serialize_permit_check(row: PermitQcPermitCheck) -> dict[str, Any]:
    return {
        "id": row.id,
        "permit_station_id": row.permit_station_id,
        "template_check_id": row.template_check_id,
        "control_item_id": row.control_item_id,
        "check_code": row.check_code,
        "check_label": row.check_label,
        "check_type": row.check_type,
        "is_required": bool(row.is_required),
        "sort_order": int(row.sort_order or 0),
        "value_text": row.value_text,
        "value_bool": row.value_bool,
        "value_number": row.value_number,
        "value_date": _to_iso(row.value_date),
        "note": row.note,
    }


def serialize_permit_station(row: PermitQcPermitStation) -> dict[str, Any]:
    checks = sorted(
        list(row.checks or []),
        key=lambda item: (int(item.sort_order or 0), int(item.id or 0)),
    )
    return {
        "id": row.id,
        "permit_id": row.permit_id,
        "template_station_id": row.template_station_id,
        "station_key": row.station_key,
        "station_label": row.station_label,
        "organization_id": row.organization_id,
        "organization_name": getattr(getattr(row, "organization", None), "name", None),
        "is_required": bool(row.is_required),
        "sort_order": int(row.sort_order or 0),
        "status_code": row.status_code,
        "reviewed_by_id": row.reviewed_by_id,
        "reviewed_by_name": getattr(getattr(row, "reviewed_by", None), "full_name", None),
        "reviewed_at": _to_iso(row.reviewed_at),
        "review_note": row.review_note,
        "checks": [serialize_permit_check(check) for check in checks],
    }


def serialize_attachment(row: PermitQcPermitAttachment) -> dict[str, Any]:
    return {
        "id": row.id,
        "permit_id": row.permit_id,
        "file_name": row.file_name,
        "stored_path": row.stored_path,
        "file_kind": row.file_kind,
        "mime_type": row.mime_type,
        "detected_mime": row.detected_mime,
        "validation_status": row.validation_status,
        "sha256": row.sha256,
        "size_bytes": row.size_bytes,
        "storage_backend": row.storage_backend,
        "uploaded_by_id": row.uploaded_by_id,
        "uploaded_by_name": getattr(getattr(row, "uploaded_by", None), "full_name", None),
        "uploaded_at": _to_iso(row.uploaded_at),
    }


def serialize_event(row: PermitQcPermitEvent) -> dict[str, Any]:
    payload: dict[str, Any] | None = None
    raw_payload = _norm(row.payload_json)
    if raw_payload:
        try:
            parsed = json.loads(raw_payload)
            if isinstance(parsed, dict):
                payload = parsed
        except Exception:
            payload = None
    return {
        "id": row.id,
        "permit_id": row.permit_id,
        "station_id": row.station_id,
        "event_type": row.event_type,
        "from_status_code": row.from_status_code,
        "to_status_code": row.to_status_code,
        "note": row.note,
        "payload": payload,
        "created_by_id": row.created_by_id,
        "created_by_name": getattr(getattr(row, "created_by", None), "full_name", None),
        "created_at": _to_iso(row.created_at),
    }


def list_timeline_events(db: Session, *, permit_id: int) -> list[PermitQcPermitEvent]:
    return (
        db.query(PermitQcPermitEvent)
        .options(joinedload(PermitQcPermitEvent.created_by))
        .filter(PermitQcPermitEvent.permit_id == int(permit_id))
        .order_by(PermitQcPermitEvent.created_at.desc(), PermitQcPermitEvent.id.desc())
        .all()
    )


def serialize_permit_summary(
    db: Session,
    user: User,
    row: PermitQcPermit,
    *,
    module_key: str,
    contractor_mutable_statuses: set[str] | None = None,
    contractor_cancel_statuses: set[str] | None = None,
    consultant_reviewable_statuses: set[str] | None = None,
) -> dict[str, Any]:
    stations = list(row.stations or [])
    required_total = sum(1 for station in stations if bool(station.is_required))
    required_approved = sum(
        1 for station in stations if bool(station.is_required) and _upper(station.status_code) == "APPROVED"
    )
    return {
        "id": row.id,
        "permit_no": row.permit_no,
        "permit_date": _to_iso(row.permit_date),
        "title": row.title,
        "description": row.description,
        "wall_name": row.wall_name,
        "floor_label": row.floor_label,
        "elevation_start": row.elevation_start,
        "elevation_end": row.elevation_end,
        "status_code": row.status_code,
        "project_code": row.project_code,
        "discipline_code": row.discipline_code,
        "topic_code": row.topic_code,
        "template_id": row.template_id,
        "template_assignment_id": row.template_assignment_id,
        "organization_id": row.organization_id,
        "contractor_org_id": row.contractor_org_id,
        "consultant_org_id": row.consultant_org_id,
        "approver_org_id": row.consultant_org_id,
        "organization_contract_id": row.organization_contract_id,
        "work_package": row.work_package,
        "contract_number": row.contract_number,
        "contract_subject": row.contract_subject,
        "contract_block": row.contract_block,
        "contractor_org_name": getattr(getattr(row, "contractor_org", None), "name", None),
        "consultant_org_name": getattr(getattr(row, "consultant_org", None), "name", None),
        "approver_org_name": getattr(getattr(row, "consultant_org", None), "name", None),
        "organization_contract_number": getattr(getattr(row, "organization_contract", None), "contract_number", None),
        "template_assignment_template_name": getattr(
            getattr(getattr(row, "template_assignment", None), "template", None),
            "name",
            None,
        ),
        "submitted_at": _to_iso(row.submitted_at),
        "approved_at": _to_iso(row.approved_at),
        "rejected_at": _to_iso(row.rejected_at),
        "cancelled_at": _to_iso(row.cancelled_at),
        "created_by_id": row.created_by_id,
        "created_by_name": getattr(getattr(row, "created_by", None), "full_name", None),
        "updated_by_id": row.updated_by_id,
        "updated_by_name": getattr(getattr(row, "updated_by", None), "full_name", None),
        "created_at": _to_iso(row.created_at),
        "updated_at": _to_iso(row.updated_at),
        "station_total": len(stations),
        "required_station_total": required_total,
        "required_station_approved": required_approved,
        "allowed_actions": permit_allowed_actions(
            db,
            user,
            row,
            module_key=module_key,
            contractor_mutable_statuses=contractor_mutable_statuses or CONTRACTOR_MUTABLE_STATUSES,
            contractor_cancel_statuses=contractor_cancel_statuses or CONTRACTOR_CANCEL_STATUSES,
            consultant_reviewable_statuses=consultant_reviewable_statuses or CONSULTANT_REVIEWABLE_STATUSES,
        ),
    }


def serialize_permit_detail(
    db: Session,
    user: User,
    row: PermitQcPermit,
    *,
    module_key: str,
    contractor_mutable_statuses: set[str] | None = None,
    contractor_cancel_statuses: set[str] | None = None,
    consultant_reviewable_statuses: set[str] | None = None,
) -> dict[str, Any]:
    stations = sorted(
        list(row.stations or []),
        key=lambda item: (int(item.sort_order or 0), int(item.id or 0)),
    )
    attachments = sorted(
        list(row.attachments or []),
        key=lambda item: (item.uploaded_at or datetime.min, int(item.id or 0)),
        reverse=True,
    )
    events = sorted(
        list(row.events or []),
        key=lambda item: (item.created_at or datetime.min, int(item.id or 0)),
        reverse=True,
    )
    payload = serialize_permit_summary(
        db,
        user,
        row,
        module_key=module_key,
        contractor_mutable_statuses=contractor_mutable_statuses or CONTRACTOR_MUTABLE_STATUSES,
        contractor_cancel_statuses=contractor_cancel_statuses or CONTRACTOR_CANCEL_STATUSES,
        consultant_reviewable_statuses=consultant_reviewable_statuses or CONSULTANT_REVIEWABLE_STATUSES,
    )
    payload["stations"] = [serialize_permit_station(station) for station in stations]
    payload["attachments"] = [serialize_attachment(attachment) for attachment in attachments]
    payload["timeline"] = [serialize_event(event) for event in events]
    return payload


def set_status_fields(
    permit: PermitQcPermit,
    status_code: str,
    *,
    now: datetime | None = None,
) -> str:
    status = str(status_code or "").strip().upper()
    status_time = now or datetime.utcnow()
    permit.status_code = status
    if status == "SUBMITTED":
        permit.submitted_at = status_time
    if status == "APPROVED":
        permit.approved_at = status_time
    if status == "REJECTED":
        permit.rejected_at = status_time
    if status == "CANCELLED":
        permit.cancelled_at = status_time
    return status


def transition_permit_status(
    db: Session,
    permit: PermitQcPermit,
    *,
    to_status_code: str,
    event_type: str,
    created_by_id: int | None,
    station_id: int | None = None,
    note: str | None = None,
    payload: dict[str, Any] | None = None,
) -> str:
    previous = permit.status_code
    next_status = set_status_fields(permit, to_status_code)
    permit.updated_by_id = created_by_id
    permit.updated_at = datetime.utcnow()
    record_event(
        db,
        permit_id=int(permit.id),
        station_id=station_id,
        event_type=event_type,
        created_by_id=created_by_id,
        from_status_code=previous,
        to_status_code=next_status,
        note=note,
        payload=payload,
    )
    return next_status


def record_event(
    db: Session,
    *,
    permit_id: int,
    event_type: str,
    created_by_id: int | None,
    station_id: int | None = None,
    from_status_code: str | None = None,
    to_status_code: str | None = None,
    note: str | None = None,
    payload: dict[str, Any] | None = None,
    created_at: datetime | None = None,
) -> None:
    db.add(
        PermitQcPermitEvent(
            permit_id=permit_id,
            station_id=station_id,
            event_type=_upper(event_type) or "EVENT",
            from_status_code=_upper(from_status_code) or None,
            to_status_code=_upper(to_status_code) or None,
            note=_norm(note) or None,
            payload_json=_json_dumps(payload),
            created_by_id=created_by_id,
            created_at=created_at or datetime.utcnow(),
        )
    )
