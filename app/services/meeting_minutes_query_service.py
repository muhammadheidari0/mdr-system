from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Optional

from fastapi import HTTPException
from sqlalchemy import String, cast, func, or_
from sqlalchemy.orm import Session, selectinload

from app.api.dependencies import apply_scope_query_filters
from app.db.models import (
    Correspondence,
    CorrespondenceExternalRelation,
    DocumentExternalRelation,
    MdrDocument,
    MeetingMinute,
    MeetingMinuteAttachment,
    MeetingMinuteExternalRelation,
    MeetingResolution,
)

RESOLUTION_TERMINAL_STATUSES = {"done", "cancelled"}


def _norm(value: Any) -> str:
    return str(value or "").strip()


def _upper(value: Any) -> str:
    return _norm(value).upper()


def _lower(value: Any) -> str:
    return _norm(value).lower()


def _to_iso(value: Any) -> str | None:
    if value is None:
        return None
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value)


def _parse_filter_date(value: Optional[str], field_name: str) -> Optional[datetime]:
    raw = _norm(value)
    if not raw:
        return None
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00")).replace(tzinfo=None)
    except ValueError:
        try:
            return datetime.strptime(raw, "%Y-%m-%d")
        except ValueError as exc:
            raise HTTPException(
                status_code=400,
                detail=f"Invalid `{field_name}` format (YYYY-MM-DD expected).",
            ) from exc


def _today_start() -> datetime:
    now = datetime.utcnow()
    return datetime(year=now.year, month=now.month, day=now.day)


def _attachment_kind(value: Any) -> str:
    raw = _lower(value)
    if raw in {"main", "attachment", "minutes", "support"}:
        return raw
    return "attachment"


def _active_resolutions(row: MeetingMinute) -> list[MeetingResolution]:
    return [item for item in list(row.resolutions or []) if item.deleted_at is None]


def _active_attachments(row: MeetingMinute) -> list[MeetingMinuteAttachment]:
    return [item for item in list(row.attachments or []) if item.deleted_at is None]


def _base_minute_query(db: Session):
    return db.query(MeetingMinute).filter(MeetingMinute.deleted_at.is_(None))


def _counts_for_minutes(db: Session, minute_ids: list[int]) -> tuple[dict[int, int], dict[int, int], dict[int, int], dict[int, int]]:
    if not minute_ids:
        return {}, {}, {}, {}
    today = _today_start()
    res_counts = {
        int(row.meeting_minute_id): int(row.count)
        for row in (
            db.query(
                MeetingResolution.meeting_minute_id.label("meeting_minute_id"),
                func.count(MeetingResolution.id).label("count"),
            )
            .filter(
                MeetingResolution.meeting_minute_id.in_(minute_ids),
                MeetingResolution.deleted_at.is_(None),
            )
            .group_by(MeetingResolution.meeting_minute_id)
            .all()
        )
    }
    open_counts = {
        int(row.meeting_minute_id): int(row.count)
        for row in (
            db.query(
                MeetingResolution.meeting_minute_id.label("meeting_minute_id"),
                func.count(MeetingResolution.id).label("count"),
            )
            .filter(
                MeetingResolution.meeting_minute_id.in_(minute_ids),
                MeetingResolution.deleted_at.is_(None),
                ~func.lower(MeetingResolution.status).in_(RESOLUTION_TERMINAL_STATUSES),
            )
            .group_by(MeetingResolution.meeting_minute_id)
            .all()
        )
    }
    overdue_counts = {
        int(row.meeting_minute_id): int(row.count)
        for row in (
            db.query(
                MeetingResolution.meeting_minute_id.label("meeting_minute_id"),
                func.count(MeetingResolution.id).label("count"),
            )
            .filter(
                MeetingResolution.meeting_minute_id.in_(minute_ids),
                MeetingResolution.deleted_at.is_(None),
                MeetingResolution.due_date.is_not(None),
                MeetingResolution.due_date < today,
                ~func.lower(MeetingResolution.status).in_(RESOLUTION_TERMINAL_STATUSES),
            )
            .group_by(MeetingResolution.meeting_minute_id)
            .all()
        )
    }
    attachment_counts = {
        int(row.meeting_minute_id): int(row.count)
        for row in (
            db.query(
                MeetingMinuteAttachment.meeting_minute_id.label("meeting_minute_id"),
                func.count(MeetingMinuteAttachment.id).label("count"),
            )
            .filter(
                MeetingMinuteAttachment.meeting_minute_id.in_(minute_ids),
                MeetingMinuteAttachment.deleted_at.is_(None),
            )
            .group_by(MeetingMinuteAttachment.meeting_minute_id)
            .all()
        )
    }
    return res_counts, open_counts, overdue_counts, attachment_counts


def _serialize_minute(
    row: MeetingMinute,
    *,
    resolution_counts: dict[int, int] | None = None,
    open_resolution_counts: dict[int, int] | None = None,
    overdue_resolution_counts: dict[int, int] | None = None,
    attachment_counts: dict[int, int] | None = None,
) -> dict[str, Any]:
    resolution_counts = resolution_counts or {}
    open_resolution_counts = open_resolution_counts or {}
    overdue_resolution_counts = overdue_resolution_counts or {}
    attachment_counts = attachment_counts or {}
    minute_id = int(row.id or 0)
    active_attachments = _active_attachments(row)
    main_file = next(
        (item for item in active_attachments if _attachment_kind(item.file_kind) == "main"),
        None,
    )
    return {
        "id": row.id,
        "meeting_no": row.meeting_no,
        "title": row.title,
        "project_code": row.project_code,
        "project_name": getattr(getattr(row, "project", None), "name_e", None)
        or getattr(getattr(row, "project", None), "name_p", None),
        "meeting_type": row.meeting_type,
        "meeting_date": _to_iso(row.meeting_date),
        "location": row.location,
        "chairperson": row.chairperson,
        "secretary": row.secretary,
        "participants": row.participants,
        "status": row.status,
        "summary": row.summary,
        "notes": row.notes,
        "resolution_count": int(resolution_counts.get(minute_id, len(_active_resolutions(row))) or 0),
        "open_resolution_count": int(open_resolution_counts.get(minute_id, 0) or 0),
        "overdue_resolution_count": int(overdue_resolution_counts.get(minute_id, 0) or 0),
        "attachment_count": int(attachment_counts.get(minute_id, len(active_attachments)) or 0),
        "has_main_file": main_file is not None,
        "main_attachment_id": getattr(main_file, "id", None),
        "created_by_id": row.created_by_id,
        "created_by_name": getattr(getattr(row, "created_by", None), "full_name", None),
        "created_at": _to_iso(row.created_at),
        "updated_at": _to_iso(row.updated_at),
    }


def _apply_minute_filters(
    query,
    db: Session,
    *,
    search: Optional[str],
    project_code: Optional[str],
    meeting_type: Optional[str],
    status: Optional[str],
    responsible_user_id: Optional[int],
    responsible: Optional[str],
    open_resolutions_only: bool,
    overdue_only: bool,
    has_attachments: Optional[bool],
    relation_search: Optional[str],
    date_from: Optional[str],
    date_to: Optional[str],
):
    pcode = _upper(project_code)
    if pcode:
        query = query.filter(MeetingMinute.project_code == pcode)
    if _norm(meeting_type):
        query = query.filter(MeetingMinute.meeting_type.ilike(_norm(meeting_type)))
    if _norm(status):
        query = query.filter(MeetingMinute.status.ilike(_norm(status)))

    from_dt = _parse_filter_date(date_from, "date_from")
    to_dt = _parse_filter_date(date_to, "date_to")
    if from_dt and to_dt and from_dt > to_dt:
        raise HTTPException(status_code=400, detail="`date_from` must be earlier than or equal to `date_to`.")
    if from_dt:
        query = query.filter(MeetingMinute.meeting_date >= from_dt)
    if to_dt:
        query = query.filter(MeetingMinute.meeting_date < (to_dt + timedelta(days=1)))

    search_value = _norm(search)
    if search_value:
        pattern = f"%{search_value}%"
        matching_resolutions = (
            db.query(MeetingResolution.meeting_minute_id)
            .filter(
                MeetingResolution.deleted_at.is_(None),
                or_(
                    MeetingResolution.resolution_no.ilike(pattern),
                    MeetingResolution.description.ilike(pattern),
                    MeetingResolution.responsible_name.ilike(pattern),
                ),
            )
            .subquery()
        )
        query = query.filter(
            or_(
                MeetingMinute.meeting_no.ilike(pattern),
                MeetingMinute.title.ilike(pattern),
                MeetingMinute.meeting_type.ilike(pattern),
                MeetingMinute.location.ilike(pattern),
                MeetingMinute.participants.ilike(pattern),
                MeetingMinute.id.in_(db.query(matching_resolutions.c.meeting_minute_id)),
            )
        )

    if has_attachments is not None:
        attachment_ids = (
            db.query(MeetingMinuteAttachment.meeting_minute_id)
            .filter(MeetingMinuteAttachment.deleted_at.is_(None))
            .distinct()
            .subquery()
        )
        if has_attachments:
            query = query.filter(MeetingMinute.id.in_(db.query(attachment_ids.c.meeting_minute_id)))
        else:
            query = query.filter(~MeetingMinute.id.in_(db.query(attachment_ids.c.meeting_minute_id)))

    relation_value = _norm(relation_search)
    if relation_value:
        pattern = f"%{relation_value}%"
        outgoing_ids = (
            db.query(MeetingMinuteExternalRelation.meeting_minute_id)
            .filter(
                or_(
                    MeetingMinuteExternalRelation.target_code.ilike(pattern),
                    MeetingMinuteExternalRelation.target_title.ilike(pattern),
                    MeetingMinuteExternalRelation.notes.ilike(pattern),
                )
            )
            .distinct()
            .subquery()
        )
        incoming_document_ids = (
            db.query(DocumentExternalRelation.target_entity_id.label("meeting_id"))
            .join(MdrDocument, MdrDocument.id == DocumentExternalRelation.source_document_id)
            .filter(
                DocumentExternalRelation.target_entity_type == "meeting_minute",
                or_(
                    DocumentExternalRelation.target_code.ilike(pattern),
                    DocumentExternalRelation.target_title.ilike(pattern),
                    DocumentExternalRelation.notes.ilike(pattern),
                    MdrDocument.doc_number.ilike(pattern),
                    MdrDocument.doc_title_e.ilike(pattern),
                    MdrDocument.doc_title_p.ilike(pattern),
                    MdrDocument.subject.ilike(pattern),
                ),
            )
            .distinct()
            .subquery()
        )
        incoming_corr_ids = (
            db.query(CorrespondenceExternalRelation.target_entity_id.label("meeting_id"))
            .join(Correspondence, Correspondence.id == CorrespondenceExternalRelation.correspondence_id)
            .filter(
                CorrespondenceExternalRelation.target_entity_type == "meeting_minute",
                or_(
                    CorrespondenceExternalRelation.target_code.ilike(pattern),
                    CorrespondenceExternalRelation.target_title.ilike(pattern),
                    CorrespondenceExternalRelation.notes.ilike(pattern),
                    Correspondence.reference_no.ilike(pattern),
                    Correspondence.subject.ilike(pattern),
                    Correspondence.sender.ilike(pattern),
                    Correspondence.recipient.ilike(pattern),
                ),
            )
            .distinct()
            .subquery()
        )
        query = query.filter(
            or_(
                MeetingMinute.id.in_(db.query(outgoing_ids.c.meeting_minute_id)),
                MeetingMinute.id.in_(db.query(incoming_document_ids.c.meeting_id)),
                cast(MeetingMinute.id, String).in_(db.query(incoming_corr_ids.c.meeting_id)),
            )
        )

    needs_resolution_join = any(
        [
            responsible_user_id is not None,
            bool(_norm(responsible)),
            bool(open_resolutions_only),
            bool(overdue_only),
        ]
    )
    if needs_resolution_join:
        query = query.join(
            MeetingResolution,
            MeetingResolution.meeting_minute_id == MeetingMinute.id,
        ).filter(MeetingResolution.deleted_at.is_(None))
    if responsible_user_id is not None:
        query = query.filter(MeetingResolution.responsible_user_id == int(responsible_user_id))
    if _norm(responsible):
        query = query.filter(MeetingResolution.responsible_name.ilike(f"%{_norm(responsible)}%"))
    if open_resolutions_only:
        query = query.filter(~func.lower(MeetingResolution.status).in_(RESOLUTION_TERMINAL_STATUSES))
    if overdue_only:
        query = query.filter(
            MeetingResolution.due_date.is_not(None),
            MeetingResolution.due_date < _today_start(),
            ~func.lower(MeetingResolution.status).in_(RESOLUTION_TERMINAL_STATUSES),
        )
    return query.distinct()


def _summary_for_query(db: Session, query) -> dict[str, int]:
    ids_subq = query.with_entities(MeetingMinute.id.label("id")).distinct().subquery()
    total = db.query(func.count(ids_subq.c.id)).scalar() or 0
    open_minutes = (
        db.query(func.count(MeetingMinute.id))
        .join(ids_subq, ids_subq.c.id == MeetingMinute.id)
        .filter(func.lower(MeetingMinute.status) == "open")
        .scalar()
        or 0
    )
    closed_minutes = (
        db.query(func.count(MeetingMinute.id))
        .join(ids_subq, ids_subq.c.id == MeetingMinute.id)
        .filter(func.lower(MeetingMinute.status) == "closed")
        .scalar()
        or 0
    )
    open_resolution_minutes = (
        db.query(func.count(func.distinct(MeetingResolution.meeting_minute_id)))
        .join(ids_subq, ids_subq.c.id == MeetingResolution.meeting_minute_id)
        .filter(
            MeetingResolution.deleted_at.is_(None),
            ~func.lower(MeetingResolution.status).in_(RESOLUTION_TERMINAL_STATUSES),
        )
        .scalar()
        or 0
    )
    overdue_resolutions = (
        db.query(func.count(MeetingResolution.id))
        .join(ids_subq, ids_subq.c.id == MeetingResolution.meeting_minute_id)
        .filter(
            MeetingResolution.deleted_at.is_(None),
            MeetingResolution.due_date.is_not(None),
            MeetingResolution.due_date < _today_start(),
            ~func.lower(MeetingResolution.status).in_(RESOLUTION_TERMINAL_STATUSES),
        )
        .scalar()
        or 0
    )
    return {
        "total": int(total),
        "open": int(open_minutes),
        "closed": int(closed_minutes),
        "open_resolution_minutes": int(open_resolution_minutes),
        "overdue_resolutions": int(overdue_resolutions),
    }


def dashboard_payload(db: Session, user: Any) -> dict[str, Any]:
    query = _base_minute_query(db)
    query = apply_scope_query_filters(query, db, user, project_column=MeetingMinute.project_code)
    return {"ok": True, "stats": _summary_for_query(db, query)}


def list_payload(
    db: Session,
    user: Any,
    *,
    skip: int,
    limit: int,
    search: Optional[str],
    project_code: Optional[str],
    meeting_type: Optional[str],
    status: Optional[str],
    responsible_user_id: Optional[int],
    responsible: Optional[str],
    open_resolutions_only: bool,
    overdue_only: bool,
    has_attachments: Optional[bool],
    relation_search: Optional[str],
    date_from: Optional[str],
    date_to: Optional[str],
    sort_by: Optional[str],
    sort_dir: Optional[str],
) -> dict[str, Any]:
    query = _base_minute_query(db)
    query = apply_scope_query_filters(query, db, user, project_column=MeetingMinute.project_code)
    query = _apply_minute_filters(
        query,
        db,
        search=search,
        project_code=project_code,
        meeting_type=meeting_type,
        status=status,
        responsible_user_id=responsible_user_id,
        responsible=responsible,
        open_resolutions_only=open_resolutions_only,
        overdue_only=overdue_only,
        has_attachments=has_attachments,
        relation_search=relation_search,
        date_from=date_from,
        date_to=date_to,
    )
    summary = _summary_for_query(db, query)
    sort_map = {
        "meeting_no": MeetingMinute.meeting_no,
        "title": MeetingMinute.title,
        "project_code": MeetingMinute.project_code,
        "meeting_type": MeetingMinute.meeting_type,
        "meeting_date": MeetingMinute.meeting_date,
        "status": MeetingMinute.status,
        "created_at": MeetingMinute.created_at,
        "updated_at": MeetingMinute.updated_at,
    }
    sort_column = sort_map.get(_lower(sort_by), MeetingMinute.meeting_date)
    order_expr = sort_column.asc() if _lower(sort_dir) == "asc" else sort_column.desc()
    rows = (
        query.options(
            selectinload(MeetingMinute.project),
            selectinload(MeetingMinute.created_by),
            selectinload(MeetingMinute.resolutions),
            selectinload(MeetingMinute.attachments),
        )
        .order_by(order_expr, MeetingMinute.id.desc())
        .offset(skip)
        .limit(limit)
        .all()
    )
    minute_ids = [int(row.id) for row in rows]
    res_counts, open_counts, overdue_counts, attachment_counts = _counts_for_minutes(db, minute_ids)
    return {
        "ok": True,
        "total": int(summary["total"]),
        "skip": skip,
        "limit": limit,
        "summary": summary,
        "data": [
            _serialize_minute(
                row,
                resolution_counts=res_counts,
                open_resolution_counts=open_counts,
                overdue_resolution_counts=overdue_counts,
                attachment_counts=attachment_counts,
            )
            for row in rows
        ],
    }
