from __future__ import annotations

from datetime import datetime
from typing import Any, Iterable

from fastapi import HTTPException
from sqlalchemy.orm import Session, joinedload

from app.api.dependencies import User, has_permission_for_user
from app.db.models import PermitQcPermit, PermitQcPermitStation
from app.services.permit_qc.constants import (
    CONSULTANT_REVIEWABLE_STATUSES,
    CONTRACTOR_CANCEL_STATUSES,
    CONTRACTOR_MUTABLE_STATUSES,
    STATION_REVIEW_ACTIONS,
    STATION_REVIEW_STATUS_MAP,
)
from app.services.permit_qc.snapshot_service import check_type_or_default


def _upper(value: object) -> str:
    return str(value or "").strip().upper()


def _norm(value: object) -> str:
    return str(value or "").strip()


def _coerce_bool(value: Any) -> bool | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    raw = str(value or "").strip().lower()
    if raw in {"1", "true", "yes", "on"}:
        return True
    if raw in {"0", "false", "no", "off"}:
        return False
    return None


def allowed_actions(
    db: Session,
    user: User,
    permit: PermitQcPermit | None,
    *,
    module_key: str,
    contractor_mutable_statuses: Iterable[str] | None = None,
    contractor_cancel_statuses: Iterable[str] | None = None,
    consultant_reviewable_statuses: Iterable[str] | None = None,
) -> dict[str, bool]:
    module = _upper(module_key)
    mutable_statuses = set(contractor_mutable_statuses or CONTRACTOR_MUTABLE_STATUSES)
    cancel_statuses = set(contractor_cancel_statuses or CONTRACTOR_CANCEL_STATUSES)
    reviewable_statuses = set(consultant_reviewable_statuses or CONSULTANT_REVIEWABLE_STATUSES)
    can_read = has_permission_for_user(db, user, "permit_qc:read")
    can_create = has_permission_for_user(db, user, "permit_qc:create")
    can_update = has_permission_for_user(db, user, "permit_qc:update")
    can_submit = has_permission_for_user(db, user, "permit_qc:submit")
    can_review = has_permission_for_user(db, user, "permit_qc:review")
    can_upload = has_permission_for_user(db, user, "permit_qc:attachment_upload")
    can_delete = has_permission_for_user(db, user, "permit_qc:attachment_delete")
    can_template = has_permission_for_user(db, user, "permit_qc:template_manage")

    actions = {
        "read": can_read,
        "create": False,
        "update": False,
        "submit": False,
        "resubmit": False,
        "cancel": False,
        "review": False,
        "attachment_upload": False,
        "attachment_delete": False,
        "template_manage": False,
    }

    if module == "CONTRACTOR":
        actions["create"] = can_create
        actions["attachment_upload"] = can_upload
        actions["attachment_delete"] = can_delete
        if permit:
            status = _upper(permit.status_code)
            actions["update"] = can_update and status in mutable_statuses
            actions["submit"] = can_submit and status == "DRAFT"
            actions["resubmit"] = can_submit and status == "RETURNED"
            actions["cancel"] = can_submit and status in cancel_statuses
        return actions

    actions["review"] = can_review
    actions["attachment_upload"] = can_upload
    actions["attachment_delete"] = can_delete
    actions["template_manage"] = can_template
    if permit:
        status = _upper(permit.status_code)
        actions["review"] = can_review and status in reviewable_statuses
    return actions


def apply_station_review(
    db: Session,
    *,
    permit: PermitQcPermit,
    station_id: int,
    action: str,
    checks: Iterable[Any],
    note: str | None,
    user_id: int | None,
    user_org_id: int | None,
    is_system_admin: bool,
    station_actions: Iterable[str] | None = None,
    station_status_map: dict[str, str] | None = None,
) -> tuple[PermitQcPermitStation, str]:
    station = (
        db.query(PermitQcPermitStation)
        .options(joinedload(PermitQcPermitStation.checks))
        .filter(
            PermitQcPermitStation.id == int(station_id),
            PermitQcPermitStation.permit_id == int(permit.id),
        )
        .first()
    )
    if not station:
        raise HTTPException(status_code=404, detail="Station not found for this permit.")

    station_actions_set = {_upper(item) for item in (station_actions or STATION_REVIEW_ACTIONS)}
    station_status_lookup = station_status_map or STATION_REVIEW_STATUS_MAP
    action_value = _upper(action)
    if action_value not in station_actions_set:
        raise HTTPException(status_code=400, detail=f"Invalid review action: {action}")
    if action_value in {"RETURN", "REJECT"} and not _norm(note):
        raise HTTPException(status_code=400, detail="Review note is required for RETURN/REJECT.")

    station_org_id = int(station.organization_id or 0)
    reviewer_org_id = int(user_org_id or 0)
    if (
        not is_system_admin
        and station_org_id > 0
        and reviewer_org_id > 0
        and station_org_id != reviewer_org_id
    ):
        raise HTTPException(status_code=403, detail="Review access denied for target station organization.")

    check_inputs = list(checks or [])
    checks_by_id = {int(check.id): check for check in list(station.checks or [])}
    for item in check_inputs:
        check_id = int(getattr(item, "check_id", 0) or 0)
        check = checks_by_id.get(check_id)
        if not check:
            raise HTTPException(status_code=404, detail=f"Check not found in this station: {check_id}")
        check_type = check_type_or_default(check.check_type)
        if check_type == "BOOLEAN":
            parsed = _coerce_bool(getattr(item, "value_bool", None))
            if parsed is None and check.is_required:
                raise HTTPException(
                    status_code=400,
                    detail=f"value_bool is required for BOOLEAN check `{check.check_code}`",
                )
            check.value_bool = parsed
            check.value_text = None
            check.value_number = None
            check.value_date = None
        elif check_type == "NUMBER":
            value_number = getattr(item, "value_number", None)
            if value_number is None and check.is_required:
                raise HTTPException(
                    status_code=400,
                    detail=f"value_number is required for NUMBER check `{check.check_code}`",
                )
            check.value_number = value_number
            check.value_text = None
            check.value_bool = None
            check.value_date = None
        elif check_type == "DATE":
            value_date = getattr(item, "value_date", None)
            if value_date is None and check.is_required:
                raise HTTPException(
                    status_code=400,
                    detail=f"value_date is required for DATE check `{check.check_code}`",
                )
            check.value_date = value_date
            check.value_text = None
            check.value_bool = None
            check.value_number = None
        else:
            text_value = _norm(getattr(item, "value_text", None))
            if not text_value and check.is_required:
                raise HTTPException(
                    status_code=400,
                    detail=f"value_text is required for TEXT check `{check.check_code}`",
                )
            check.value_text = text_value or None
            check.value_bool = None
            check.value_number = None
            check.value_date = None
        check.note = _norm(getattr(item, "note", None)) or None

    if action_value == "APPROVE":
        for check in sorted(list(station.checks or []), key=lambda item: (int(item.sort_order or 0), int(item.id or 0))):
            if not bool(check.is_required):
                continue
            check_type = check_type_or_default(check.check_type)
            missing = False
            if check_type == "BOOLEAN":
                missing = check.value_bool is None
            elif check_type == "NUMBER":
                missing = check.value_number is None
            elif check_type == "DATE":
                missing = check.value_date is None
            else:
                missing = not _norm(check.value_text)
            if missing:
                raise HTTPException(
                    status_code=400,
                    detail=f"Required check `{check.check_code}` must be filled before APPROVE.",
                )

    station.status_code = station_status_lookup[action_value]
    station.reviewed_by_id = user_id
    station.reviewed_at = datetime.utcnow()
    station.review_note = _norm(note) or None
    db.flush()
    return station, action_value


def review_permit(
    db: Session,
    *,
    permit: PermitQcPermit,
    station_id: int,
    action: str,
    checks: Iterable[Any],
    note: str | None,
    user_id: int | None,
    user_org_id: int | None,
    is_system_admin: bool,
    consultant_reviewable_statuses: Iterable[str] | None = None,
    station_actions: Iterable[str] | None = None,
    station_status_map: dict[str, str] | None = None,
) -> PermitQcPermit:
    current = _upper(permit.status_code)
    reviewable_statuses = set(consultant_reviewable_statuses or CONSULTANT_REVIEWABLE_STATUSES)
    if current not in reviewable_statuses:
        raise HTTPException(status_code=409, detail="Review is allowed only on SUBMITTED or UNDER_REVIEW.")

    check_inputs = list(checks or [])
    station, action_value = apply_station_review(
        db,
        permit=permit,
        station_id=station_id,
        action=action,
        checks=check_inputs,
        note=note,
        user_id=user_id,
        user_org_id=user_org_id,
        is_system_admin=is_system_admin,
        station_actions=station_actions,
        station_status_map=station_status_map,
    )

    from app.services.permit_qc.permit_workflow_service import load_permit_or_404, transition_permit_status
    from app.services.permit_qc.snapshot_service import recompute_permit_status

    next_status = recompute_permit_status(db, permit)
    transition_permit_status(
        db,
        permit,
        to_status_code=next_status,
        event_type=f"REVIEW_{action_value}",
        created_by_id=user_id,
        station_id=int(station.id),
        note=note,
        payload={
            "station_status": station.status_code,
            "station_key": station.station_key,
            "check_count": len(check_inputs),
        },
    )
    db.commit()
    return load_permit_or_404(db, int(permit.id))
