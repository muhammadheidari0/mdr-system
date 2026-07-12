from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import HTTPException
from sqlalchemy import or_
from sqlalchemy.orm import Session, joinedload

from app.db.models import (
    Discipline,
    Organization,
    PermitQcControlItem,
    PermitQcTemplate,
    PermitQcTemplateCheck,
    PermitQcTemplateStation,
    PermitQcTemplateStationDocument,
    PermitQcTopic,
    Project,
)
from app.services.permit_qc.snapshot_service import check_type_or_default


def _norm(value: object) -> str:
    return str(value or "").strip()


def _upper(value: object) -> str:
    return _norm(value).upper()


def _lower(value: object) -> str:
    return _norm(value).lower()


def _topic_code(value: object) -> str | None:
    return _upper(value) or None


def _to_iso(value: object) -> str | None:
    return value.isoformat() if hasattr(value, "isoformat") else None


def _code_token(value: object, fallback: str, max_len: int) -> str:
    token = "".join(ch for ch in _upper(value) if ("A" <= ch <= "Z") or ch.isdigit())
    return (token or fallback)[:max_len]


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


def get_template_detail(db: Session, template_id: int) -> PermitQcTemplate:
    row = (
        db.query(PermitQcTemplate)
        .options(
            joinedload(PermitQcTemplate.stations)
            .joinedload(PermitQcTemplateStation.checks)
            .joinedload(PermitQcTemplateCheck.control_item),
            joinedload(PermitQcTemplate.stations).joinedload(PermitQcTemplateStation.documents),
            joinedload(PermitQcTemplate.assignments),
            joinedload(PermitQcTemplate.created_by),
            joinedload(PermitQcTemplate.updated_by),
        )
        .filter(PermitQcTemplate.id == int(template_id))
        .first()
    )
    if not row:
        raise HTTPException(status_code=404, detail="Template not found")
    return row


def serialize_template_check(row: PermitQcTemplateCheck) -> dict[str, Any]:
    control_item = getattr(row, "control_item", None)
    return {
        "id": row.id,
        "station_id": row.station_id,
        "control_item_id": row.control_item_id,
        "control_item_code": getattr(control_item, "code", None),
        "control_item_label": getattr(control_item, "label", None),
        "check_code": row.check_code,
        "check_label": row.check_label,
        "check_type": row.check_type,
        "is_required": bool(row.is_required),
        "is_active": bool(row.is_active),
        "sort_order": int(row.sort_order or 0),
        "created_at": _to_iso(row.created_at),
        "updated_at": _to_iso(row.updated_at),
    }


def serialize_template_station_document(row: PermitQcTemplateStationDocument) -> dict[str, Any]:
    return {
        "id": row.id,
        "station_id": row.station_id,
        "document_code": row.document_code,
        "document_label": row.document_label,
        "is_required": bool(row.is_required),
        "is_active": bool(row.is_active),
        "sort_order": int(row.sort_order or 0),
        "created_at": _to_iso(row.created_at),
        "updated_at": _to_iso(row.updated_at),
    }


def serialize_template_station(row: PermitQcTemplateStation) -> dict[str, Any]:
    checks = sorted(
        list(row.checks or []),
        key=lambda item: (int(item.sort_order or 0), int(item.id or 0)),
    )
    documents = sorted(
        list(getattr(row, "documents", []) or []),
        key=lambda item: (int(item.sort_order or 0), int(item.id or 0)),
    )
    serialized_documents = [serialize_template_station_document(document) for document in documents]
    return {
        "id": row.id,
        "template_id": row.template_id,
        "station_key": row.station_key,
        "station_label": row.station_label,
        "topic_code": row.topic_code,
        "organization_id": row.organization_id,
        "organization_name": getattr(getattr(row, "organization", None), "name", None),
        "is_required": bool(row.is_required),
        "is_hold_point": bool(getattr(row, "is_hold_point", False)),
        "hold_point_note": getattr(row, "hold_point_note", None),
        "is_active": bool(row.is_active),
        "sort_order": int(row.sort_order or 0),
        "checks": [serialize_template_check(check) for check in checks],
        "documents": serialized_documents,
        "required_documents": serialized_documents,
        "created_at": _to_iso(row.created_at),
        "updated_at": _to_iso(row.updated_at),
    }


def serialize_template(row: PermitQcTemplate) -> dict[str, Any]:
    stations = sorted(
        list(row.stations or []),
        key=lambda item: (int(item.sort_order or 0), int(item.id or 0)),
    )
    return {
        "id": row.id,
        "code": row.code,
        "name": row.name,
        "description": row.description,
        "project_code": row.project_code,
        "discipline_code": row.discipline_code,
        "topic_code": row.topic_code,
        "is_active": bool(row.is_active),
        "is_default": bool(row.is_default),
        "station_count": len(stations),
        "check_count": sum(len(station.checks or []) for station in stations),
        "assignment_count": len(list(row.assignments or [])),
        "created_by_id": row.created_by_id,
        "created_by_name": getattr(getattr(row, "created_by", None), "full_name", None),
        "updated_by_id": row.updated_by_id,
        "updated_by_name": getattr(getattr(row, "updated_by", None), "full_name", None),
        "created_at": _to_iso(row.created_at),
        "updated_at": _to_iso(row.updated_at),
        "stations": [serialize_template_station(station) for station in stations],
    }


def list_templates(
    db: Session,
    *,
    project_code: str | None = None,
    discipline_code: str | None = None,
    topic_code: str | None = None,
    include_inactive: bool = False,
) -> list[PermitQcTemplate]:
    query = db.query(PermitQcTemplate).options(
        joinedload(PermitQcTemplate.stations)
        .joinedload(PermitQcTemplateStation.checks)
        .joinedload(PermitQcTemplateCheck.control_item),
        joinedload(PermitQcTemplate.stations).joinedload(PermitQcTemplateStation.documents),
        joinedload(PermitQcTemplate.assignments),
        joinedload(PermitQcTemplate.created_by),
        joinedload(PermitQcTemplate.updated_by),
    )
    if not include_inactive:
        query = query.filter(PermitQcTemplate.is_active.is_(True))

    project_value = _upper(project_code)
    if project_value:
        query = query.filter(or_(PermitQcTemplate.project_code == project_value, PermitQcTemplate.project_code.is_(None)))

    discipline_value = _upper(discipline_code)
    if discipline_value:
        query = query.filter(
            or_(
                PermitQcTemplate.discipline_code == discipline_value,
                PermitQcTemplate.discipline_code.is_(None),
            )
        )

    topic_value = _topic_code(topic_code)
    if topic_value:
        query = query.filter(or_(PermitQcTemplate.topic_code == topic_value, PermitQcTemplate.topic_code.is_(None)))

    return query.order_by(PermitQcTemplate.is_default.desc(), PermitQcTemplate.id.desc()).all()


def generated_template_code(db: Session, row: PermitQcTemplate) -> str:
    row_id = int(getattr(row, "id", 0) or 0)
    base = f"TPL_{row_id:06d}" if row_id else f"TPL_{datetime.utcnow().strftime('%Y%m%d%H%M%S')}"
    candidate = base
    suffix = 2
    while (
        db.query(PermitQcTemplate.id)
        .filter(
            PermitQcTemplate.code == candidate,
            PermitQcTemplate.id != row_id,
        )
        .first()
    ):
        candidate = f"{base}_{suffix}"
        suffix += 1
    return candidate


def generated_template_check_code(db: Session, station: PermitQcTemplateStation, label: str | None = None) -> str:
    station_id = int(getattr(station, "id", 0) or 0)
    station_key = _code_token(getattr(station, "station_key", None), "ST", 8)
    label_key = _code_token(label or getattr(station, "station_label", None), "CHECK", 10)
    seed = datetime.utcnow().strftime("%H%M%S%f")[-8:]
    base = f"{station_key}_{label_key}_{seed}"[:58]
    candidate = base
    suffix = 2
    while (
        db.query(PermitQcTemplateCheck.id)
        .filter(
            PermitQcTemplateCheck.station_id == station_id,
            PermitQcTemplateCheck.check_code == candidate,
        )
        .first()
    ):
        candidate = f"{base[:58]}_{suffix}"
        suffix += 1
    return candidate


def generated_template_document_code(db: Session, station: PermitQcTemplateStation, label: str | None = None) -> str:
    station_id = int(getattr(station, "id", 0) or 0)
    label_key = _code_token(label or "DOC", "DOC", 12)
    seed = datetime.utcnow().strftime("%H%M%S%f")[-8:]
    base = f"{label_key}_{seed}"[:58]
    candidate = base
    suffix = 2
    while (
        db.query(PermitQcTemplateStationDocument.id)
        .filter(
            PermitQcTemplateStationDocument.station_id == station_id,
            PermitQcTemplateStationDocument.document_code == candidate,
        )
        .first()
    ):
        candidate = f"{base[:58]}_{suffix}"
        suffix += 1
    return candidate


def upsert_template(
    db: Session,
    *,
    user_id: int | None,
    template_id: int | None = None,
    code: str | None = None,
    name: str,
    description: str | None = None,
    project_code: str | None = None,
    discipline_code: str | None = None,
    topic_code: str | None = None,
    is_active: bool = True,
    is_default: bool = False,
) -> int:
    project_value = _upper(project_code) or None
    discipline_value = _upper(discipline_code) or None
    topic_value = _ensure_topic_exists(db, topic_code)
    if project_value and not db.query(Project.code).filter(Project.code == project_value).first():
        raise HTTPException(status_code=404, detail="Project not found")
    if discipline_value and not db.query(Discipline.code).filter(Discipline.code == discipline_value).first():
        raise HTTPException(status_code=404, detail="Discipline not found")

    requested_code = _norm(code) or None
    if template_id:
        row = _load_template_or_404(db, int(template_id))
    else:
        row = PermitQcTemplate(created_by_id=user_id, created_at=datetime.utcnow())
        db.add(row)

    row.name = _norm(name)
    row.description = _norm(description) or None
    row.project_code = project_value
    row.discipline_code = discipline_value
    row.topic_code = topic_value
    row.is_active = bool(is_active)
    row.is_default = bool(is_default)
    row.updated_by_id = user_id
    row.updated_at = datetime.utcnow()
    db.flush()

    code_value = requested_code or _norm(getattr(row, "code", None)) or generated_template_code(db, row)
    duplicate = (
        db.query(PermitQcTemplate.id)
        .filter(
            PermitQcTemplate.code == code_value,
            PermitQcTemplate.id != int(row.id or 0),
        )
        .first()
    )
    if duplicate:
        raise HTTPException(status_code=409, detail="Template code already exists.")
    row.code = code_value
    db.flush()

    if row.is_default:
        db.query(PermitQcTemplate).filter(
            PermitQcTemplate.id != int(row.id),
            PermitQcTemplate.project_code == row.project_code,
            PermitQcTemplate.discipline_code == row.discipline_code,
            PermitQcTemplate.topic_code == row.topic_code,
        ).update({"is_default": False}, synchronize_session=False)

    db.commit()
    return int(row.id)


def activate_template(
    db: Session,
    *,
    template_id: int,
    is_active: bool,
    is_default: bool | None = None,
    user_id: int | None = None,
) -> int:
    template = _load_template_or_404(db, int(template_id))
    template.is_active = bool(is_active)
    if is_default is not None:
        template.is_default = bool(is_default)
    template.updated_by_id = user_id
    template.updated_at = datetime.utcnow()
    db.flush()

    if bool(template.is_default):
        db.query(PermitQcTemplate).filter(
            PermitQcTemplate.id != int(template.id),
            PermitQcTemplate.project_code == template.project_code,
            PermitQcTemplate.discipline_code == template.discipline_code,
            PermitQcTemplate.topic_code == template.topic_code,
        ).update({"is_default": False}, synchronize_session=False)

    db.commit()
    return int(template.id)


def upsert_template_station(
    db: Session,
    *,
    template_id: int,
    station_id: int | None = None,
    station_key: str,
    station_label: str,
    topic_code: str | None = None,
    organization_id: int | None = None,
    is_required: bool = True,
    is_hold_point: bool = False,
    hold_point_note: str | None = None,
    is_active: bool = True,
    sort_order: int = 0,
) -> int:
    template = _load_template_or_404(db, int(template_id))
    if station_id:
        station = (
            db.query(PermitQcTemplateStation)
            .filter(
                PermitQcTemplateStation.id == int(station_id),
                PermitQcTemplateStation.template_id == int(template.id),
            )
            .first()
        )
        if not station:
            raise HTTPException(status_code=404, detail="Template station not found")
    else:
        station = PermitQcTemplateStation(template_id=int(template.id), created_at=datetime.utcnow())
        db.add(station)

    station.organization_id = _ensure_organization_exists(db, organization_id, field_name="station")
    station.topic_code = _ensure_topic_exists(db, topic_code)
    station.station_key = _norm(station_key)
    station.station_label = _norm(station_label)
    station.is_hold_point = bool(is_hold_point)
    station.hold_point_note = _norm(hold_point_note) or None
    station.is_required = bool(is_required) or bool(station.is_hold_point)
    station.is_active = bool(is_active)
    station.sort_order = int(sort_order or 0)
    station.updated_at = datetime.utcnow()
    db.commit()
    return int(template.id)


def upsert_template_check(
    db: Session,
    *,
    template_id: int,
    station_id: int,
    check_id: int | None = None,
    control_item_id: int | None = None,
    check_code: str | None = None,
    check_label: str | None = None,
    check_type: str | None = None,
    is_required: bool | None = True,
    is_active: bool = True,
    sort_order: int = 0,
) -> int:
    template = _load_template_or_404(db, int(template_id))
    station = (
        db.query(PermitQcTemplateStation)
        .filter(
            PermitQcTemplateStation.id == int(station_id),
            PermitQcTemplateStation.template_id == int(template.id),
        )
        .first()
    )
    if not station:
        raise HTTPException(status_code=404, detail="Template station not found")

    is_new_check = False
    if check_id:
        check = (
            db.query(PermitQcTemplateCheck)
            .filter(
                PermitQcTemplateCheck.id == int(check_id),
                PermitQcTemplateCheck.station_id == int(station.id),
            )
            .first()
        )
        if not check:
            raise HTTPException(status_code=404, detail="Template check not found")
    else:
        check = PermitQcTemplateCheck(station_id=int(station.id), created_at=datetime.utcnow())
        is_new_check = True

    control_item: PermitQcControlItem | None = None
    if control_item_id:
        control_item = (
            db.query(PermitQcControlItem)
            .filter(PermitQcControlItem.id == int(control_item_id))
            .first()
        )
        if not control_item:
            raise HTTPException(status_code=404, detail="Control item not found")

    label_value = _norm(check_label) or _norm(getattr(control_item, "label", None))
    if not label_value:
        raise HTTPException(status_code=400, detail="check_label is required")
    code_value = _norm(check_code) or _norm(getattr(control_item, "code", None)) or generated_template_check_code(
        db, station, label_value
    )
    for existing in db.query(PermitQcTemplateCheck).filter(PermitQcTemplateCheck.station_id == int(station.id)).all():
        if int(getattr(existing, "id", 0) or 0) == int(getattr(check, "id", 0) or 0):
            continue
        if _upper(getattr(existing, "check_code", None)) == _upper(code_value):
            raise HTTPException(status_code=409, detail="check_code already exists in this station")
        if _lower(getattr(existing, "check_label", None)) == _lower(label_value):
            raise HTTPException(status_code=409, detail="check_label already exists in this station")

    check.control_item_id = getattr(control_item, "id", None)
    check.check_code = code_value
    check.check_label = label_value
    check.check_type = check_type_or_default(check_type or getattr(control_item, "check_type", None))
    check.is_required = bool(is_required if is_required is not None else getattr(control_item, "is_required", True))
    check.is_active = bool(is_active)
    check.sort_order = int(sort_order or 0)
    check.updated_at = datetime.utcnow()
    if is_new_check:
        db.add(check)
    db.commit()
    return int(template.id)


def upsert_template_station_document(
    db: Session,
    *,
    template_id: int,
    station_id: int,
    document_id: int | None = None,
    document_code: str | None = None,
    document_label: str | None = None,
    is_required: bool = True,
    is_active: bool = True,
    sort_order: int = 0,
) -> int:
    template = _load_template_or_404(db, int(template_id))
    station = (
        db.query(PermitQcTemplateStation)
        .filter(
            PermitQcTemplateStation.id == int(station_id),
            PermitQcTemplateStation.template_id == int(template.id),
        )
        .first()
    )
    if not station:
        raise HTTPException(status_code=404, detail="Template station not found")

    if document_id:
        document = (
            db.query(PermitQcTemplateStationDocument)
            .filter(
                PermitQcTemplateStationDocument.id == int(document_id),
                PermitQcTemplateStationDocument.station_id == int(station.id),
            )
            .first()
        )
        if not document:
            raise HTTPException(status_code=404, detail="Template station document not found")
    else:
        document = PermitQcTemplateStationDocument(station_id=int(station.id), created_at=datetime.utcnow())
        db.add(document)

    label_value = _norm(document_label)
    if not label_value:
        raise HTTPException(status_code=400, detail="document_label is required")
    code_value = _upper(document_code) or generated_template_document_code(db, station, label_value)

    for existing in (
        db.query(PermitQcTemplateStationDocument)
        .filter(PermitQcTemplateStationDocument.station_id == int(station.id))
        .all()
    ):
        if int(getattr(existing, "id", 0) or 0) == int(getattr(document, "id", 0) or 0):
            continue
        if _upper(getattr(existing, "document_code", None)) == _upper(code_value):
            raise HTTPException(status_code=409, detail="document_code already exists in this station")
        if _lower(getattr(existing, "document_label", None)) == _lower(label_value):
            raise HTTPException(status_code=409, detail="document_label already exists in this station")

    document.document_code = code_value
    document.document_label = label_value
    document.is_required = bool(is_required)
    document.is_active = bool(is_active)
    document.sort_order = int(sort_order or 0)
    document.updated_at = datetime.utcnow()
    db.commit()
    return int(template.id)
