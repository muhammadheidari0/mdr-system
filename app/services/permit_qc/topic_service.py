from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import HTTPException
from sqlalchemy import inspect, text
from sqlalchemy.orm import Session, joinedload

from app.db.models import PermitQcTopic


def _norm(value: Any) -> str:
    return str(value or "").strip()


def topic_code(value: Any) -> str | None:
    return _norm(value).upper() or None


def topic_category_code(value: Any) -> str:
    return (_norm(value).upper() or "GENERAL")[:64]


def topic_category_label(value: Any, category_code: str | None = None) -> str:
    label = _norm(value)
    if label:
        return label[:255]
    code = _norm(category_code) or "GENERAL"
    if code.upper() == "GENERAL":
        return "عمومی"
    return code[:255]


def _to_iso(value: object) -> str | None:
    return value.isoformat() if hasattr(value, "isoformat") else None


def serialize_topic(row: PermitQcTopic) -> dict[str, Any]:
    return {
        "id": row.id,
        "code": row.code,
        "category_code": row.category_code,
        "category_label": row.category_label,
        "label": row.label,
        "description": row.description,
        "sort_order": int(row.sort_order or 0),
        "is_active": bool(row.is_active),
        "created_by_id": row.created_by_id,
        "created_by_name": getattr(getattr(row, "created_by", None), "full_name", None),
        "updated_by_id": row.updated_by_id,
        "updated_by_name": getattr(getattr(row, "updated_by", None), "full_name", None),
        "created_at": _to_iso(row.created_at),
        "updated_at": _to_iso(row.updated_at),
    }


def ensure_topic_exists(db: Session, topic_code_value: str | None) -> str | None:
    value = topic_code(topic_code_value)
    if not value:
        return None
    exists = db.query(PermitQcTopic.id).filter(PermitQcTopic.code == value).first()
    if not exists:
        raise HTTPException(status_code=404, detail="Permit/QC topic not found")
    return value


def ensure_topic_category_schema(db: Session) -> None:
    """Keep local/dev databases usable when this lightweight catalog evolves."""
    try:
        bind = db.get_bind()
        inspector = inspect(bind)
        if not inspector.has_table("permit_qc_topics"):
            return
        columns = {column["name"] for column in inspector.get_columns("permit_qc_topics")}
        if "category_code" not in columns:
            db.execute(text("ALTER TABLE permit_qc_topics ADD COLUMN category_code VARCHAR(64)"))
        if "category_label" not in columns:
            db.execute(text("ALTER TABLE permit_qc_topics ADD COLUMN category_label VARCHAR(255)"))
        db.execute(
            text(
                """
                UPDATE permit_qc_topics
                SET category_code = CASE
                    WHEN UPPER(COALESCE(code, '')) IN ('CIVIL', 'CONCRETE', 'REBAR') THEN 'CIVIL'
                    WHEN UPPER(COALESCE(code, '')) = 'SAFETY' THEN 'SAFETY'
                    WHEN UPPER(COALESCE(code, '')) = 'INSTALLATION' THEN 'INSTALLATION'
                    WHEN UPPER(COALESCE(code, '')) = 'COMMISSIONING' THEN 'COMMISSIONING'
                    ELSE 'GENERAL'
                END
                WHERE category_code IS NULL OR TRIM(COALESCE(category_code, '')) = ''
                """
            )
        )
        db.execute(
            text(
                """
                UPDATE permit_qc_topics
                SET category_label = CASE
                    WHEN UPPER(COALESCE(category_code, '')) = 'CIVIL' THEN 'ابنیه'
                    WHEN UPPER(COALESCE(category_code, '')) = 'SAFETY' THEN 'ایمنی'
                    WHEN UPPER(COALESCE(category_code, '')) = 'INSTALLATION' THEN 'نصب'
                    WHEN UPPER(COALESCE(category_code, '')) = 'COMMISSIONING' THEN 'راه‌اندازی'
                    ELSE 'عمومی'
                END
                WHERE category_label IS NULL OR TRIM(COALESCE(category_label, '')) = ''
                """
            )
        )
        db.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_permit_qc_topics_category_active_sort "
                "ON permit_qc_topics (category_code, is_active, sort_order)"
            )
        )
        db.commit()
    except Exception:
        db.rollback()
        raise


def list_topics(db: Session, *, include_inactive: bool = False) -> list[PermitQcTopic]:
    ensure_topic_category_schema(db)
    query = db.query(PermitQcTopic).options(
        joinedload(PermitQcTopic.created_by),
        joinedload(PermitQcTopic.updated_by),
    )
    if not include_inactive:
        query = query.filter(PermitQcTopic.is_active.is_(True))
    return (
        query.order_by(
            PermitQcTopic.is_active.desc(),
            PermitQcTopic.category_code.asc(),
            PermitQcTopic.sort_order.asc(),
            PermitQcTopic.code.asc(),
            PermitQcTopic.id.asc(),
        )
        .all()
    )


def upsert_topic(
    db: Session,
    *,
    user_id: int | None,
    code: str | None,
    label: str,
    topic_id: int | None = None,
    category_code: str | None = None,
    category_label: str | None = None,
    description: str | None = None,
    sort_order: int = 0,
    is_active: bool = True,
) -> PermitQcTopic:
    ensure_topic_category_schema(db)
    code_value = topic_code(code)
    category_value = topic_category_code(category_code)
    category_label_value = topic_category_label(category_label, category_value)
    label_value = _norm(label)
    if not code_value:
        raise HTTPException(status_code=400, detail="code is required")
    if not category_value:
        raise HTTPException(status_code=400, detail="category_code is required")
    if not label_value:
        raise HTTPException(status_code=400, detail="label is required")
    if topic_id:
        row = db.query(PermitQcTopic).filter(PermitQcTopic.id == int(topic_id)).first()
        if not row:
            raise HTTPException(status_code=404, detail="Permit/QC topic not found")
    else:
        row = PermitQcTopic(created_by_id=user_id, created_at=datetime.utcnow())
        db.add(row)
    duplicate = (
        db.query(PermitQcTopic.id)
        .filter(PermitQcTopic.code == code_value, PermitQcTopic.id != int(row.id or 0))
        .first()
    )
    if duplicate:
        raise HTTPException(status_code=409, detail="Permit/QC topic code already exists.")
    row.code = code_value
    row.category_code = category_value
    row.category_label = category_label_value
    row.label = label_value
    row.description = _norm(description) or None
    row.sort_order = int(sort_order or 0)
    row.is_active = bool(is_active)
    row.updated_by_id = user_id
    row.updated_at = datetime.utcnow()
    db.commit()
    db.refresh(row)
    return row
