from __future__ import annotations

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.db.models import (
    PermitQcPermit,
    PermitQcPermitCheck,
    PermitQcPermitStation,
    PermitQcPermitStationDocument,
    PermitQcTemplate,
    PermitQcTemplateCheck,
    PermitQcTemplateStation,
    PermitQcTemplateStationDocument,
)
from app.services.permit_qc.constants import (
    STATION_APPROVED_LOCKED,
    STATION_CONTRACTOR_DRAFT,
    STATION_INSPECTION_REQUESTED,
    STATION_RETURNED_TO_CONTRACTOR,
    canonical_station_status,
)

CHECK_TYPES = {"BOOLEAN", "TEXT", "NUMBER", "DATE"}


def _norm(value: object) -> str:
    return str(value or "").strip()


def _upper(value: object) -> str:
    return _norm(value).upper()


def check_type_or_default(value: str | None) -> str:
    normalized = _upper(value) or "BOOLEAN"
    return normalized if normalized in CHECK_TYPES else "TEXT"


def build_station_snapshot(
    db: Session,
    *,
    permit: PermitQcPermit,
    template: PermitQcTemplate,
) -> None:
    template_stations = (
        db.query(PermitQcTemplateStation)
        .filter(
            PermitQcTemplateStation.template_id == int(template.id),
            PermitQcTemplateStation.is_active.is_(True),
        )
        .order_by(PermitQcTemplateStation.sort_order.asc(), PermitQcTemplateStation.id.asc())
        .all()
    )
    if not template_stations:
        raise HTTPException(status_code=400, detail="Template has no active stations.")

    station_map: dict[int, PermitQcPermitStation] = {}
    for src in template_stations:
        target = PermitQcPermitStation(
            permit_id=int(permit.id),
            template_station_id=int(src.id),
            station_key=_norm(src.station_key),
            station_label=_norm(src.station_label),
            organization_id=src.organization_id,
            is_required=bool(src.is_required) or bool(getattr(src, "is_hold_point", False)),
            is_hold_point=bool(getattr(src, "is_hold_point", False)),
            hold_point_note=_norm(getattr(src, "hold_point_note", None)) or None,
            sort_order=int(src.sort_order or 0),
            status_code=STATION_CONTRACTOR_DRAFT,
        )
        db.add(target)
        db.flush()
        station_map[int(src.id)] = target

    template_station_ids = [int(row.id) for row in template_stations]
    template_checks = (
        db.query(PermitQcTemplateCheck)
        .filter(
            PermitQcTemplateCheck.station_id.in_(template_station_ids),
            PermitQcTemplateCheck.is_active.is_(True),
        )
        .order_by(PermitQcTemplateCheck.sort_order.asc(), PermitQcTemplateCheck.id.asc())
        .all()
    )
    for src in template_checks:
        permit_station = station_map.get(int(src.station_id))
        if not permit_station:
            continue
        db.add(
            PermitQcPermitCheck(
                permit_station_id=int(permit_station.id),
                template_check_id=int(src.id),
                control_item_id=src.control_item_id,
                check_code=_norm(src.check_code),
                check_label=_norm(src.check_label),
                check_type=check_type_or_default(src.check_type),
                is_required=bool(src.is_required),
                sort_order=int(src.sort_order or 0),
            )
        )

    template_documents = (
        db.query(PermitQcTemplateStationDocument)
        .filter(
            PermitQcTemplateStationDocument.station_id.in_(template_station_ids),
            PermitQcTemplateStationDocument.is_active.is_(True),
        )
        .order_by(PermitQcTemplateStationDocument.sort_order.asc(), PermitQcTemplateStationDocument.id.asc())
        .all()
    )
    for src in template_documents:
        permit_station = station_map.get(int(src.station_id))
        if not permit_station:
            continue
        db.add(
            PermitQcPermitStationDocument(
                permit_station_id=int(permit_station.id),
                template_document_id=int(src.id),
                document_code=_norm(src.document_code),
                document_label=_norm(src.document_label),
                is_required=bool(src.is_required),
                sort_order=int(src.sort_order or 0),
            )
        )
    db.flush()


def normalize_review_status(statuses: list[str], required_flags: list[bool]) -> str:
    rows = [(canonical_station_status(status), bool(required)) for status, required in zip(statuses, required_flags)]
    required_rows = [status for status, required in rows if required]
    blocking_optional = [
        status
        for status, required in rows
        if not required and status in {STATION_INSPECTION_REQUESTED, STATION_RETURNED_TO_CONTRACTOR}
    ]
    active_rows = [*required_rows, *blocking_optional]

    if required_rows and all(status == STATION_APPROVED_LOCKED for status in required_rows) and not blocking_optional:
        return "APPROVED"
    if any(status == STATION_RETURNED_TO_CONTRACTOR for status in active_rows):
        return "RETURNED"
    if any(status == STATION_INSPECTION_REQUESTED for status in active_rows):
        return "UNDER_REVIEW"
    return "SUBMITTED"


def recompute_permit_status(db: Session, permit: PermitQcPermit) -> str:
    current = _upper(getattr(permit, "status_code", None))
    if current in {"REJECTED", "CANCELLED"}:
        return current
    if current == "DRAFT":
        return "DRAFT"
    rows = (
        db.query(PermitQcPermitStation.status_code, PermitQcPermitStation.is_required)
        .filter(PermitQcPermitStation.permit_id == int(permit.id))
        .all()
    )
    if not rows:
        return "SUBMITTED"
    statuses = [str(status or "") for status, _ in rows]
    required_flags = [bool(required) for _, required in rows]
    return normalize_review_status(statuses, required_flags)
