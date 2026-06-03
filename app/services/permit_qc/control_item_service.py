from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import HTTPException
from sqlalchemy.orm import Session, joinedload

from app.db.models import PermitQcControlItem
from app.services.permit_qc.snapshot_service import check_type_or_default
from app.services.permit_qc.topic_service import ensure_topic_exists


def _norm(value: Any) -> str:
    return str(value or "").strip()


def _upper(value: Any) -> str:
    return _norm(value).upper()


def _to_iso(value: object) -> str | None:
    return value.isoformat() if hasattr(value, "isoformat") else None


def serialize_control_item(row: PermitQcControlItem) -> dict[str, Any]:
    return {
        "id": row.id,
        "code": row.code,
        "label": row.label,
        "description": row.description,
        "topic_code": row.topic_code,
        "check_type": row.check_type,
        "is_required": bool(row.is_required),
        "is_active": bool(row.is_active),
        "sort_order": int(row.sort_order or 0),
        "created_by_id": row.created_by_id,
        "created_by_name": getattr(getattr(row, "created_by", None), "full_name", None),
        "updated_by_id": row.updated_by_id,
        "updated_by_name": getattr(getattr(row, "updated_by", None), "full_name", None),
        "created_at": _to_iso(row.created_at),
        "updated_at": _to_iso(row.updated_at),
    }


def list_control_items(db: Session, *, include_inactive: bool = False) -> list[PermitQcControlItem]:
    query = db.query(PermitQcControlItem).options(
        joinedload(PermitQcControlItem.created_by),
        joinedload(PermitQcControlItem.updated_by),
    )
    if not include_inactive:
        query = query.filter(PermitQcControlItem.is_active.is_(True))
    return (
        query.order_by(
            PermitQcControlItem.is_active.desc(),
            PermitQcControlItem.sort_order.asc(),
            PermitQcControlItem.code.asc(),
            PermitQcControlItem.id.asc(),
        )
        .all()
    )


def upsert_control_item(
    db: Session,
    *,
    user_id: int | None,
    code: str,
    label: str,
    control_item_id: int | None = None,
    description: str | None = None,
    topic_code: str | None = None,
    check_type: str | None = None,
    is_required: bool = True,
    is_active: bool = True,
    sort_order: int = 0,
) -> PermitQcControlItem:
    code_value = _upper(code)
    label_value = _norm(label)
    if not code_value:
        raise HTTPException(status_code=400, detail="code is required")
    if not label_value:
        raise HTTPException(status_code=400, detail="label is required")
    if control_item_id:
        row = db.query(PermitQcControlItem).filter(PermitQcControlItem.id == int(control_item_id)).first()
        if not row:
            raise HTTPException(status_code=404, detail="Control item not found")
    else:
        row = PermitQcControlItem(created_by_id=user_id, created_at=datetime.utcnow())
        db.add(row)
    duplicate = (
        db.query(PermitQcControlItem.id)
        .filter(PermitQcControlItem.code == code_value, PermitQcControlItem.id != int(row.id or 0))
        .first()
    )
    if duplicate:
        raise HTTPException(status_code=409, detail="Control item code already exists.")
    row.code = code_value
    row.label = label_value
    row.description = _norm(description) or None
    row.topic_code = ensure_topic_exists(db, topic_code)
    row.check_type = check_type_or_default(check_type)
    row.is_required = bool(is_required)
    row.is_active = bool(is_active)
    row.sort_order = int(sort_order or 0)
    row.updated_by_id = user_id
    row.updated_at = datetime.utcnow()
    db.commit()
    db.refresh(row)
    return row
