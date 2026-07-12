from __future__ import annotations

from datetime import datetime
from typing import Any, Iterable

from fastapi import HTTPException
from sqlalchemy.orm import Session, joinedload

from app.api.dependencies import User, has_permission_for_user
from app.db.models import (
    PermitQcPermit,
    PermitQcPermitAttachment,
    PermitQcPermitStation,
)
from app.services.permit_qc.constants import (
    CONSULTANT_REVIEWABLE_STATUSES,
    CONTRACTOR_CANCEL_STATUSES,
    CONTRACTOR_MUTABLE_STATUSES,
    STATION_APPROVED_LOCKED,
    STATION_CONSULTANT_FORMAL_STATUSES,
    STATION_CONTRACTOR_OWNED_STATUSES,
    STATION_INSPECTION_REQUESTED,
    STATION_LOCKED_STATUSES,
    STATION_REVIEW_ACTIONS,
    STATION_REVIEW_STATUS_MAP,
    canonical_station_status,
)
from app.services.permit_qc.snapshot_service import check_type_or_default


TERMINAL_PERMIT_STATUSES = {"APPROVED", "REJECTED", "CANCELLED"}


def _upper(value: object) -> str:
    return str(value or "").strip().upper()


def _norm(value: object) -> str:
    return str(value or "").strip()


def _check_label(check: Any) -> str:
    return _norm(getattr(check, "check_label", None)) or _norm(getattr(check, "check_code", None)) or "آیتم کنترلی"


def _station_label(station: Any) -> str:
    return _norm(getattr(station, "station_label", None)) or _norm(getattr(station, "station_key", None)) or "ایستگاه"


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


def _value_column_suffix(check_type: str) -> str:
    return "bool" if check_type == "BOOLEAN" else check_type.lower()


def _load_station(db: Session, permit_id: int, station_id: int) -> PermitQcPermitStation:
    station = (
        db.query(PermitQcPermitStation)
        .options(
            joinedload(PermitQcPermitStation.checks),
            joinedload(PermitQcPermitStation.documents),
        )
        .filter(
            PermitQcPermitStation.id == int(station_id),
            PermitQcPermitStation.permit_id == int(permit_id),
        )
        .first()
    )
    if not station:
        raise HTTPException(status_code=404, detail="ایستگاه انتخاب‌شده برای این پرمیت پیدا نشد.")
    return station


def _ensure_permit_open(permit: PermitQcPermit) -> None:
    if _upper(permit.status_code) in TERMINAL_PERMIT_STATUSES:
        raise HTTPException(status_code=409, detail="این پرمیت بسته شده و امکان تغییر ایستگاه‌های آن وجود ندارد.")


def _ensure_consultant_station_access(
    station: PermitQcPermitStation,
    *,
    user_org_id: int | None,
    is_system_admin: bool,
) -> None:
    station_org_id = int(station.organization_id or 0)
    reviewer_org_id = int(user_org_id or 0)
    if not is_system_admin and station_org_id > 0 and reviewer_org_id != station_org_id:
        raise HTTPException(
            status_code=403,
            detail="این ایستگاه به سازمان تأییدکننده شما اختصاص ندارد.",
        )


def _ensure_prior_hold_points_released(
    db: Session,
    *,
    permit_id: int,
    station: PermitQcPermitStation,
) -> None:
    station_order = int(station.sort_order or 0)
    station_id = int(station.id or 0)
    pending_hold_points = (
        db.query(PermitQcPermitStation)
        .filter(
            PermitQcPermitStation.permit_id == int(permit_id),
            PermitQcPermitStation.is_hold_point.is_(True),
            PermitQcPermitStation.status_code != STATION_APPROVED_LOCKED,
        )
        .order_by(PermitQcPermitStation.sort_order.asc(), PermitQcPermitStation.id.asc())
        .all()
    )
    for blocker in pending_hold_points:
        blocker_order = int(blocker.sort_order or 0)
        blocker_id = int(blocker.id or 0)
        is_before_station = blocker_order < station_order or (
            blocker_order == station_order and blocker_id < station_id
        )
        if not is_before_station:
            continue
        blocker_label = _station_label(blocker)
        raise HTTPException(
            status_code=409,
            detail=(
                f"ادامه کار در ایستگاه «{_station_label(station)}» مجاز نیست؛ "
                f"ابتدا Hold Point قبلی «{blocker_label}» باید توسط مشاور تایید و آزادسازی شود."
            ),
        )


def _apply_check_inputs(checks_by_id: dict[int, Any], items: Iterable[Any], *, role: str) -> int:
    count = 0
    for item in list(items or []):
        check_id = int(getattr(item, "check_id", 0) or 0)
        check = checks_by_id.get(check_id)
        if not check:
            raise HTTPException(
                status_code=404,
                detail=f"آیتم کنترلی انتخاب‌شده در این ایستگاه پیدا نشد: {check_id}",
            )
        check_type = check_type_or_default(check.check_type)
        prefix = "contractor_" if role == "contractor" else ""
        value_text = _norm(getattr(item, "value_text", None)) or None
        value_bool = _coerce_bool(getattr(item, "value_bool", None))
        value_number = getattr(item, "value_number", None)
        value_date = getattr(item, "value_date", None)

        setattr(check, f"{prefix}value_text", value_text if check_type == "TEXT" else None)
        setattr(check, f"{prefix}value_bool", value_bool if check_type == "BOOLEAN" else None)
        setattr(check, f"{prefix}value_number", value_number if check_type == "NUMBER" else None)
        setattr(check, f"{prefix}value_date", value_date if check_type == "DATE" else None)
        setattr(check, f"{prefix}note", _norm(getattr(item, "note", None)) or None)
        count += 1
    return count


def _validate_required_checks(
    station: PermitQcPermitStation,
    *,
    role: str,
    require_boolean_acceptance: bool = False,
) -> None:
    prefix = "contractor_" if role == "contractor" else ""
    role_label = "پیمانکار" if role == "contractor" else "مشاور"
    for check in sorted(list(station.checks or []), key=lambda row: (int(row.sort_order or 0), int(row.id or 0))):
        if not bool(check.is_required):
            continue
        check_type = check_type_or_default(check.check_type)
        value = getattr(check, f"{prefix}value_{_value_column_suffix(check_type)}", None)
        missing = value is None if check_type != "TEXT" else not _norm(value)
        if missing:
            raise HTTPException(
                status_code=400,
                detail=f"پیش از ادامه، QC {role_label} برای آیتم اجباری «{_check_label(check)}» تکمیل شود.",
            )
        if require_boolean_acceptance and check_type == "BOOLEAN" and value is False:
            raise HTTPException(
                status_code=400,
                detail=f"آیتم اجباری «{_check_label(check)}» مردود است؛ ایستگاه را عودت دهید یا مقدار را اصلاح کنید.",
            )


def _validate_required_station_documents(
    db: Session,
    *,
    permit_id: int,
    station: PermitQcPermitStation,
) -> None:
    required_documents = [
        document
        for document in list(getattr(station, "documents", []) or [])
        if bool(getattr(document, "is_required", False))
    ]
    if not required_documents:
        return

    required_ids = {
        int(document.id)
        for document in required_documents
        if int(getattr(document, "id", 0) or 0) > 0
    }
    attached_ids = {
        int(row[0])
        for row in (
            db.query(PermitQcPermitAttachment.station_document_id)
            .filter(
                PermitQcPermitAttachment.permit_id == int(permit_id),
                PermitQcPermitAttachment.station_id == int(station.id),
                PermitQcPermitAttachment.station_document_id.in_(required_ids),
            )
            .distinct()
            .all()
        )
        if row[0] is not None
    }
    missing = [document for document in required_documents if int(document.id) not in attached_ids]
    if not missing:
        return
    labels = [
        _norm(getattr(document, "document_label", None))
        or _norm(getattr(document, "document_code", None))
        or "مدرک QC"
        for document in missing
    ]
    preview = "، ".join(labels[:5])
    suffix = f" و {len(labels) - 5} مورد دیگر" if len(labels) > 5 else ""
    raise HTTPException(
        status_code=409,
        detail=f"قبل از ارسال برای بازرسی، مدارک الزامی ایستگاه را پیوست کنید: {preview}{suffix}",
    )


def allowed_actions(
    db: Session,
    user: User,
    permit: PermitQcPermit | None,
    *,
    module_key: str,
    contractor_mutable_statuses: Iterable[str] | None = None,
    contractor_cancel_statuses: Iterable[str] | None = None,
    consultant_reviewable_statuses: Iterable[str] | None = None,
    permission_flags: dict[str, bool] | None = None,
) -> dict[str, bool]:
    module = _upper(module_key)
    mutable_statuses = set(contractor_mutable_statuses or CONTRACTOR_MUTABLE_STATUSES)
    cancel_statuses = set(contractor_cancel_statuses or CONTRACTOR_CANCEL_STATUSES)
    reviewable_statuses = set(consultant_reviewable_statuses or CONSULTANT_REVIEWABLE_STATUSES)

    def can(permission: str) -> bool:
        if permission_flags is not None and permission in permission_flags:
            return bool(permission_flags.get(permission))
        return has_permission_for_user(db, user, permission)

    can_read = can("permit_qc:read")
    can_create = can("permit_qc:create")
    can_update = can("permit_qc:update")
    can_submit = can("permit_qc:submit")
    can_save_contractor_qc = can("permit_qc:save_contractor_qc") or can_update
    can_request_inspection = can("permit_qc:request_inspection") or can_submit
    can_review = can("permit_qc:review")
    can_reject = can("permit_qc:reject") or can_review
    can_upload = can("permit_qc:attachment_upload")
    can_delete = can("permit_qc:attachment_delete")
    can_template = can("permit_qc:template_manage")

    actions = {
        "read": can_read,
        "create": False,
        "update": False,
        "submit": False,
        "resubmit": False,
        "cancel": False,
        "save_contractor_qc": False,
        "request_inspection": False,
        "review": False,
        "reject": False,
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
            actions["cancel"] = can_submit and status in cancel_statuses
            actions["save_contractor_qc"] = can_save_contractor_qc and status in {"SUBMITTED", "UNDER_REVIEW", "RETURNED"}
            actions["request_inspection"] = can_request_inspection and status in {"SUBMITTED", "UNDER_REVIEW", "RETURNED"}
        return actions

    actions["review"] = can_review
    actions["reject"] = can_reject
    actions["attachment_upload"] = can_upload
    actions["attachment_delete"] = can_delete
    actions["template_manage"] = can_template
    if permit:
        actions["review"] = can_review and _upper(permit.status_code) in reviewable_statuses
        actions["reject"] = can_reject and _upper(permit.status_code) in reviewable_statuses
    return actions


def save_contractor_qc(
    db: Session,
    *,
    permit: PermitQcPermit,
    station_id: int,
    checks: Iterable[Any],
    user_id: int | None,
    contractor_mutable_statuses: Iterable[str] | None = None,
) -> PermitQcPermit:
    del contractor_mutable_statuses
    _ensure_permit_open(permit)
    station = _load_station(db, int(permit.id), station_id)
    status = canonical_station_status(station.status_code)
    if status not in STATION_CONTRACTOR_OWNED_STATUSES:
        raise HTTPException(status_code=409, detail="این ایستگاه اکنون در اختیار پیمانکار نیست.")
    _ensure_prior_hold_points_released(db, permit_id=int(permit.id), station=station)

    count = _apply_check_inputs(
        {int(check.id): check for check in list(station.checks or [])},
        checks,
        role="contractor",
    )
    from app.services.permit_qc.permit_workflow_service import load_permit_or_404, record_event

    permit.updated_by_id = user_id
    permit.updated_at = datetime.utcnow()
    record_event(
        db,
        permit_id=int(permit.id),
        station_id=int(station.id),
        event_type="CONTRACTOR_QC_UPDATE",
        created_by_id=user_id,
        from_status_code=permit.status_code,
        to_status_code=permit.status_code,
        payload={
            "actor_role": "contractor",
            "station_key": station.station_key,
            "station_status": status,
            "check_count": count,
        },
    )
    db.commit()
    return load_permit_or_404(db, int(permit.id))


def request_station_inspection(
    db: Session,
    *,
    permit: PermitQcPermit,
    station_id: int,
    note: str | None,
    user_id: int | None,
) -> PermitQcPermit:
    _ensure_permit_open(permit)
    station = _load_station(db, int(permit.id), station_id)
    from_station_status = canonical_station_status(station.status_code)
    if from_station_status not in STATION_CONTRACTOR_OWNED_STATUSES:
        raise HTTPException(status_code=409, detail="این ایستگاه در وضعیت قابل ارسال برای بازرسی نیست.")

    _ensure_prior_hold_points_released(db, permit_id=int(permit.id), station=station)
    _validate_required_checks(station, role="contractor")
    _validate_required_station_documents(db, permit_id=int(permit.id), station=station)
    station.status_code = STATION_INSPECTION_REQUESTED
    station.reviewed_by_id = None
    station.reviewed_at = None
    station.review_note = _norm(note) or None
    db.flush()

    from app.services.permit_qc.permit_workflow_service import load_permit_or_404, transition_permit_status
    from app.services.permit_qc.snapshot_service import recompute_permit_status

    next_status = recompute_permit_status(db, permit)
    transition_permit_status(
        db,
        permit,
        to_status_code=next_status,
        event_type="INSPECTION_REQUEST",
        created_by_id=user_id,
        station_id=int(station.id),
        note=note,
        payload={
            "actor_role": "contractor",
            "station_key": station.station_key,
            "from_station_status": from_station_status,
            "to_station_status": STATION_INSPECTION_REQUESTED,
            "check_count": len(list(station.checks or [])),
            "required_document_count": len(
                [
                    document
                    for document in list(getattr(station, "documents", []) or [])
                    if bool(getattr(document, "is_required", False))
                ]
            ),
        },
    )
    db.commit()
    return load_permit_or_404(db, int(permit.id))


def save_consultant_qc(
    db: Session,
    *,
    permit: PermitQcPermit,
    station_id: int,
    checks: Iterable[Any],
    note: str | None,
    user_id: int | None,
    user_org_id: int | None,
    is_system_admin: bool,
) -> PermitQcPermit:
    _ensure_permit_open(permit)
    station = _load_station(db, int(permit.id), station_id)
    _ensure_consultant_station_access(
        station,
        user_org_id=user_org_id,
        is_system_admin=is_system_admin,
    )
    if canonical_station_status(station.status_code) in STATION_LOCKED_STATUSES:
        raise HTTPException(status_code=409, detail="این ایستگاه تأیید و قفل شده است.")

    count = _apply_check_inputs(
        {int(check.id): check for check in list(station.checks or [])},
        checks,
        role="consultant",
    )
    if _norm(note):
        station.review_note = _norm(note)

    from app.services.permit_qc.permit_workflow_service import load_permit_or_404, record_event

    record_event(
        db,
        permit_id=int(permit.id),
        station_id=int(station.id),
        event_type="CONSULTANT_QC_UPDATE",
        created_by_id=user_id,
        from_status_code=permit.status_code,
        to_status_code=permit.status_code,
        note=note,
        payload={
            "actor_role": "consultant",
            "station_key": station.station_key,
            "station_status": canonical_station_status(station.status_code),
            "check_count": count,
        },
    )
    db.commit()
    return load_permit_or_404(db, int(permit.id))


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
    _ensure_permit_open(permit)
    station = _load_station(db, int(permit.id), station_id)
    _ensure_consultant_station_access(
        station,
        user_org_id=user_org_id,
        is_system_admin=is_system_admin,
    )
    station_status = canonical_station_status(station.status_code)
    if station_status in STATION_LOCKED_STATUSES:
        raise HTTPException(status_code=409, detail="این ایستگاه تایید و قفل شده است.")
    if station_status not in STATION_CONSULTANT_FORMAL_STATUSES:
        raise HTTPException(
            status_code=409,
            detail="تصمیم رسمی مشاور فقط پس از درخواست بازرسی پیمانکار مجاز است.",
        )

    action_value = _upper(action)
    actions = {_upper(item) for item in (station_actions or STATION_REVIEW_ACTIONS)}
    if action_value not in actions:
        raise HTTPException(status_code=400, detail="عملیات بررسی نامعتبر است.")
    if action_value == "RETURN" and not _norm(note):
        raise HTTPException(status_code=400, detail="برای عودت ایستگاه، توضیح علت الزامی است.")
    if action_value == "APPROVE":
        _ensure_prior_hold_points_released(db, permit_id=int(permit.id), station=station)

    check_inputs = list(checks or [])
    _apply_check_inputs(
        {int(check.id): check for check in list(station.checks or [])},
        check_inputs,
        role="consultant",
    )
    if action_value == "APPROVE":
        _validate_required_checks(station, role="consultant", require_boolean_acceptance=True)

    station.status_code = (station_status_map or STATION_REVIEW_STATUS_MAP)[action_value]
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
    if _upper(permit.status_code) not in set(consultant_reviewable_statuses or CONSULTANT_REVIEWABLE_STATUSES):
        raise HTTPException(status_code=409, detail="این پرمیت در وضعیت قابل بررسی نیست.")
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
            "actor_role": "consultant",
            "from_station_status": STATION_INSPECTION_REQUESTED,
            "station_status": station.status_code,
            "station_key": station.station_key,
            "check_count": len(check_inputs),
        },
    )
    db.commit()
    return load_permit_or_404(db, int(permit.id))


def reject_permit(
    db: Session,
    *,
    permit: PermitQcPermit,
    note: str | None,
    user_id: int | None,
    consultant_reviewable_statuses: Iterable[str] | None = None,
) -> PermitQcPermit:
    if _upper(permit.status_code) not in set(consultant_reviewable_statuses or CONSULTANT_REVIEWABLE_STATUSES):
        raise HTTPException(status_code=409, detail="رد نهایی این پرمیت در وضعیت فعلی مجاز نیست.")
    clean_note = _norm(note)
    if not clean_note:
        raise HTTPException(status_code=400, detail="برای رد نهایی پرمیت، توضیح علت رد الزامی است.")

    from app.services.permit_qc.permit_workflow_service import load_permit_or_404, transition_permit_status

    transition_permit_status(
        db,
        permit,
        to_status_code="REJECTED",
        event_type="REVIEW_REJECT",
        created_by_id=user_id,
        note=clean_note,
        payload={"actor_role": "consultant", "decision_scope": "permit"},
    )
    db.commit()
    return load_permit_or_404(db, int(permit.id))
