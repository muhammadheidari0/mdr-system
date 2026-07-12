from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from fastapi import HTTPException
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, aliased, selectinload

from app.api.dependencies import apply_scope_query_filters
from app.db.models import (
    ArchiveFile,
    DocumentRevision,
    LocalSyncManifest,
    MdrDocument,
)
from app.services.openproject_status import (
    ENTITY_ARCHIVE_FILE,
    default_openproject_sync_status,
    get_openproject_status_map,
    is_openproject_integration_enabled,
)
from app.services.site_cache import (
    build_archive_relative_path,
    normalize_site_code,
    site_manifest_policy_scope,
)


@dataclass(frozen=True)
class ArchiveListParams:
    skip: int = 0
    limit: int = 50
    search: str | None = None
    project_code: str | None = None
    discipline_code: str | None = None
    status: str | None = None
    file_presence: str | None = None
    date_from: str | None = None
    date_to: str | None = None
    site_code: str | None = None


def archive_list_payload(db: Session, user: Any, params: ArchiveListParams) -> dict[str, Any]:
    skip = max(0, int(params.skip or 0))
    limit = max(1, min(int(params.limit or 50), 500))
    normalized_presence = str(params.file_presence or "").strip().lower() or "all"
    if normalized_presence not in {"all", "with_file", "mdr_only"}:
        raise HTTPException(status_code=400, detail="Invalid `file_presence` value.")

    from_dt = _parse_filter_date(params.date_from, "date_from")
    to_dt = _parse_filter_date(params.date_to, "date_to")
    if from_dt and to_dt and from_dt > to_dt:
        raise HTTPException(status_code=400, detail="`date_from` must be earlier than or equal to `date_to`.")

    clean_project = str(params.project_code or "").strip()
    clean_discipline = str(params.discipline_code or "").strip()
    clean_status = str(params.status or "").strip()

    file_query = _archive_file_query(
        db,
        user,
        search=params.search,
        project_code=clean_project,
        discipline_code=clean_discipline,
        status=clean_status,
        from_dt=from_dt,
        to_dt=to_dt,
    )
    mdr_query, mdr_sort_expr = _mdr_only_query(
        db,
        user,
        search=params.search,
        project_code=clean_project,
        discipline_code=clean_discipline,
        status=clean_status,
        from_dt=from_dt,
        to_dt=to_dt,
    )

    file_total = file_query.order_by(None).count() if normalized_presence != "mdr_only" else 0
    mdr_total = mdr_query.order_by(None).count() if normalized_presence != "with_file" else 0
    total = file_total + mdr_total
    summary = {
        "total_documents": total,
        "with_file": file_total,
        "mdr_only": mdr_total,
    }

    window_limit = skip + limit if normalized_presence == "all" else limit
    file_offset = 0 if normalized_presence == "all" else skip
    mdr_offset = 0 if normalized_presence == "all" else skip

    file_rows = []
    if normalized_presence != "mdr_only" and window_limit > 0:
        file_rows = (
            file_query.options(*_archive_file_list_options())
            .order_by(ArchiveFile.uploaded_at.desc(), ArchiveFile.id.desc())
            .offset(file_offset)
            .limit(window_limit)
            .all()
        )

    mdr_rows = []
    if normalized_presence != "with_file" and window_limit > 0:
        mdr_rows = (
            mdr_query.options(*_mdr_document_list_options())
            .order_by(mdr_sort_expr.desc(), MdrDocument.id.desc())
            .offset(mdr_offset)
            .limit(window_limit)
            .all()
        )

    page_file_ids = [int(row.id or 0) for row in file_rows if int(row.id or 0) > 0]
    status_map, fallback_status = _archive_openproject_status_map(db, page_file_ids)
    site_scope = _site_scope(params.site_code)
    pinned_ids = _pinned_archive_file_ids(db, page_file_ids, site_scope)

    rows: list[dict[str, Any]] = []
    if normalized_presence != "mdr_only":
        rows.extend(
            _serialize_archive_list_file_row(
                row,
                status_map=status_map,
                fallback_status=fallback_status,
                pinned_ids=pinned_ids,
                site_scope=site_scope,
            )
            for row in file_rows
        )
    if normalized_presence != "with_file":
        rows.extend(_serialize_archive_list_mdr_only_row(row) for row in mdr_rows)

    if normalized_presence == "all":
        rows.sort(key=lambda row: (str(row.get("_sort_at") or ""), int(row.get("document_id") or 0)), reverse=True)
        rows = rows[skip : skip + limit]

    for row in rows:
        row.pop("_sort_at", None)

    return {"ok": True, "total": total, "summary": summary, "data": rows}


def _parse_filter_date(value: str | None, field_name: str) -> datetime | None:
    raw = str(value or "").strip()
    if not raw:
        return None
    try:
        return datetime.strptime(raw, "%Y-%m-%d")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"Invalid `{field_name}` format (YYYY-MM-DD expected).") from exc


def _archive_file_query(
    db: Session,
    user: Any,
    *,
    search: str | None,
    project_code: str,
    discipline_code: str,
    status: str,
    from_dt: datetime | None,
    to_dt: datetime | None,
):
    query = (
        db.query(ArchiveFile)
        .join(DocumentRevision)
        .join(MdrDocument)
        .filter(ArchiveFile.deleted_at.is_(None), MdrDocument.deleted_at.is_(None))
        .filter(or_(ArchiveFile.is_primary.is_(True), ArchiveFile.is_primary.is_(None)))
        .filter(
            or_(
                ArchiveFile.file_kind.is_(None),
                ArchiveFile.file_kind != "native",
                ArchiveFile.is_primary.is_(True),
            )
        )
    )
    query = apply_scope_query_filters(
        query,
        db,
        user,
        project_column=MdrDocument.project_code,
        discipline_column=MdrDocument.discipline_code,
    )
    if search:
        search_term = f"%{str(search).strip()}%"
        query = query.filter(
            or_(
                ArchiveFile.original_name.ilike(search_term),
                MdrDocument.doc_number.ilike(search_term),
                DocumentRevision.status.ilike(search_term),
                DocumentRevision.revision.ilike(search_term),
                MdrDocument.doc_title_e.ilike(search_term),
                MdrDocument.doc_title_p.ilike(search_term),
                MdrDocument.subject.ilike(search_term),
            )
        )
    if project_code:
        query = query.filter(MdrDocument.project_code == project_code)
    if discipline_code:
        query = query.filter(MdrDocument.discipline_code == discipline_code)
    if status:
        query = query.filter(ArchiveFile.status.ilike(status))
    if from_dt:
        query = query.filter(ArchiveFile.uploaded_at >= from_dt)
    if to_dt:
        query = query.filter(ArchiveFile.uploaded_at < (to_dt + timedelta(days=1)))
    return query


def _mdr_only_query(
    db: Session,
    user: Any,
    *,
    search: str | None,
    project_code: str,
    discipline_code: str,
    status: str,
    from_dt: datetime | None,
    to_dt: datetime | None,
):
    latest_revision = aliased(DocumentRevision)
    latest_revision_id = (
        select(DocumentRevision.id)
        .where(DocumentRevision.document_id == MdrDocument.id)
        .order_by(DocumentRevision.created_at.desc(), DocumentRevision.id.desc())
        .limit(1)
        .correlate(MdrDocument)
        .scalar_subquery()
    )
    live_file_exists = (
        select(ArchiveFile.id)
        .join(DocumentRevision, ArchiveFile.revision_id == DocumentRevision.id)
        .where(
            DocumentRevision.document_id == MdrDocument.id,
            ArchiveFile.deleted_at.is_(None),
        )
        .limit(1)
        .correlate(MdrDocument)
        .exists()
    )
    sort_expr = func.coalesce(latest_revision.created_at, MdrDocument.created_at)
    query = (
        db.query(MdrDocument)
        .outerjoin(latest_revision, latest_revision.id == latest_revision_id)
        .filter(MdrDocument.deleted_at.is_(None))
        .filter(~live_file_exists)
    )
    query = apply_scope_query_filters(
        query,
        db,
        user,
        project_column=MdrDocument.project_code,
        discipline_column=MdrDocument.discipline_code,
    )
    if project_code:
        query = query.filter(MdrDocument.project_code == project_code)
    if discipline_code:
        query = query.filter(MdrDocument.discipline_code == discipline_code)
    if search:
        search_term = f"%{str(search).strip()}%"
        query = query.filter(
            or_(
                MdrDocument.doc_number.ilike(search_term),
                MdrDocument.doc_title_e.ilike(search_term),
                MdrDocument.doc_title_p.ilike(search_term),
                MdrDocument.subject.ilike(search_term),
                latest_revision.status.ilike(search_term),
                latest_revision.revision.ilike(search_term),
            )
        )
    if status:
        query = query.filter(latest_revision.status.ilike(status))
    if from_dt:
        query = query.filter(sort_expr >= from_dt)
    if to_dt:
        query = query.filter(sort_expr < (to_dt + timedelta(days=1)))
    return query, sort_expr


def _archive_file_list_options():
    return (
        selectinload(ArchiveFile.document_revision).selectinload(DocumentRevision.archive_files),
        selectinload(ArchiveFile.document_revision)
        .selectinload(DocumentRevision.document)
        .selectinload(MdrDocument.project),
        selectinload(ArchiveFile.document_revision)
        .selectinload(DocumentRevision.document)
        .selectinload(MdrDocument.discipline),
        selectinload(ArchiveFile.document_revision)
        .selectinload(DocumentRevision.document)
        .selectinload(MdrDocument.package),
        selectinload(ArchiveFile.document_revision)
        .selectinload(DocumentRevision.document)
        .selectinload(MdrDocument.preparer_organization),
    )


def _mdr_document_list_options():
    return (
        selectinload(MdrDocument.project),
        selectinload(MdrDocument.discipline),
        selectinload(MdrDocument.package),
        selectinload(MdrDocument.preparer_organization),
        selectinload(MdrDocument.revisions).selectinload(DocumentRevision.archive_files),
    )


def _archive_openproject_status_map(db: Session, file_ids: list[int]) -> tuple[dict[tuple[str, int], dict], str]:
    clean_ids = [int(file_id) for file_id in file_ids if int(file_id or 0) > 0]
    if not clean_ids:
        return {}, default_openproject_sync_status(integration_enabled=is_openproject_integration_enabled(db))
    integration_enabled = is_openproject_integration_enabled(db)
    fallback_status = default_openproject_sync_status(integration_enabled=integration_enabled)
    status_map = get_openproject_status_map(
        db,
        [(ENTITY_ARCHIVE_FILE, file_id) for file_id in clean_ids],
        integration_enabled=integration_enabled,
    )
    return status_map, fallback_status


def _archive_openproject_payload(status_map: dict[tuple[str, int], dict], fallback_status: str, file_id: int) -> dict:
    row = status_map.get((ENTITY_ARCHIVE_FILE, int(file_id or 0)), {})
    return {
        "openproject_sync_status": str(row.get("sync_status") or fallback_status),
        "openproject_work_package_id": row.get("work_package_id"),
        "openproject_attachment_id": row.get("openproject_attachment_id"),
        "openproject_last_synced_at": row.get("last_synced_at"),
    }


def _site_scope(site_code: str | None) -> str:
    normalized_site_code = normalize_site_code(site_code)
    return site_manifest_policy_scope(normalized_site_code) if normalized_site_code else ""


def _pinned_archive_file_ids(db: Session, file_ids: list[int], site_scope: str) -> set[int]:
    clean_ids = [int(file_id) for file_id in file_ids if int(file_id or 0) > 0]
    if not site_scope or not clean_ids:
        return set()
    rows = (
        db.query(LocalSyncManifest.file_id)
        .filter(
            LocalSyncManifest.file_id.in_(clean_ids),
            LocalSyncManifest.policy_scope == site_scope,
            LocalSyncManifest.is_pinned.is_(True),
        )
        .all()
    )
    return {int(row.file_id) for row in rows}


def _file_kind(value: str | None) -> str:
    kind = str(value or "").strip().lower()
    return kind if kind in {"pdf", "native"} else "pdf"


def _latest_revision_for_document(document: MdrDocument | None) -> DocumentRevision | None:
    if not document:
        return None
    revisions = list(document.revisions or [])
    if not revisions:
        return None
    revisions.sort(
        key=lambda row: (
            row.created_at.isoformat() if row.created_at else "",
            int(row.id or 0),
        ),
        reverse=True,
    )
    return revisions[0]


def _revision_file_meta(
    revision: DocumentRevision | None,
) -> tuple[int | None, str | None, int | None, str | None]:
    if not revision:
        return None, None, None, None
    pdf_id: int | None = None
    pdf_name: str | None = None
    native_id: int | None = None
    native_name: str | None = None
    for item in sorted(revision.archive_files or [], key=lambda candidate: int(candidate.id or 0)):
        if item.deleted_at is not None:
            continue
        kind = _file_kind(item.file_kind)
        if kind == "native":
            if native_id is None:
                native_id = item.id
                native_name = item.original_name
        elif pdf_id is None:
            pdf_id = item.id
            pdf_name = item.original_name
    return pdf_id, pdf_name, native_id, native_name


def _revision_file_collections(revision: DocumentRevision | None) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    if not revision:
        return [], []
    pdf_files: list[dict[str, Any]] = []
    native_files: list[dict[str, Any]] = []
    for item in sorted(revision.archive_files or [], key=lambda candidate: int(candidate.id or 0)):
        if item.deleted_at is not None:
            continue
        kind = _file_kind(item.file_kind)
        payload = {
            "id": int(item.id or 0),
            "name": item.original_name,
            "relative_path": build_archive_relative_path(item),
            "size": item.size_bytes,
            "file_kind": kind,
            "is_primary": True if item.is_primary is None else bool(item.is_primary),
        }
        if kind == "native":
            native_files.append(payload)
        else:
            pdf_files.append(payload)
    return pdf_files, native_files


def _archive_document_names(document: MdrDocument | None) -> tuple[str | None, str | None, str | None]:
    if not document:
        return None, None, None
    project_name = document.project.name_p or document.project.name_e if document.project else None
    discipline_name = document.discipline.name_p or document.discipline.name_e if document.discipline else None
    package_name = document.package.name_p or document.package.name_e if document.package else None
    return project_name, discipline_name, package_name


def _serialize_archive_list_file_row(
    row: ArchiveFile,
    *,
    status_map: dict[tuple[str, int], dict],
    fallback_status: str,
    pinned_ids: set[int],
    site_scope: str,
) -> dict[str, Any]:
    revision_row = row.document_revision
    document_row = revision_row.document if revision_row else None
    doc_num = document_row.doc_number if document_row else "Unknown"
    pdf_file_id, pdf_file_name, native_file_id, native_file_name = _revision_file_meta(revision_row)
    pdf_files, native_files = _revision_file_collections(revision_row)
    pdf_relative_path = pdf_files[0].get("relative_path") if pdf_files else None
    native_relative_path = native_files[0].get("relative_path") if native_files else None
    op_payload = _archive_openproject_payload(status_map, fallback_status, int(row.id or 0))
    project_name, discipline_name, package_name = _archive_document_names(document_row)
    return {
        "id": row.id,
        "name": row.original_name,
        "doc_number": doc_num,
        "document_id": document_row.id if document_row else None,
        "doc_title_e": document_row.doc_title_e if document_row else None,
        "doc_title_p": document_row.doc_title_p if document_row else None,
        "preparer_org_id": int(document_row.preparer_org_id or 0) if document_row else None,
        "preparer_org_code": document_row.preparer_org_code if document_row else None,
        "preparer_org_name": getattr(getattr(document_row, "preparer_organization", None), "name", None)
        if document_row
        else None,
        "project_code": document_row.project_code if document_row else None,
        "project_name": project_name,
        "discipline_code": document_row.discipline_code if document_row else None,
        "discipline_name": discipline_name,
        "package_code": document_row.package_code if document_row else None,
        "package_name": package_name,
        "revision_id": revision_row.id if revision_row else None,
        "revision": row.revision,
        "size": row.size_bytes,
        "status": row.status,
        "uploaded_at": row.uploaded_at.isoformat() if row.uploaded_at else None,
        "type": row.mime_type,
        "detected_mime": row.detected_mime,
        "validation_status": row.validation_status,
        "sha256": row.sha256,
        "storage_backend": row.storage_backend,
        "gdrive_file_id": row.gdrive_file_id,
        "mirror_provider": getattr(row, "mirror_provider", None),
        "mirror_remote_id": getattr(row, "mirror_remote_id", None),
        "mirror_remote_url": getattr(row, "mirror_remote_url", None),
        "mirror_status": row.mirror_status,
        "mirror_updated_at": row.mirror_updated_at.isoformat() if row.mirror_updated_at else None,
        "file_kind": row.file_kind or "pdf",
        "is_primary": True if row.is_primary is None else bool(row.is_primary),
        "companion_file_id": row.companion_file_id,
        "pdf_file_id": pdf_file_id,
        "pdf_file_name": pdf_file_name,
        "pdf_relative_path": pdf_relative_path,
        "pdf_files": pdf_files,
        "native_file_id": native_file_id,
        "native_file_name": native_file_name,
        "native_relative_path": native_relative_path,
        "native_files": native_files,
        "site_relative_path": build_archive_relative_path(row),
        "site_pinned": bool(int(row.id or 0) in pinned_ids) if site_scope else None,
        "site_scope": site_scope or None,
        "is_mdr_only": False,
        "has_uploaded_file": True,
        "row_kind": "archive_file",
        "row_message": None,
        "_sort_at": row.uploaded_at.isoformat() if row.uploaded_at else "",
        **op_payload,
    }


def _serialize_archive_list_mdr_only_row(document: MdrDocument) -> dict[str, Any]:
    latest_revision = _latest_revision_for_document(document)
    project_name, discipline_name, package_name = _archive_document_names(document)
    row_status = str(getattr(latest_revision, "status", "") or "").strip() or "MDR"
    row_revision = str(getattr(latest_revision, "revision", "") or "").strip() or "00"
    sort_at = (
        latest_revision.created_at.isoformat()
        if latest_revision and latest_revision.created_at
        else (document.created_at.isoformat() if document.created_at else "")
    )
    display_name = (
        str(document.doc_title_p or "").strip()
        or str(document.doc_title_e or "").strip()
        or str(document.doc_number or "").strip()
    )
    return {
        "id": 0,
        "name": display_name,
        "doc_number": document.doc_number,
        "document_id": int(document.id or 0),
        "doc_title_e": document.doc_title_e,
        "doc_title_p": document.doc_title_p,
        "preparer_org_id": int(document.preparer_org_id or 0) or None,
        "preparer_org_code": document.preparer_org_code,
        "preparer_org_name": getattr(getattr(document, "preparer_organization", None), "name", None),
        "project_code": document.project_code,
        "project_name": project_name,
        "discipline_code": document.discipline_code,
        "discipline_name": discipline_name,
        "package_code": document.package_code,
        "package_name": package_name,
        "revision_id": int(latest_revision.id or 0) if latest_revision else None,
        "revision": row_revision,
        "size": None,
        "status": row_status,
        "uploaded_at": None,
        "type": None,
        "detected_mime": None,
        "validation_status": None,
        "sha256": None,
        "storage_backend": None,
        "gdrive_file_id": None,
        "mirror_provider": None,
        "mirror_remote_id": None,
        "mirror_remote_url": None,
        "mirror_status": None,
        "mirror_updated_at": None,
        "file_kind": "pdf",
        "is_primary": True,
        "companion_file_id": None,
        "pdf_file_id": None,
        "pdf_file_name": None,
        "pdf_relative_path": None,
        "pdf_files": [],
        "native_file_id": None,
        "native_file_name": None,
        "native_relative_path": None,
        "native_files": [],
        "site_relative_path": None,
        "site_pinned": None,
        "site_scope": None,
        "openproject_sync_status": "disabled",
        "openproject_work_package_id": None,
        "openproject_attachment_id": None,
        "openproject_last_synced_at": None,
        "is_mdr_only": True,
        "has_uploaded_file": False,
        "row_kind": "mdr_only",
        "row_message": "\u0627\u06cc\u0646 \u0645\u062f\u0631\u06a9 \u062f\u0631 MDR \u062b\u0628\u062a \u0634\u062f\u0647 \u0648 \u0647\u0646\u0648\u0632 \u0641\u0627\u06cc\u0644 \u0622\u067e\u0644\u0648\u062f \u0646\u0634\u062f\u0647 \u0627\u0633\u062a.",
        "_sort_at": sort_at,
    }
