from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Optional

from fastapi import HTTPException
from sqlalchemy import func, or_
from sqlalchemy.orm import Session, selectinload

from app.api.dependencies import apply_scope_query_filters
from app.db.models import (
    Correspondence,
    CorrespondenceAction,
    CorrespondenceAttachment,
    CorrespondenceTagAssignment,
    DocumentTag,
)


def _norm(value: Optional[str]) -> str:
    return str(value or "").strip()


def _norm_upper(value: Optional[str]) -> str:
    return _norm(value).upper()


def _parse_filter_date(value: Optional[str], field_name: str) -> Optional[datetime]:
    raw = _norm(value)
    if not raw:
        return None
    try:
        return datetime.strptime(raw, "%Y-%m-%d")
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid `{field_name}` format (YYYY-MM-DD expected).",
        ) from exc


def _direction_code(value: Optional[str]) -> str:
    normalized = _norm(value).upper()
    if normalized in {"I", "IN", "INBOUND"}:
        return "I"
    return "O"


def _counts_for_rows(db: Session, correspondence_ids: list[int]) -> tuple[dict[int, int], dict[int, int], dict[int, int]]:
    if not correspondence_ids:
        return {}, {}, {}

    action_counts = {
        int(row.correspondence_id): int(row.count)
        for row in (
            db.query(
                CorrespondenceAction.correspondence_id.label("correspondence_id"),
                func.count(CorrespondenceAction.id).label("count"),
            )
            .filter(CorrespondenceAction.correspondence_id.in_(correspondence_ids))
            .group_by(CorrespondenceAction.correspondence_id)
            .all()
        )
    }
    open_action_counts = {
        int(row.correspondence_id): int(row.count)
        for row in (
            db.query(
                CorrespondenceAction.correspondence_id.label("correspondence_id"),
                func.count(CorrespondenceAction.id).label("count"),
            )
            .filter(
                CorrespondenceAction.correspondence_id.in_(correspondence_ids),
                CorrespondenceAction.is_closed.is_(False),
            )
            .group_by(CorrespondenceAction.correspondence_id)
            .all()
        )
    }
    attachment_counts = {
        int(row.correspondence_id): int(row.count)
        for row in (
            db.query(
                CorrespondenceAttachment.correspondence_id.label("correspondence_id"),
                func.count(CorrespondenceAttachment.id).label("count"),
            )
            .filter(
                CorrespondenceAttachment.correspondence_id.in_(correspondence_ids),
                CorrespondenceAttachment.file_kind == "attachment",
                CorrespondenceAttachment.deleted_at.is_(None),
            )
            .group_by(CorrespondenceAttachment.correspondence_id)
            .all()
        )
    }
    return action_counts, open_action_counts, attachment_counts


def _serialize_tag_payload(row: DocumentTag | None) -> dict[str, Any]:
    if not row:
        return {"id": 0, "name": None, "color": None}
    return {
        "id": int(getattr(row, "id", 0) or 0),
        "scope": getattr(row, "scope", None) or "correspondence",
        "name": getattr(row, "name", None),
        "color": getattr(row, "color", None),
    }


def _serialize_correspondence_tag_assignments(
    rows: list[CorrespondenceTagAssignment] | None,
) -> list[dict[str, Any]]:
    payload: list[dict[str, Any]] = []
    for row in rows or []:
        tag = getattr(row, "tag", None)
        tag_id = int(getattr(tag, "id", 0) or getattr(row, "tag_id", 0) or 0)
        if tag_id <= 0:
            continue
        payload.append(_serialize_tag_payload(tag))
    return payload


def _serialize_correspondence(
    row: Correspondence,
    *,
    action_counts: Optional[dict[int, int]] = None,
    open_action_counts: Optional[dict[int, int]] = None,
    attachment_counts: Optional[dict[int, int]] = None,
) -> dict[str, Any]:
    action_counts = action_counts or {}
    open_action_counts = open_action_counts or {}
    attachment_counts = attachment_counts or {}
    tags = _serialize_correspondence_tag_assignments(list(getattr(row, "tag_assignments", None) or []))
    return {
        "id": row.id,
        "project_code": row.project_code,
        "issuing_code": row.issuing_code,
        "issuing_name": getattr(getattr(row, "issuing_entity", None), "name_e", None),
        "category_code": row.category_code,
        "category_name": getattr(getattr(row, "category", None), "name_e", None),
        "category_name_e": getattr(getattr(row, "category", None), "name_e", None),
        "category_name_p": getattr(getattr(row, "category", None), "name_p", None),
        "department_code": row.department_code,
        "department_name": getattr(getattr(row, "department", None), "name_e", None),
        "discipline_code": row.discipline_code,
        "doc_type": row.doc_type,
        "direction": row.direction,
        "reference_no": row.reference_no,
        "subject": row.subject,
        "sender": row.sender,
        "recipient": row.recipient,
        "cc_recipients": row.cc_recipients,
        "corr_date": row.corr_date.isoformat() if row.corr_date else None,
        "due_date": row.due_date.isoformat() if row.due_date else None,
        "status": row.status,
        "priority": row.priority,
        "notes": row.notes,
        "created_by_id": row.created_by_id,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
        "tag_id": int(tags[0]["id"]) if tags else None,
        "tag_ids": [int(item["id"]) for item in tags],
        "tags": tags,
        "actions_count": int(action_counts.get(int(row.id), 0)),
        "open_actions_count": int(open_action_counts.get(int(row.id), 0)),
        "attachments_count": int(attachment_counts.get(int(row.id), 0)),
    }


def _is_open_correspondence(row: Correspondence) -> bool:
    return _norm(row.status).lower() == "open"


def _serialize_correspondence_report_row(
    row: Correspondence,
    *,
    now: datetime,
    action_counts: Optional[dict[int, int]] = None,
    open_action_counts: Optional[dict[int, int]] = None,
    attachment_counts: Optional[dict[int, int]] = None,
) -> dict[str, Any]:
    payload = _serialize_correspondence(
        row,
        action_counts=action_counts,
        open_action_counts=open_action_counts,
        attachment_counts=attachment_counts,
    )
    due_date = row.due_date
    corr_date = row.corr_date
    is_overdue = bool(_is_open_correspondence(row) and due_date and due_date < now)
    payload.update(
        {
            "is_overdue": is_overdue,
            "aging_days": max(0, (now.date() - due_date.date()).days) if is_overdue and due_date else None,
            "response_window_days": (
                max(0, (due_date.date() - corr_date.date()).days)
                if due_date and corr_date
                else None
            ),
        }
    )
    return payload


def _scoped_query(db: Session, user: Any):
    if hasattr(user, "allowed_project_codes"):
        query = db.query(Correspondence)
        allowed_projects = [str(item or "").strip().upper() for item in getattr(user, "allowed_project_codes", []) or []]
        if allowed_projects:
            query = query.filter(Correspondence.project_code.in_(allowed_projects))
        return query
    return apply_scope_query_filters(
        db.query(Correspondence),
        db,
        user,
        project_column=Correspondence.project_code,
    )


def _with_list_relations(query):
    return query.options(
        selectinload(Correspondence.issuing_entity),
        selectinload(Correspondence.category),
        selectinload(Correspondence.department),
        selectinload(Correspondence.tag_assignments).selectinload(CorrespondenceTagAssignment.tag),
    )


def dashboard_payload(db: Session, user: Any) -> dict[str, Any]:
    query = _scoped_query(db, user)
    now = datetime.utcnow()
    today_start = datetime(year=now.year, month=now.month, day=now.day)
    today_end = today_start + timedelta(days=1)

    actions_query = (
        db.query(CorrespondenceAction)
        .join(Correspondence, Correspondence.id == CorrespondenceAction.correspondence_id)
    )
    actions_query = apply_scope_query_filters(
        actions_query,
        db,
        user,
        project_column=Correspondence.project_code,
    )
    return {
        "ok": True,
        "stats": {
            "total": query.count(),
            "open": query.filter(func.lower(Correspondence.status) == "open").count(),
            "overdue": query.filter(
                func.lower(Correspondence.status) == "open",
                Correspondence.due_date.is_not(None),
                Correspondence.due_date < now,
            ).count(),
            "today": query.filter(
                Correspondence.corr_date >= today_start,
                Correspondence.corr_date < today_end,
            ).count(),
            "open_actions": actions_query.filter(CorrespondenceAction.is_closed.is_(False)).count(),
        },
    }


def list_payload(
    db: Session,
    user: Any,
    *,
    skip: int = 0,
    limit: int = 50,
    search: Optional[str] = None,
    project_code: Optional[str] = None,
    issuing_code: Optional[str] = None,
    category_code: Optional[str] = None,
    department_code: Optional[str] = None,
    discipline_code: Optional[str] = None,
    tag_id: Optional[int] = None,
    doc_type: Optional[str] = None,
    direction: Optional[str] = None,
    status: Optional[str] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
) -> dict[str, Any]:
    query = _with_list_relations(_scoped_query(db, user))
    query = _apply_filters(
        query,
        project_code=project_code,
        issuing_code=issuing_code,
        category_code=category_code,
        department_code=department_code,
        discipline_code=discipline_code,
        tag_id=tag_id,
        doc_type=doc_type,
        direction=direction,
        status=status,
        search=search,
        date_from=date_from,
        date_to=date_to,
    )
    total = query.count()
    rows = (
        query.order_by(Correspondence.corr_date.desc(), Correspondence.id.desc())
        .offset(max(0, skip))
        .limit(max(1, min(limit, 200)))
        .all()
    )
    row_ids = [int(row.id) for row in rows]
    action_counts, open_action_counts, attachment_counts = _counts_for_rows(db, row_ids)
    return {
        "ok": True,
        "total": total,
        "data": [
            _serialize_correspondence(
                row,
                action_counts=action_counts,
                open_action_counts=open_action_counts,
                attachment_counts=attachment_counts,
            )
            for row in rows
        ],
    }


def report_table_payload(
    db: Session,
    user: Any,
    *,
    project_code: Optional[str] = None,
    department_code: Optional[str] = None,
    discipline_code: Optional[str] = None,
    status: Optional[str] = None,
    status_code: Optional[str] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    date_start: Optional[str] = None,
    date_end: Optional[str] = None,
    search: Optional[str] = None,
    limit: int = 1000,
) -> dict[str, Any]:
    query = _with_list_relations(_scoped_query(db, user))
    query = _apply_filters(
        query,
        project_code=project_code,
        department_code=department_code,
        discipline_code=discipline_code,
        status=status or status_code,
        search=search,
        date_from=date_from or date_start,
        date_to=date_to or date_end,
    )
    now = datetime.utcnow()
    total = query.count()
    rows = (
        query.order_by(Correspondence.corr_date.desc(), Correspondence.id.desc())
        .limit(limit)
        .all()
    )
    row_ids = [int(row.id) for row in rows]
    action_counts, open_action_counts, attachment_counts = _counts_for_rows(db, row_ids)
    data = [
        _serialize_correspondence_report_row(
            row,
            now=now,
            action_counts=action_counts,
            open_action_counts=open_action_counts,
            attachment_counts=attachment_counts,
        )
        for row in rows
    ]
    return {
        "ok": True,
        "total": total,
        "count": len(data),
        "summary": {
            "total": total,
            "returned": len(data),
            "open": sum(1 for row in rows if _is_open_correspondence(row)),
            "overdue": sum(1 for row in rows if _is_open_correspondence(row) and row.due_date and row.due_date < now),
            "inbound": sum(1 for row in rows if _direction_code(row.direction) == "I"),
            "outbound": sum(1 for row in rows if _direction_code(row.direction) == "O"),
            "open_actions": sum(int(open_action_counts.get(int(row.id), 0)) for row in rows),
            "attachments": sum(int(attachment_counts.get(int(row.id), 0)) for row in rows),
        },
        "data": data,
    }


def _apply_filters(
    query,
    *,
    project_code: Optional[str] = None,
    issuing_code: Optional[str] = None,
    category_code: Optional[str] = None,
    department_code: Optional[str] = None,
    discipline_code: Optional[str] = None,
    tag_id: Optional[int] = None,
    doc_type: Optional[str] = None,
    direction: Optional[str] = None,
    status: Optional[str] = None,
    search: Optional[str] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
):
    if _norm_upper(project_code):
        query = query.filter(Correspondence.project_code == _norm_upper(project_code))
    if _norm_upper(issuing_code):
        query = query.filter(Correspondence.issuing_code == _norm_upper(issuing_code))
    if _norm_upper(category_code):
        query = query.filter(Correspondence.category_code == _norm_upper(category_code))
    if _norm_upper(department_code):
        query = query.filter(Correspondence.department_code == _norm_upper(department_code))
    if _norm_upper(discipline_code):
        query = query.filter(Correspondence.discipline_code == _norm_upper(discipline_code))
    if tag_id is not None and int(tag_id or 0) > 0:
        query = query.join(
            CorrespondenceTagAssignment,
            CorrespondenceTagAssignment.correspondence_id == Correspondence.id,
        ).filter(CorrespondenceTagAssignment.tag_id == int(tag_id))
    if _norm(doc_type):
        query = query.filter(Correspondence.doc_type.ilike(_norm(doc_type)))
    if _norm(direction):
        query = query.filter(Correspondence.direction.ilike(_norm(direction)))
    if _norm(status):
        query = query.filter(Correspondence.status.ilike(_norm(status)))
    if _norm(search):
        pattern = f"%{_norm(search)}%"
        query = query.filter(
            or_(
                Correspondence.reference_no.ilike(pattern),
                Correspondence.subject.ilike(pattern),
                Correspondence.sender.ilike(pattern),
                Correspondence.recipient.ilike(pattern),
                Correspondence.cc_recipients.ilike(pattern),
                Correspondence.notes.ilike(pattern),
            )
        )

    from_dt = _parse_filter_date(date_from, "date_from")
    to_dt = _parse_filter_date(date_to, "date_to")
    if from_dt and to_dt and from_dt > to_dt:
        raise HTTPException(status_code=400, detail="`date_from` must be earlier than or equal to `date_to`.")
    if from_dt:
        query = query.filter(Correspondence.corr_date >= from_dt)
    if to_dt:
        query = query.filter(Correspondence.corr_date < (to_dt + timedelta(days=1)))
    return query
