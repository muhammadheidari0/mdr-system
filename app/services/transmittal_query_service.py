from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import func
from sqlalchemy.orm import Session, aliased

from app.api.dependencies import apply_scope_query_filters
from app.db.models import Transmittal, TransmittalDoc
from app.services.transmittal_options import transmittal_options_payload

STATE_DRAFT = "draft"
STATE_ISSUED = "issued"
STATE_VOID = "void"


def _normalize_code(value: Any, fallback: str = "") -> str:
    return str(value or fallback).strip().upper()


def _normalize_state(value: Any) -> str:
    state = str(value or "").strip().lower()
    if state in {STATE_DRAFT, STATE_ISSUED, STATE_VOID}:
        return state
    return STATE_ISSUED


def _state_record(transmittal: Transmittal) -> dict[str, str | None]:
    status = _normalize_state(getattr(transmittal, "lifecycle_status", None))
    if not getattr(transmittal, "lifecycle_status", None):
        status = STATE_ISSUED if transmittal.send_date else STATE_DRAFT
    voided_at = getattr(transmittal, "voided_at", None)
    return {
        "status": status,
        "void_reason": getattr(transmittal, "void_reason", None),
        "voided_by": getattr(transmittal, "voided_by", None),
        "voided_at": voided_at.isoformat() if voided_at else None,
    }


def _option_label_maps(db: Session) -> dict[str, dict[str, str]]:
    payload = transmittal_options_payload(db, active_only=True)
    output: dict[str, dict[str, str]] = {}
    for group in ("direction_options", "recipient_options", "sender_options"):
        rows = payload.get(group) or []
        output[group] = {
            _normalize_code(row.get("code")): str(row.get("label") or row.get("code") or "").strip()
            for row in rows
            if _normalize_code(row.get("code"))
        }
    return output


def _label(labels: dict[str, dict[str, str]], group: str, code: Any, fallback: str = "-") -> str:
    normalized = _normalize_code(code)
    if not normalized:
        return fallback
    return labels.get(group, {}).get(normalized) or normalized


def _sender_label(labels: dict[str, dict[str, str]], code: Any) -> str:
    normalized = _normalize_code(code)
    if not normalized:
        return "-"
    recipient_label = _label(labels, "recipient_options", normalized, normalized)
    if recipient_label != normalized:
        return recipient_label
    if normalized in {"I", "O"}:
        return _label(labels, "direction_options", normalized, normalized)
    return recipient_label


def list_transmittals(
    db: Session,
    user: Any,
    *,
    skip: int = 0,
    limit: int = 50,
) -> list[dict[str, Any]]:
    doc_counts = (
        db.query(
            TransmittalDoc.transmittal_id.label("transmittal_id"),
            func.count(TransmittalDoc.id).label("doc_count"),
            func.min(TransmittalDoc.id).label("first_doc_id"),
        )
        .group_by(TransmittalDoc.transmittal_id)
        .subquery()
    )
    first_doc = aliased(TransmittalDoc)
    scoped_query = apply_scope_query_filters(
        db.query(
            Transmittal,
            func.coalesce(doc_counts.c.doc_count, 0).label("doc_count"),
            first_doc.document_title.label("first_document_title"),
        ),
        db,
        user,
        project_column=Transmittal.project_code,
    )
    rows = (
        scoped_query.outerjoin(doc_counts, doc_counts.c.transmittal_id == Transmittal.id)
        .outerjoin(first_doc, first_doc.id == doc_counts.c.first_doc_id)
        .order_by(Transmittal.created_at.desc())
        .offset(skip)
        .limit(limit)
        .all()
    )
    labels = _option_label_maps(db)
    output: list[dict[str, Any]] = []
    for transmittal, doc_count, first_title in rows:
        state = _state_record(transmittal)
        sender_label = _sender_label(labels, transmittal.sender)
        receiver_label = _label(labels, "recipient_options", transmittal.receiver)
        direction_label = _label(labels, "direction_options", getattr(transmittal, "direction", None), "O")
        output.append(
            {
                "id": transmittal.id,
                "transmittal_no": transmittal.id,
                "subject": str(first_title or "").strip() or f"{sender_label} -> {receiver_label}",
                "created_at": transmittal.created_at,
                "doc_count": int(doc_count or 0),
                "status": state["status"],
                "direction": getattr(transmittal, "direction", None),
                "sender_label": sender_label,
                "receiver_label": receiver_label,
                "direction_label": direction_label,
                "location_zone": getattr(transmittal, "location_zone", None),
                "void_reason": state["void_reason"],
                "voided_by": state["voided_by"],
                "voided_at": state["voided_at"],
            }
        )
    return output


def transmittal_stats_summary(db: Session, user: Any) -> dict[str, Any]:
    scoped_query = apply_scope_query_filters(
        db.query(Transmittal),
        db,
        user,
        project_column=Transmittal.project_code,
    )
    total = scoped_query.count()

    now = datetime.utcnow()
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    next_month = (
        month_start.replace(year=month_start.year + 1, month=1)
        if month_start.month == 12
        else month_start.replace(month=month_start.month + 1)
    )
    this_month = scoped_query.filter(
        Transmittal.created_at >= month_start,
        Transmittal.created_at < next_month,
    ).count()
    last_created = (
        scoped_query.with_entities(Transmittal.id)
        .order_by(Transmittal.created_at.desc())
        .first()
    )
    return {
        "total_transmittals": total,
        "this_month": this_month,
        "last_created": last_created[0] if last_created else "-",
    }
