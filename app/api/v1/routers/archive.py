from __future__ import annotations

from datetime import datetime, timedelta
import html
import json
import os
import re
from typing import Any, Optional
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict
from sqlalchemy import or_
from sqlalchemy.orm import Session, joinedload

from app.api.dependencies import (
    User,
    apply_scope_query_filters,
    enforce_scope_access,
    get_db,
    get_user_scope_filters,
    require_permission,
)
from app.db.models import (
    ArchiveFile,
    Block,
    Discipline,
    DocumentActivity,
    DocumentComment,
    DocumentExternalRelation,
    DocumentRelation,
    DocumentRevision,
    DocumentTag,
    DocumentTagAssignment,
    Level,
    LocalSyncManifest,
    MdrCategory,
    MdrDocument,
    Organization,
    Package,
    Phase,
    Project,
)
from app.services import archive_service, docnum_service, mdr_service, tag_service
from app.services.nextcloud_adapter import NextcloudAdapter
from app.services.storage_policy import get_storage_integrations
from app.services.storage_sync import resolve_nextcloud_runtime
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

router = APIRouter(prefix="/archive", tags=["Archive"])


def _content_disposition_header(disposition: str, filename: str | None) -> str:
    clean_disposition = "inline" if str(disposition or "").strip().lower() == "inline" else "attachment"
    clean_filename = str(filename or "file").strip() or "file"
    clean_filename = clean_filename.replace("/", "_").replace("\\", "_")
    clean_filename = re.sub(r'[\r\n"\\;]+', "_", clean_filename).strip(" ._") or "file"
    ascii_fallback = clean_filename.encode("ascii", "ignore").decode("ascii")
    ascii_fallback = re.sub(r'[\r\n"\\;]+', "_", ascii_fallback).strip(" ._")
    _, extension = os.path.splitext(clean_filename)
    ascii_extension = extension if extension and extension.isascii() else ""
    if not ascii_fallback or ascii_fallback.startswith(".") or ascii_fallback == ascii_extension.lstrip("."):
        ascii_fallback = f"file{ascii_extension}"
    encoded_filename = quote(clean_filename, safe="")
    if encoded_filename == ascii_fallback:
        return f'{clean_disposition}; filename="{ascii_fallback}"'
    return f'{clean_disposition}; filename="{ascii_fallback}"; filename*=UTF-8\'\'{encoded_filename}'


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


def _file_kind(value: str | None) -> str:
    kind = str(value or "").strip().lower()
    return kind if kind in {"pdf", "native"} else "pdf"


def _combined_upload_files(primary: UploadFile | None, extra: list[UploadFile] | None) -> list[UploadFile]:
    uploads: list[UploadFile] = []
    if primary is not None:
        uploads.append(primary)
    uploads.extend([item for item in (extra or []) if item is not None])
    return uploads


def _archive_upload_error_detail(exc: Exception, *, context: str) -> tuple[int, str]:
    raw = " ".join(str(exc or "").strip().split())
    lower = raw.lower()
    technical = raw or exc.__class__.__name__

    if "cannot relativize" in lower or "not under root" in lower or "outside of webdav root" in lower:
        return (
            400,
            (
                "Archive storage path is outside the configured Nextcloud WebDAV Root Path. "
                "Check Root Path and MDR storage path. "
                f"Context: {context}. Technical: {technical}"
            ),
        )
    if "nextcloud_base_url is empty" in lower or "nextcloud_username is empty" in lower or "nextcloud_app_password is empty" in lower:
        return (
            400,
            (
                "Nextcloud configuration is incomplete. Check Base URL, Username, and App Password. "
                f"Context: {context}. Technical: {technical}"
            ),
        )
    if "webdav storage not configured" in lower:
        return (
            400,
            (
                "Nextcloud WebDAV storage is not configured or not active. "
                f"Context: {context}. Technical: {technical}"
            ),
        )
    if "certificate" in lower or "ssl" in lower or "tls" in lower:
        return (
            502,
            (
                "Nextcloud SSL/TLS connection failed. Check certificate settings or Ignore SSL errors. "
                f"Context: {context}. Technical: {technical}"
            ),
        )
    if "failed to establish" in lower or "connection" in lower or "timeout" in lower or "name resolution" in lower:
        return (
            502,
            (
                "Nextcloud connection failed. Check Base URL, network access, and firewall. "
                f"Context: {context}. Technical: {technical}"
            ),
        )
    if "nextcloud path ensure failed" in lower:
        if "http 401" in lower or "http 403" in lower:
            hint = "Nextcloud cannot create the target folder. Check App Password and write permission on Root Path."
        elif "http 404" in lower:
            hint = "Nextcloud Root Path was not found. Check Root Path."
        elif "http 409" in lower:
            hint = "Nextcloud rejected folder creation because a parent path is missing or inaccessible."
        else:
            hint = "Nextcloud could not create the target folder."
        return 502, f"{hint} Context: {context}. Technical: {technical}"
    if "nextcloud upload failed" in lower:
        if "http 401" in lower or "http 403" in lower:
            hint = "Nextcloud rejected the file upload. Check App Password and write permission."
        elif "http 404" in lower:
            hint = "Nextcloud upload path was not found. Check Root Path and MDR storage path."
        elif "http 507" in lower:
            hint = "Nextcloud storage is full or quota was exceeded."
        else:
            hint = "Nextcloud rejected the file upload."
        return 502, f"{hint} Context: {context}. Technical: {technical}"
    if "target archive file already exists" in lower:
        return 409, f"Archive target file already exists. Context: {context}. Technical: {technical}"

    return 400, f"Archive upload failed. Context: {context}. Technical: {technical}"


def _raise_archive_upload_error(exc: Exception, *, context: str) -> None:
    status_code, detail = _archive_upload_error_detail(exc, context=context)
    raise HTTPException(status_code=status_code, detail=detail)


def _ensure_active_mdr_category(db: Session, mdr_code: str | None) -> str:
    code = str(mdr_code or "").strip().upper()
    if not code:
        raise HTTPException(status_code=422, detail="MDR code is required.")
    exists = (
        db.query(MdrCategory.code)
        .filter(MdrCategory.code == code, MdrCategory.is_active.is_(True))
        .first()
    )
    if not exists:
        raise HTTPException(status_code=422, detail="MDR code is not active or does not exist.")
    return code


def _revision_file_meta(
    revision: DocumentRevision | None,
) -> tuple[int | None, str | None, int | None, str | None]:
    if not revision:
        return None, None, None, None
    pdf_id: int | None = None
    pdf_name: str | None = None
    native_id: int | None = None
    native_name: str | None = None
    for item in revision.archive_files or []:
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
    for item in revision.archive_files or []:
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


def _parse_filter_date(value: str | None, field_name: str) -> datetime | None:
    raw = str(value or "").strip()
    if not raw:
        return None
    try:
        return datetime.strptime(raw, "%Y-%m-%d")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"Invalid `{field_name}` format (YYYY-MM-DD expected).") from exc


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


def _archive_document_names(document: MdrDocument | None) -> tuple[str | None, str | None, str | None]:
    if not document:
        return None, None, None
    project_name = None
    discipline_name = None
    package_name = None
    if document.project:
        project_name = document.project.name_p or document.project.name_e
    if document.discipline:
        discipline_name = document.discipline.name_p or document.discipline.name_e
    if document.package:
        package_name = document.package.name_p or document.package.name_e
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
        "row_message": "این مدرک در MDR ثبت شده و هنوز فایل آپلود نشده است.",
        "_sort_at": sort_at,
    }


def _matches_archive_search(document: MdrDocument, revision_row: DocumentRevision | None, raw_search: str) -> bool:
    term = str(raw_search or "").strip().lower()
    if not term:
        return True
    values = [
        document.doc_number,
        document.doc_title_e,
        document.doc_title_p,
        document.subject,
        getattr(revision_row, "status", None),
        getattr(revision_row, "revision", None),
    ]
    return any(term in str(value or "").strip().lower() for value in values)


def _extract_serial_from_doc_number(doc_number: str, prefix: str, suffix: str) -> str | None:
    try:
        value = str(doc_number or "").strip().upper()
        pfx = str(prefix or "").strip().upper()
        sfx = str(suffix or "").strip().upper()
        if not value.startswith(pfx):
            return None
        middle = value[len(pfx):]
        if sfx and middle.endswith(sfx):
            middle = middle[: -len(sfx)]
        middle = str(middle or "").strip()
        if not middle.isdigit():
            return None
        return middle
    except Exception:
        return None


def _resolve_single_subject(subject_e: str | None, subject_p: str | None) -> str:
    p = str(subject_p or "").strip()
    if p:
        return p
    return str(subject_e or "").strip()


def _subject_key_for_coding(subject_e: str | None, subject_p: str | None) -> str:
    # Single-subject policy: if subject_p is empty, fallback to subject_e.
    return _resolve_single_subject(subject_e, subject_p)


def _normal_org_code(value: str | None) -> str:
    return str(value or "").strip().upper()


def _preparer_code_from_doc_number(doc_number: str | None) -> str:
    parts = str(doc_number or "").strip().upper().split("-")
    return parts[0].strip() if len(parts) >= 4 else ""


def _serialize_preparer_org(row: Organization) -> dict[str, Any]:
    return {
        "id": int(row.id or 0),
        "code": row.code,
        "name": row.name,
        "org_type": row.org_type,
    }


def _resolve_preparer_org(
    db: Session,
    *,
    preparer_org_id: int | None = None,
    preparer_org_code: str | None = None,
    doc_number: str | None = None,
) -> tuple[int | None, str | None]:
    org_id = int(preparer_org_id or 0) or None
    code = _normal_org_code(preparer_org_code) or _preparer_code_from_doc_number(doc_number)
    row = None
    if org_id:
        row = db.query(Organization).filter(Organization.id == org_id).first()
    elif code:
        row = db.query(Organization).filter(Organization.code == code).first()

    if not row:
        if org_id or code:
            raise HTTPException(status_code=422, detail="Selected preparer organization was not found.")
        return None, None
    if not row.is_active:
        raise HTTPException(status_code=422, detail="Selected preparer organization is inactive.")
    if str(row.org_type or "").strip().lower() == "system":
        raise HTTPException(status_code=422, detail="System organization cannot be used as document preparer.")
    resolved_code = _normal_org_code(row.code)
    if "-" in resolved_code:
        raise HTTPException(status_code=422, detail="Preparer organization code cannot contain '-' for document numbering.")
    return int(row.id or 0), resolved_code


def _validate_preparer_prefix(doc_number: str, preparer_org_code: str | None) -> None:
    code = _normal_org_code(preparer_org_code)
    if code and not str(doc_number or "").strip().upper().startswith(f"{code}-"):
        raise HTTPException(
            status_code=422,
            detail=f"Document number must start with preparer organization code: {code}-",
        )


class DocumentMetadataUpdateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    subject: Optional[str] = None
    notes: Optional[str] = None


class DocumentReclassifyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project_code: str
    mdr_code: str
    phase_code: str
    discipline_code: str
    package_code: str
    block: str
    level_code: str


class DocumentCommentCreateIn(BaseModel):
    body: str
    parent_id: Optional[int] = None
    revision_id: Optional[int] = None


class DocumentCommentUpdateIn(BaseModel):
    body: str


class DocumentRelationCreateIn(BaseModel):
    target_document_id: Optional[int] = None
    target_entity_type: Optional[str] = "document"
    target_entity_id: Optional[int] = None
    target_code: Optional[str] = None
    relation_type: Optional[str] = "related"
    notes: Optional[str] = None


class DocumentTagCreateIn(BaseModel):
    name: str
    color: Optional[str] = None


class DocumentTagAssignIn(BaseModel):
    tag_id: Optional[int] = None
    tag_name: Optional[str] = None
    color: Optional[str] = None


class ArchiveFilePublicShareCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expire_date: Optional[str] = None
    password: Optional[str] = None
    regenerate: bool = False


def _parse_json_text(raw: str | None) -> Any:
    text = str(raw or "").strip()
    if not text:
        return None
    try:
        return json.loads(text)
    except Exception:
        return text


def _user_display_name(user_obj: Any) -> str | None:
    if not user_obj:
        return None
    return str(getattr(user_obj, "full_name", None) or getattr(user_obj, "email", None) or "").strip() or None


def _serialize_document_payload(document: MdrDocument) -> dict[str, Any]:
    return {
        "id": int(document.id or 0),
        "doc_number": document.doc_number,
        "doc_title_e": document.doc_title_e,
        "doc_title_p": document.doc_title_p,
        "subject": document.subject,
        "preparer_org_id": int(document.preparer_org_id or 0) or None,
        "preparer_org_code": document.preparer_org_code,
        "preparer_org_name": getattr(getattr(document, "preparer_organization", None), "name", None),
        "project_code": document.project_code,
        "phase_code": document.phase_code,
        "discipline_code": document.discipline_code,
        "package_code": document.package_code,
        "block": document.block,
        "level_code": document.level_code,
        "mdr_code": document.mdr_code,
        "notes": document.notes,
        "created_at": document.created_at.isoformat() if document.created_at else None,
        "updated_at": document.updated_at.isoformat() if document.updated_at else None,
        "deleted_at": document.deleted_at.isoformat() if document.deleted_at else None,
        "updated_by_id": document.updated_by_id,
        "updated_by_name": _user_display_name(getattr(document, "updated_by", None)),
        "deleted_by_id": document.deleted_by_id,
        "deleted_by_name": _user_display_name(getattr(document, "deleted_by", None)),
    }


def _serialize_archive_file(row: ArchiveFile | None) -> dict[str, Any] | None:
    if not row:
        return None
    return {
        "id": int(row.id or 0),
        "name": row.original_name,
        "mime_type": row.mime_type,
        "detected_mime": row.detected_mime,
        "size_bytes": row.size_bytes,
        "file_kind": row.file_kind,
        "status": row.status,
        "is_primary": bool(row.is_primary) if row.is_primary is not None else True,
        "revision": row.revision,
        "uploaded_at": row.uploaded_at.isoformat() if row.uploaded_at else None,
        **archive_service.public_share_support_payload(row),
    }


def _serialize_revision_payload(row: DocumentRevision | None) -> dict[str, Any] | None:
    if not row:
        return None
    return {
        "revision_id": int(row.id or 0),
        "revision": row.revision,
        "status": row.status,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


def _serialize_activity_payload(row: DocumentActivity) -> dict[str, Any]:
    return {
        "id": int(row.id or 0),
        "document_id": int(row.document_id or 0),
        "action": row.action,
        "detail": row.detail,
        "before_data": _parse_json_text(row.before_json),
        "after_data": _parse_json_text(row.after_json),
        "actor_user_id": row.actor_user_id,
        "actor_name": row.actor_name,
        "actor_email": row.actor_email,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


def _comment_revision_label(revision: DocumentRevision | None) -> str:
    if not revision:
        return "کل مدرک"
    label = f"Rev {str(revision.revision or '').strip() or '-'}"
    status = str(revision.status or "").strip()
    return f"{label} | {status}" if status else label


def _serialize_comment_payload(row: DocumentComment) -> dict[str, Any]:
    revision = getattr(row, "revision", None)
    return {
        "id": int(row.id or 0),
        "document_id": int(row.document_id or 0),
        "parent_id": int(row.parent_id or 0) or None,
        "revision_id": int(row.revision_id or 0) or None,
        "revision": getattr(revision, "revision", None),
        "revision_status": getattr(revision, "status", None),
        "revision_label": _comment_revision_label(revision),
        "author_id": int(row.author_id or 0) or None,
        "author_name": row.author_name,
        "author_email": row.author_email,
        "body": None if row.deleted_at else row.body,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
        "deleted_at": row.deleted_at.isoformat() if row.deleted_at else None,
        "is_deleted": bool(row.deleted_at),
        "children": [],
    }


def _build_comment_tree(rows: list[DocumentComment]) -> list[dict[str, Any]]:
    ordered = sorted(
        rows,
        key=lambda row: (
            row.created_at.isoformat() if row.created_at else "",
            int(row.id or 0),
        ),
    )
    by_id: dict[int, dict[str, Any]] = {}
    roots: list[dict[str, Any]] = []
    for row in ordered:
        payload = _serialize_comment_payload(row)
        by_id[payload["id"]] = payload
        parent_id = payload["parent_id"]
        if parent_id and parent_id in by_id:
            by_id[parent_id]["children"].append(payload)
        else:
            roots.append(payload)
    return roots


def _print_comment_rows(rows: list[DocumentComment]) -> str:
    visible_rows = [row for row in rows if not row.deleted_at]
    if not visible_rows:
        return '<tr><td colspan="5" class="empty-row">کامنتی برای چاپ وجود ندارد.</td></tr>'
    items: list[str] = []
    for index, row in enumerate(visible_rows, start=1):
        author = html.escape(str(row.author_name or row.author_email or "کاربر نامشخص"))
        created_at = html.escape(
            f"{row.created_at.isoformat(sep=' ', timespec='minutes')} UTC" if row.created_at else "-"
        )
        revision_label = html.escape(_comment_revision_label(getattr(row, "revision", None)))
        body = html.escape(str(row.body or "")).replace("\n", "<br>")
        parent_note = (
            f'<span class="parent">پاسخ به #{int(row.parent_id or 0)}</span>'
            if int(row.parent_id or 0) > 0
            else ""
        )
        items.append(
            f"""
            <tr>
              <td class="row-index">{index}</td>
              <td class="comment-meta-cell">
                <strong>{author}</strong>
                <span class="ltr">{created_at}</span>
              </td>
              <td><span class="status-pill">{revision_label}</span></td>
              <td class="comment-body">{body}</td>
              <td class="parent-cell">{parent_note or "-"}</td>
            </tr>
            """
        )
    return "\n".join(items)


def _document_comments_print_html(
    *,
    document: MdrDocument,
    rows: list[DocumentComment],
    revision_id: int | None,
) -> str:
    def esc_text(value: Any) -> str:
        return html.escape(str(value or "-"))

    selected_label = "همه کامنت‌ها"
    selected_status = "-"
    latest_revision = None
    if document.revisions:
        latest_revision = sorted(
            document.revisions,
            key=lambda row: (row.created_at or datetime.min, int(row.id or 0)),
            reverse=True,
        )[0]
        selected_status = str(getattr(latest_revision, "status", "") or "-")
    if revision_id is not None:
        selected_label = "کل مدرک"
        numeric_revision = int(revision_id or 0)
        if numeric_revision > 0:
            revision = next(
                (
                    row
                    for row in (document.revisions or [])
                    if int(row.id or 0) == numeric_revision
                ),
                None,
            )
            selected_label = _comment_revision_label(revision)
            selected_status = str(getattr(revision, "status", "") or "-")

    visible_count = len([row for row in rows if not row.deleted_at])
    printed_at = datetime.utcnow().isoformat(sep=" ", timespec="minutes")
    title = document.doc_title_e or document.doc_title_p or document.subject or document.doc_number
    package_label = getattr(document, "package_code", None) or "-"
    block_label = getattr(document, "block", None) or "-"
    mdr_label = getattr(document, "mdr_code", None) or "-"
    return f"""<!doctype html>
<html lang="fa" dir="rtl">
<head>
  <meta charset="utf-8">
  <title>Document Comments - {esc_text(document.doc_number)}</title>
  <style>
    @page {{ size: A4; margin: 12mm; }}
    * {{ box-sizing: border-box; }}
    html, body {{ min-height: 100%; }}
    body {{
      margin: 0;
      color: #0f172a;
      font-family: Tahoma, Arial, sans-serif;
      font-size: 11px;
      line-height: 1.55;
      background: #e5e7eb;
      -webkit-print-color-adjust: exact;
      print-color-adjust: exact;
    }}
    table {{ width: 100%; border-collapse: collapse; table-layout: fixed; }}
    th, td {{ border: 1px solid #cbd5e1; padding: 5px 7px; vertical-align: top; }}
    th {{ background: #eaf2fb; color: #0f2f56; font-weight: 900; text-align: center; }}
    .sheet {{
      width: 186mm;
      min-height: 273mm;
      margin: 0 auto;
      padding: 0;
      background: #fff;
      box-shadow: 0 1px 8px rgba(15, 23, 42, .18);
      display: flex;
      flex-direction: column;
    }}
    .print-header {{ flex: 0 0 auto; }}
    .brand-strip {{
      display: grid;
      grid-template-columns: 40mm 1fr 43mm;
      border: 1px solid #b6c8dd;
      border-bottom: 0;
      background: #f8fbff;
    }}
    .brand-box, .title-cell, .meta-panel {{
      min-height: 26mm;
      padding: 6px 8px;
      border-left: 1px solid #b6c8dd;
      display: flex;
      flex-direction: column;
      justify-content: center;
    }}
    .brand-box {{ text-align: center; color: #0f2f56; }}
    .brand-mark {{ font-weight: 900; font-size: 13px; letter-spacing: 0; }}
    .brand-subtitle {{ margin-top: 3px; color: #64748b; font-size: 9px; font-weight: 800; }}
    .title-cell {{ text-align: center; }}
    .title-fa {{ font-size: 18px; font-weight: 900; color: #0f172a; }}
    .title-en {{ margin-top: 3px; font-size: 10px; font-weight: 900; color: #075985; }}
    .subtitle {{
      margin-top: 4px;
      color: #475569;
      font-size: 10px;
      font-weight: 700;
      overflow-wrap: anywhere;
    }}
    .meta-panel {{
      border-left: 0;
      display: grid;
      grid-template-columns: 16mm 1fr;
      gap: 0;
      padding: 0;
    }}
    .meta-panel span, .meta-panel strong {{
      display: flex;
      align-items: center;
      min-height: 8.6mm;
      border-bottom: 1px solid #d7e0ec;
      padding: 3px 6px;
    }}
    .meta-panel span {{
      color: #334155;
      background: #eef5ff;
      font-size: 9px;
      font-weight: 900;
      justify-content: center;
    }}
    .meta-panel strong {{
      color: #0f172a;
      font-size: 9.4px;
      font-weight: 900;
      justify-content: center;
      overflow-wrap: anywhere;
    }}
    .summary-bar {{
      display: grid;
      grid-template-columns: repeat(4, 1fr);
      border: 1px solid #b6c8dd;
      background: #f8fafc;
    }}
    .summary-item {{
      min-height: 10mm;
      padding: 4px 7px;
      border-left: 1px solid #d7e0ec;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 6px;
    }}
    .summary-item:last-child {{ border-left: 0; }}
    .summary-item span {{ color: #64748b; font-size: 9px; font-weight: 900; }}
    .summary-item strong {{ color: #0f172a; font-size: 10px; font-weight: 900; }}
    .content {{ flex: 1 1 auto; padding-top: 4mm; }}
    .section-title {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      background: #f1f5f9;
      border: 1px solid #cbd5e1;
      border-bottom: 0;
      margin-top: 4mm;
      padding: 5px 8px;
      font-weight: 900;
      color: #0f2f56;
    }}
    .section-title small {{
      color: #64748b;
      font-size: 9px;
      font-weight: 800;
    }}
    .info td:nth-child(odd) {{
      width: 25mm;
      text-align: center;
      background: #f8fafc;
      color: #334155;
      font-weight: 900;
    }}
    .info td:nth-child(even) {{
      text-align: right;
      color: #0f172a;
      font-weight: 800;
      overflow-wrap: anywhere;
    }}
    .comments th {{ font-size: 9.4px; }}
    .comments td {{ font-size: 9.3px; color: #111827; }}
    .comments tbody tr {{ break-inside: avoid; }}
    .comments tbody tr:nth-child(even) {{ background: #fbfdff; }}
    .row-index {{
      width: 9mm;
      text-align: center;
      color: #64748b;
      font-weight: 900;
    }}
    .comment-meta-cell strong {{
      display: block;
      color: #0f2f56;
      font-weight: 900;
      overflow-wrap: anywhere;
    }}
    .comment-meta-cell span {{
      display: block;
      margin-top: 2px;
      color: #64748b;
      font-size: 8.8px;
    }}
    .status-pill {{
      display: inline-block;
      min-width: 20mm;
      padding: 2px 7px;
      border-radius: 999px;
      background: #e0f2fe;
      color: #075985;
      border: 1px solid #bae6fd;
      font-weight: 900;
      text-align: center;
    }}
    .comment-body {{
      text-align: right;
      white-space: normal;
      overflow-wrap: anywhere;
      line-height: 1.8;
    }}
    .parent-cell {{
      text-align: center;
      color: #64748b;
      font-size: 9px;
      font-weight: 800;
    }}
    .parent {{
      display: inline-block;
      padding: 2px 7px;
      border-radius: 999px;
      background: #f8fafc;
      border: 1px solid #d7e0ec;
      color: #334155;
    }}
    .empty-row {{
      height: 24mm;
      text-align: center;
      color: #64748b;
      font-weight: 800;
    }}
    .footer-note {{
      flex: 0 0 auto;
      display: flex;
      justify-content: space-between;
      gap: 8px;
      margin-top: auto;
      padding-top: 3mm;
      border-top: 1px solid #e2e8f0;
      color: #64748b;
      font-size: 9px;
      font-weight: 700;
      direction: ltr;
    }}
    .ltr {{ direction: ltr; unicode-bidi: embed; }}
    @media print {{
      body {{ background: #fff; }}
      .sheet {{
        width: auto;
        min-height: auto;
        margin: 0;
        box-shadow: none;
      }}
      .print-header, .section-title, .info, .comments {{ break-inside: avoid; }}
    }}
  </style>
</head>
<body>
  <main class="sheet">
    <header class="print-header">
      <div class="brand-strip">
        <div class="brand-box">
          <div class="brand-mark">MDR / EDMS</div>
          <div class="brand-subtitle">Engineering Document Control</div>
        </div>
        <div class="title-cell">
          <div class="title-fa">گزارش کامنت‌های مدرک</div>
          <div class="title-en">DOCUMENT COMMENTS REPORT</div>
          <div class="subtitle">{esc_text(title)}</div>
        </div>
        <div class="meta-panel">
          <span>شماره</span><strong class="ltr">{esc_text(document.doc_number)}</strong>
          <span>فیلتر</span><strong>{esc_text(selected_label)}</strong>
          <span>تاریخ چاپ</span><strong class="ltr">{html.escape(printed_at)} UTC</strong>
        </div>
      </div>
      <div class="summary-bar">
        <div class="summary-item"><span>Project</span><strong class="ltr">{esc_text(document.project_code)}</strong></div>
        <div class="summary-item"><span>Discipline</span><strong class="ltr">{esc_text(document.discipline_code)}</strong></div>
        <div class="summary-item"><span>Status</span><strong class="ltr">{esc_text(selected_status)}</strong></div>
        <div class="summary-item"><span>Comments</span><strong>{visible_count}</strong></div>
      </div>
    </header>

    <section class="content">
      <div class="section-title"><span>مشخصات مدرک</span><small>Document Details</small></div>
      <table class="info">
        <tr><td>Document No.</td><td class="ltr">{esc_text(document.doc_number)}</td><td>Project</td><td class="ltr">{esc_text(document.project_code)}</td></tr>
        <tr><td>Discipline</td><td class="ltr">{esc_text(document.discipline_code)}</td><td>MDR Code</td><td class="ltr">{esc_text(mdr_label)}</td></tr>
        <tr><td>Package</td><td class="ltr">{esc_text(package_label)}</td><td>Block</td><td class="ltr">{esc_text(block_label)}</td></tr>
        <tr><td>Revision Filter</td><td>{esc_text(selected_label)}</td><td>Status</td><td class="ltr">{esc_text(selected_status)}</td></tr>
        <tr><td>Title</td><td colspan="3">{esc_text(title)}</td></tr>
        <tr><td>Printed At</td><td class="ltr">{html.escape(printed_at)} UTC</td><td>Comments</td><td>{visible_count}</td></tr>
      </table>

      <div class="section-title"><span>لیست کامنت‌ها</span><small>Comments Register</small></div>
      <table class="comments">
        <thead>
          <tr>
            <th style="width: 9mm;">#</th>
            <th style="width: 39mm;">ثبت‌کننده / تاریخ</th>
            <th style="width: 25mm;">Revision</th>
            <th>متن کامنت</th>
            <th style="width: 26mm;">ارجاع</th>
          </tr>
        </thead>
        <tbody>{_print_comment_rows(rows)}</tbody>
      </table>
    </section>

    <footer class="footer-note">
      <span>Printed at: {html.escape(printed_at)} UTC</span>
      <span>Document Comments - {esc_text(document.doc_number)}</span>
      <span>Comments: {visible_count}</span>
    </footer>
  </main>
</body>
</html>"""


def _external_relation_target_label(entity_type: str) -> str:
    labels = {
        "correspondence": "مکاتبه",
        "meeting_minute": "صورتجلسه",
        "rfi": "RFI",
        "ncr": "NCR",
        "tech": "فنی/TECH",
        "comm_item": "فرم",
        "site_log": "گزارش کارگاهی",
        "permit_qc": "Permit QC",
    }
    return labels.get(str(entity_type or "").strip().lower(), str(entity_type or ""))


def _serialize_external_relation_payload(row: DocumentExternalRelation, *, direction: str = "outgoing") -> dict[str, Any]:
    target_type = str(row.target_entity_type or "").strip().lower()
    return {
        "id": f"external:{int(row.id or 0)}",
        "relation_id": int(row.id or 0),
        "source_document_id": int(row.source_document_id or 0),
        "target_document_id": None,
        "target_entity_type": target_type,
        "target_entity_id": int(row.target_entity_id or 0),
        "target_code": row.target_code,
        "target_label": _external_relation_target_label(target_type),
        "relation_type": row.relation_type,
        "notes": row.notes,
        "created_by_id": row.created_by_id,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "direction": direction,
        "counterpart": {
            "id": int(row.target_entity_id or 0),
            "entity_type": target_type,
            "entity_label": _external_relation_target_label(target_type),
            "doc_number": row.target_code,
            "code": row.target_code,
            "doc_title_e": row.target_title,
            "doc_title_p": None,
            "title": row.target_title,
            "subject": row.target_title,
            "project_code": row.target_project_code,
            "discipline_code": None,
            "status": row.target_status,
            "deleted_at": None,
        },
    }


def _serialize_relation_payload(row: DocumentRelation | DocumentExternalRelation, *, direction: str) -> dict[str, Any]:
    if isinstance(row, DocumentExternalRelation):
        return _serialize_external_relation_payload(row, direction=direction)
    counterpart = row.target_document if direction == "outgoing" else row.source_document
    return {
        "id": int(row.id or 0),
        "source_document_id": int(row.source_document_id or 0),
        "target_document_id": int(row.target_document_id or 0),
        "target_entity_type": "document",
        "target_entity_id": int(row.target_document_id or 0),
        "target_code": getattr(counterpart, "doc_number", None),
        "target_label": "مدرک",
        "relation_type": row.relation_type,
        "notes": row.notes,
        "created_by_id": row.created_by_id,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "direction": direction,
        "counterpart": {
            "id": int(getattr(counterpart, "id", 0) or 0),
            "entity_type": "document",
            "entity_label": "مدرک",
            "doc_number": getattr(counterpart, "doc_number", None),
            "code": getattr(counterpart, "doc_number", None),
            "doc_title_e": getattr(counterpart, "doc_title_e", None),
            "doc_title_p": getattr(counterpart, "doc_title_p", None),
            "title": getattr(counterpart, "doc_title_e", None) or getattr(counterpart, "doc_title_p", None),
            "subject": getattr(counterpart, "subject", None),
            "project_code": getattr(counterpart, "project_code", None),
            "discipline_code": getattr(counterpart, "discipline_code", None),
            "deleted_at": (
                getattr(counterpart, "deleted_at", None).isoformat()
                if getattr(counterpart, "deleted_at", None)
                else None
            ),
        },
    }


def _serialize_tag_payload(row: DocumentTag) -> dict[str, Any]:
    return {
        "id": int(row.id or 0),
        "scope": getattr(row, "scope", None) or "document",
        "name": row.name,
        "color": row.color,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


def _serialize_tag_assignment_payload(row: DocumentTagAssignment) -> dict[str, Any]:
    tag = getattr(row, "tag", None)
    return {
        "id": int(row.id or 0),
        "document_id": int(row.document_id or 0),
        "tag_id": int(row.tag_id or 0),
        "assigned_by_id": row.assigned_by_id,
        "assigned_at": row.assigned_at.isoformat() if row.assigned_at else None,
        "tag": {
            "id": int(getattr(tag, "id", 0) or 0),
            "scope": getattr(tag, "scope", None) or "document",
            "name": getattr(tag, "name", None),
            "color": getattr(tag, "color", None),
        },
    }


@router.get("/check-status")
async def check_document_status(
    doc_code: str = Query(..., min_length=3),
    subject_e: Optional[str] = Query(None),
    subject_p: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("archive:read")),
):
    """????? ????? ??? ? ??????? ?????? ????"""
    payload = archive_service.get_document_status_info(db, doc_code, subject_e, subject_p)
    parsed_payload = payload.get("parsed") if isinstance(payload.get("parsed"), dict) else None
    if payload.get("exists") and payload.get("document_id"):
        doc = db.query(MdrDocument).filter(MdrDocument.id == payload["document_id"]).first()
        if doc:
            enforce_scope_access(
                db,
                user,
                project_code=doc.project_code,
                discipline_code=doc.discipline_code,
            )
            payload["project_code"] = doc.project_code
            payload["discipline_code"] = doc.discipline_code
    elif parsed_payload:
        enforce_scope_access(
            db,
            user,
            project_code=parsed_payload.get("project_code"),
            discipline_code=parsed_payload.get("discipline_code"),
        )
    return payload


@router.get("/doc-suggestions")
def get_doc_suggestions(
    q: Optional[str] = Query(None),
    project_code: Optional[str] = Query(None),
    limit: int = Query(default=15, ge=1, le=50),
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("archive:read")),
):
    query = db.query(MdrDocument).filter(MdrDocument.deleted_at.is_(None))
    query = apply_scope_query_filters(
        query,
        db,
        user,
        project_column=MdrDocument.project_code,
        discipline_column=MdrDocument.discipline_code,
    )

    project = str(project_code or "").strip().upper()
    if project:
        enforce_scope_access(db, user, project_code=project)
        query = query.filter(MdrDocument.project_code == project)

    term = str(q or "").strip()
    if term:
        like_term = f"%{term.replace(' ', '%')}%"
        query = query.filter(
            or_(
                MdrDocument.doc_number.ilike(like_term),
                MdrDocument.doc_title_e.ilike(like_term),
                MdrDocument.doc_title_p.ilike(like_term),
                MdrDocument.subject.ilike(like_term),
            )
        )

    rows = query.order_by(MdrDocument.doc_number.asc()).limit(limit).all()
    items = [
        {
            "id": row.id,
            "doc_number": row.doc_number,
            "title_e": row.doc_title_e or "",
            "title_p": row.doc_title_p or "",
        }
        for row in rows
    ]
    return {"ok": True, "items": items}


@router.post("/register-document")
async def register_document_only(
    doc_number: str = Form(...),
    project_code: str = Form(...),
    mdr_code: Optional[str] = Form(None),
    phase: Optional[str] = Form(None),
    discipline: Optional[str] = Form(None),
    package: Optional[str] = Form(None),
    block: Optional[str] = Form(None),
    level: Optional[str] = Form(None),
    subject_e: Optional[str] = Form(None),
    subject_p: Optional[str] = Form(None),
    preparer_org_id: Optional[int] = Form(None),
    preparer_org_code: Optional[str] = Form(None),
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("documents:create")),
):
    if not doc_number or not project_code or not package or not block:
        raise HTTPException(
            status_code=400,
            detail="Required fields missing (doc_number, project_code, package, block).",
        )

    enforce_scope_access(
        db,
        user,
        project_code=project_code,
        discipline_code=discipline,
    )

    normalized_doc_number = str(doc_number or "").strip().upper()
    resolved_preparer_org_id, resolved_preparer_org_code = _resolve_preparer_org(
        db,
        preparer_org_id=preparer_org_id,
        preparer_org_code=preparer_org_code,
        doc_number=normalized_doc_number,
    )
    _validate_preparer_prefix(normalized_doc_number, resolved_preparer_org_code)
    subject_value = _resolve_single_subject(subject_e, subject_p)
    subject_key = _subject_key_for_coding(subject_e, subject_p)
    existing_meta_doc = None
    if subject_key:
        existing_meta_doc = mdr_service.find_document_by_metadata_key(
            db,
            project_code=str(project_code or "").strip().upper(),
            mdr_code=str(mdr_code or "X").strip().upper() or "X",
            phase_code=str(phase or "X").strip().upper() or "X",
            discipline_code=str(discipline or "XX").strip().upper() or "XX",
            package_code=str(package or "").strip().upper(),
            block=str(block or "").strip().upper(),
            level_code=str(level or "GEN").strip().upper() or "GEN",
            subject=subject_key,
            preparer_org_code=resolved_preparer_org_code,
        )
    if existing_meta_doc:
        status_info = archive_service.get_document_status_info(db, existing_meta_doc.doc_number)
        return {
            "ok": True,
            "created": False,
            "document_id": existing_meta_doc.id,
            "doc_number": existing_meta_doc.doc_number,
            "title": existing_meta_doc.doc_title_e or existing_meta_doc.subject or "",
            "last_revision": status_info.get("last_revision", "N/A"),
            "last_status": status_info.get("last_status", "Registered"),
            "next_revision_suggestion": status_info.get("next_revision_suggestion", "00"),
            "duplicate_meta": True,
        }

    active_mdr_code = _ensure_active_mdr_category(db, mdr_code or "X")
    meta_data = {
        "doc_number": normalized_doc_number,
        "project_code": str(project_code or "").strip().upper(),
        "mdr_code": active_mdr_code,
        "phase": str(phase or "X").strip().upper() or "X",
        "discipline": str(discipline or "XX").strip().upper() or "XX",
        "package": str(package or "").strip().upper(),
        "block": str(block or "").strip().upper(),
        "level": str(level or "GEN").strip().upper() or "GEN",
        "subject_e": subject_value,
        "subject_p": subject_value,
        "preparer_org_id": resolved_preparer_org_id,
        "preparer_org_code": resolved_preparer_org_code,
    }

    try:
        doc, created = archive_service.register_document_metadata(
            db=db,
            meta_data=meta_data,
            actor=user,
        )
        status_info = archive_service.get_document_status_info(db, doc.doc_number)
        return {
            "ok": True,
            "created": bool(created),
            "document_id": doc.id,
            "doc_number": doc.doc_number,
            "title": doc.doc_title_e or doc.subject or "",
            "last_revision": status_info.get("last_revision", "N/A"),
            "last_status": status_info.get("last_status", "Registered"),
            "next_revision_suggestion": status_info.get("next_revision_suggestion", "00"),
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/upload")
async def upload_file(
    document_id: int = Form(...),
    revision: str = Form(...),
    status: str = Form("IFA"),
    file_kind: str = Form("pdf"),
    openproject_work_package_id: Optional[int] = Form(None),
    file: UploadFile | None = File(default=None),
    files: list[UploadFile] | None = File(default=None),
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("archive:update")),
):
    """????? ???? ???? ???? ?? ????? ???? ????"""
    document = db.query(MdrDocument).filter(MdrDocument.id == document_id).first()
    if not document:
        raise HTTPException(status_code=404, detail="Document not found")
    enforce_scope_access(
        db,
        user,
        project_code=document.project_code,
        discipline_code=document.discipline_code,
    )
    try:
        upload_files = _combined_upload_files(file, files)
        if not upload_files:
            raise HTTPException(status_code=400, detail="No upload file was provided.")
        normalized_kind = _file_kind(file_kind)
        if len(upload_files) > 1 and normalized_kind != "native":
            raise HTTPException(status_code=400, detail="Multiple files are supported for Native uploads only.")

        if normalized_kind == "native":
            results = archive_service.save_native_upload_files(
                db=db,
                files=upload_files,
                document_id=document_id,
                revision_code=revision,
                status_code=status,
                openproject_work_package_id=openproject_work_package_id,
                is_admin=user.role == "admin",
                actor=user,
            )
        else:
            result = archive_service.save_upload_file(
                db=db,
                file=upload_files[0],
                document_id=document_id,
                revision_code=revision,
                status_code=status,
                file_kind=normalized_kind,
                openproject_work_package_id=openproject_work_package_id,
                is_admin=user.role == "admin",
                actor=user,
            )
            results = [result]

        first_result = results[0]
        status_map, fallback_status = _archive_openproject_status_map(
            db, [int(result.id or 0) for result in results]
        )
        return {
            "ok": True,
            "message": "???? ?? ?????? ????? ??.",
            "file_id": first_result.id,
            "file_ids": [result.id for result in results],
            "new_name": first_result.original_name,
            "names": [result.original_name for result in results],
            "revision": first_result.revision,
            "sha256": first_result.sha256,
            "detected_mime": first_result.detected_mime,
            "validation_status": first_result.validation_status,
            "mirror_status": first_result.mirror_status,
            **_archive_openproject_payload(status_map, fallback_status, int(first_result.id or 0)),
        }
    except HTTPException:
        raise
    except Exception as e:
        print(f"Upload Error: {e}")
        _raise_archive_upload_error(e, context="archive upload")


@router.post("/upload-dual")
async def upload_dual_files(
    document_id: int = Form(...),
    revision: str = Form(...),
    status: str = Form("IFA"),
    openproject_work_package_id: Optional[int] = Form(None),
    pdf_file: UploadFile = File(...),
    native_file: UploadFile | None = File(default=None),
    native_files: list[UploadFile] | None = File(default=None),
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("archive:update")),
):
    """Upload both PDF and Native files and link them as companion files."""
    document = db.query(MdrDocument).filter(MdrDocument.id == document_id).first()
    if not document:
        raise HTTPException(status_code=404, detail="Document not found")
    enforce_scope_access(
        db,
        user,
        project_code=document.project_code,
        discipline_code=document.discipline_code,
    )
    try:
        native_uploads = _combined_upload_files(native_file, native_files)
        if not native_uploads:
            raise HTTPException(status_code=400, detail="At least one Native file is required.")
        pdf_entry, native_entries = archive_service.save_dual_upload_files_multi(
            db=db,
            pdf_file=pdf_file,
            native_files=native_uploads,
            document_id=document_id,
            revision_code=revision,
            status_code=status,
            openproject_work_package_id=openproject_work_package_id,
            is_admin=user.role == "admin",
            actor=user,
        )
        native_entry = native_entries[0]
        status_map, fallback_status = _archive_openproject_status_map(
            db, [int(pdf_entry.id or 0), *[int(row.id or 0) for row in native_entries]]
        )
        return {
            "ok": True,
            "message": "Dual files uploaded successfully.",
            "document_id": document_id,
            "revision": revision,
            "pdf_file_id": pdf_entry.id,
            "native_file_id": native_entry.id,
            "native_file_ids": [row.id for row in native_entries],
            "pdf_name": pdf_entry.original_name,
            "native_name": native_entry.original_name,
            "native_names": [row.original_name for row in native_entries],
            "pdf_sha256": pdf_entry.sha256,
            "native_sha256": native_entry.sha256,
            "native_sha256s": [row.sha256 for row in native_entries],
            "pdf_validation_status": pdf_entry.validation_status,
            "native_validation_status": native_entry.validation_status,
            "native_validation_statuses": [row.validation_status for row in native_entries],
            "mirror_status": {
                "pdf": pdf_entry.mirror_status,
                "native": native_entry.mirror_status,
                "native_files": [row.mirror_status for row in native_entries],
            },
            "openproject_sync_status": {
                "pdf": _archive_openproject_payload(status_map, fallback_status, int(pdf_entry.id or 0))[
                    "openproject_sync_status"
                ],
                "native": _archive_openproject_payload(
                    status_map, fallback_status, int(native_entry.id or 0)
                )["openproject_sync_status"],
            },
        }
    except HTTPException:
        raise
    except Exception as e:
        print(f"Dual Upload Error: {e}")
        _raise_archive_upload_error(e, context="archive dual upload")


@router.post("/register-and-upload")
async def register_and_upload(
    file: UploadFile = File(...),
    revision: str = Form(...),
    status: str = Form("IFA"),
    file_kind: str = Form("pdf"),
    openproject_work_package_id: Optional[int] = Form(None),
    doc_number: Optional[str] = Form(None),
    project_code: Optional[str] = Form(None),
    mdr_code: Optional[str] = Form(None),
    phase: Optional[str] = Form(None),
    discipline: Optional[str] = Form(None),
    package: Optional[str] = Form(None),
    block: Optional[str] = Form(None),
    level: Optional[str] = Form(None),
    subject_e: Optional[str] = Form(None),
    subject_p: Optional[str] = Form(None),
    preparer_org_id: Optional[int] = Form(None),
    preparer_org_code: Optional[str] = Form(None),
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("archive:update")),
):
    """??? ?????? ???? + ????? ????"""
    if not doc_number or not project_code or not package or not block:
        raise HTTPException(
            status_code=400,
            detail="??????? ???? ??? (?????? ?????? ????? ????) ???? ???.",
        )
    enforce_scope_access(
        db,
        user,
        project_code=project_code,
        discipline_code=discipline,
    )

    try:
        normalized_doc_number = str(doc_number or "").strip().upper()
        resolved_preparer_org_id, resolved_preparer_org_code = _resolve_preparer_org(
            db,
            preparer_org_id=preparer_org_id,
            preparer_org_code=preparer_org_code,
            doc_number=normalized_doc_number,
        )
        _validate_preparer_prefix(normalized_doc_number, resolved_preparer_org_code)
        active_mdr_code = _ensure_active_mdr_category(db, mdr_code or "X")
        meta_data = {
            "doc_number": normalized_doc_number,
            "project_code": project_code,
            "mdr_code": active_mdr_code,
            "phase": phase or "X",
            "discipline": discipline or "XX",
            "package": package,
            "block": block,
            "level": level or "XX",
            "subject_e": _resolve_single_subject(subject_e, subject_p),
            "subject_p": _resolve_single_subject(subject_e, subject_p),
            "preparer_org_id": resolved_preparer_org_id,
            "preparer_org_code": resolved_preparer_org_code,
        }

        result = archive_service.register_and_upload_document(
            db=db,
            file=file,
            meta_data=meta_data,
            revision_code=revision,
            status_code=status,
            file_kind=file_kind,
            openproject_work_package_id=openproject_work_package_id,
            is_admin=user.role == "admin",
            actor=user,
        )
        status_map, fallback_status = _archive_openproject_status_map(db, [int(result.id or 0)])

        return {
            "ok": True,
            "message": "???? ?? ?????? ??? ? ???? ????? ??.",
            "file_id": result.id,
            "doc_number": meta_data["doc_number"],
            "sha256": result.sha256,
            "detected_mime": result.detected_mime,
            "validation_status": result.validation_status,
            "mirror_status": result.mirror_status,
            **_archive_openproject_payload(status_map, fallback_status, int(result.id or 0)),
        }
    except HTTPException:
        raise
    except Exception as e:
        print(f"Full Register Error: {e}")
        _raise_archive_upload_error(e, context="archive register and upload")


@router.post("/register-and-upload-dual")
async def register_and_upload_dual(
    pdf_file: UploadFile = File(...),
    native_file: UploadFile | None = File(default=None),
    native_files: list[UploadFile] | None = File(default=None),
    revision: str = Form(...),
    status: str = Form("IFA"),
    openproject_work_package_id: Optional[int] = Form(None),
    doc_number: Optional[str] = Form(None),
    project_code: Optional[str] = Form(None),
    mdr_code: Optional[str] = Form(None),
    phase: Optional[str] = Form(None),
    discipline: Optional[str] = Form(None),
    package: Optional[str] = Form(None),
    block: Optional[str] = Form(None),
    level: Optional[str] = Form(None),
    subject_e: Optional[str] = Form(None),
    subject_p: Optional[str] = Form(None),
    preparer_org_id: Optional[int] = Form(None),
    preparer_org_code: Optional[str] = Form(None),
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("archive:update")),
):
    if not doc_number or not project_code or not package or not block:
        raise HTTPException(
            status_code=400,
            detail="??????? ???? ??? (?????? ?????? ????? ????) ???? ???.",
        )
    enforce_scope_access(
        db,
        user,
        project_code=project_code,
        discipline_code=discipline,
    )
    try:
        normalized_doc_number = str(doc_number or "").strip().upper()
        resolved_preparer_org_id, resolved_preparer_org_code = _resolve_preparer_org(
            db,
            preparer_org_id=preparer_org_id,
            preparer_org_code=preparer_org_code,
            doc_number=normalized_doc_number,
        )
        _validate_preparer_prefix(normalized_doc_number, resolved_preparer_org_code)
        active_mdr_code = _ensure_active_mdr_category(db, mdr_code or "X")
        meta_data = {
            "doc_number": normalized_doc_number,
            "project_code": project_code,
            "mdr_code": active_mdr_code,
            "phase": phase or "X",
            "discipline": discipline or "XX",
            "package": package,
            "block": block,
            "level": level or "XX",
            "subject_e": _resolve_single_subject(subject_e, subject_p),
            "subject_p": _resolve_single_subject(subject_e, subject_p),
            "preparer_org_id": resolved_preparer_org_id,
            "preparer_org_code": resolved_preparer_org_code,
        }

        native_uploads = _combined_upload_files(native_file, native_files)
        if not native_uploads:
            raise HTTPException(status_code=400, detail="At least one Native file is required.")
        pdf_entry, native_entries = archive_service.register_and_upload_dual_document_multi(
            db=db,
            pdf_file=pdf_file,
            native_files=native_uploads,
            meta_data=meta_data,
            revision_code=revision,
            status_code=status,
            openproject_work_package_id=openproject_work_package_id,
            is_admin=user.role == "admin",
            actor=user,
        )
        native_entry = native_entries[0]
        status_map, fallback_status = _archive_openproject_status_map(
            db, [int(pdf_entry.id or 0), *[int(row.id or 0) for row in native_entries]]
        )

        return {
            "ok": True,
            "message": "Dual files uploaded successfully.",
            "doc_number": meta_data["doc_number"],
            "revision": revision,
            "pdf_file_id": pdf_entry.id,
            "native_file_id": native_entry.id,
            "native_file_ids": [row.id for row in native_entries],
            "pdf_sha256": pdf_entry.sha256,
            "native_sha256": native_entry.sha256,
            "native_sha256s": [row.sha256 for row in native_entries],
            "pdf_validation_status": pdf_entry.validation_status,
            "native_validation_status": native_entry.validation_status,
            "native_validation_statuses": [row.validation_status for row in native_entries],
            "mirror_status": {
                "pdf": pdf_entry.mirror_status,
                "native": native_entry.mirror_status,
                "native_files": [row.mirror_status for row in native_entries],
            },
            "openproject_sync_status": {
                "pdf": _archive_openproject_payload(status_map, fallback_status, int(pdf_entry.id or 0))[
                    "openproject_sync_status"
                ],
                "native": _archive_openproject_payload(
                    status_map, fallback_status, int(native_entry.id or 0)
                )["openproject_sync_status"],
            },
        }
    except HTTPException:
        raise
    except Exception as e:
        print(f"Full Dual Register Error: {e}")
        _raise_archive_upload_error(e, context="archive register and dual upload")


@router.get("/list")
async def list_archives(
    skip: int = 0,
    limit: int = 50,
    search: Optional[str] = None,
    project_code: Optional[str] = None,
    discipline_code: Optional[str] = None,
    status: Optional[str] = None,
    file_presence: Optional[str] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    site_code: Optional[str] = None,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("archive:read")),
):
    normalized_presence = str(file_presence or "").strip().lower() or "all"
    if normalized_presence not in {"all", "with_file", "mdr_only"}:
        raise HTTPException(status_code=400, detail="Invalid `file_presence` value.")

    file_query = (
        db.query(ArchiveFile)
        .options(
            joinedload(ArchiveFile.document_revision)
            .joinedload(DocumentRevision.document)
            .joinedload(MdrDocument.project),
            joinedload(ArchiveFile.document_revision)
            .joinedload(DocumentRevision.document)
            .joinedload(MdrDocument.discipline),
            joinedload(ArchiveFile.document_revision)
            .joinedload(DocumentRevision.document)
            .joinedload(MdrDocument.package),
            joinedload(ArchiveFile.document_revision)
            .joinedload(DocumentRevision.document)
            .joinedload(MdrDocument.preparer_organization),
            joinedload(ArchiveFile.document_revision).joinedload(DocumentRevision.archive_files),
        )
        .join(DocumentRevision)
        .join(MdrDocument)
        .filter(ArchiveFile.deleted_at.is_(None), MdrDocument.deleted_at.is_(None))
    )
    file_query = apply_scope_query_filters(
        file_query,
        db,
        user,
        project_column=MdrDocument.project_code,
        discipline_column=MdrDocument.discipline_code,
    )
    # Keep list rows focused on one row per revision/document.
    # Native companion files are still reachable via `native_file_id`, but
    # Native-only uploads are primary files and must remain visible.
    file_query = file_query.filter(
        or_(ArchiveFile.is_primary.is_(True), ArchiveFile.is_primary.is_(None))
    )
    file_query = file_query.filter(
        or_(
            ArchiveFile.file_kind.is_(None),
            ArchiveFile.file_kind != "native",
            ArchiveFile.is_primary.is_(True),
        )
    )

    if search:
        search_term = f"%{search}%"
        file_query = file_query.filter(
            or_(
                ArchiveFile.original_name.ilike(search_term),
                MdrDocument.doc_number.ilike(search_term),
                DocumentRevision.status.ilike(search_term),
                MdrDocument.doc_title_e.ilike(search_term),
                MdrDocument.doc_title_p.ilike(search_term),
            )
        )

    project_code = str(project_code or "").strip()
    if project_code:
        file_query = file_query.filter(MdrDocument.project_code == project_code)

    discipline_code = str(discipline_code or "").strip()
    if discipline_code:
        file_query = file_query.filter(MdrDocument.discipline_code == discipline_code)

    status = str(status or "").strip()
    if status:
        file_query = file_query.filter(ArchiveFile.status.ilike(status))

    from_dt = _parse_filter_date(date_from, "date_from")
    to_dt = _parse_filter_date(date_to, "date_to")
    if from_dt and to_dt and from_dt > to_dt:
        raise HTTPException(status_code=400, detail="`date_from` must be earlier than or equal to `date_to`.")
    if from_dt:
        file_query = file_query.filter(ArchiveFile.uploaded_at >= from_dt)
    if to_dt:
        file_query = file_query.filter(ArchiveFile.uploaded_at < (to_dt + timedelta(days=1)))

    file_rows = file_query.order_by(ArchiveFile.uploaded_at.desc(), ArchiveFile.id.desc()).all()
    status_map, fallback_status = _archive_openproject_status_map(
        db, [int(row.id or 0) for row in file_rows]
    )
    normalized_site_code = normalize_site_code(site_code)
    site_scope = site_manifest_policy_scope(normalized_site_code) if normalized_site_code else ""
    pinned_ids: set[int] = set()
    if site_scope:
        file_ids = [int(row.id or 0) for row in file_rows if int(row.id or 0) > 0]
        if file_ids:
            pinned_rows = (
                db.query(LocalSyncManifest.file_id)
                .filter(
                    LocalSyncManifest.file_id.in_(file_ids),
                    LocalSyncManifest.policy_scope == site_scope,
                    LocalSyncManifest.is_pinned.is_(True),
                )
                .all()
            )
            pinned_ids = {int(row.file_id) for row in pinned_rows}

    uploaded_document_ids = {
        int(getattr(getattr(row, "document_revision", None), "document_id", 0) or 0)
        for row in file_rows
        if int(getattr(getattr(row, "document_revision", None), "document_id", 0) or 0) > 0
    }

    mdr_query = (
        db.query(MdrDocument)
        .options(
            joinedload(MdrDocument.project),
            joinedload(MdrDocument.discipline),
            joinedload(MdrDocument.package),
            joinedload(MdrDocument.preparer_organization),
            joinedload(MdrDocument.revisions).joinedload(DocumentRevision.archive_files),
        )
        .filter(MdrDocument.deleted_at.is_(None))
    )
    mdr_query = apply_scope_query_filters(
        mdr_query,
        db,
        user,
        project_column=MdrDocument.project_code,
        discipline_column=MdrDocument.discipline_code,
    )
    if project_code:
        mdr_query = mdr_query.filter(MdrDocument.project_code == project_code)
    if discipline_code:
        mdr_query = mdr_query.filter(MdrDocument.discipline_code == discipline_code)
    mdr_documents = mdr_query.all()

    merged_rows: list[dict[str, Any]] = []
    if normalized_presence != "mdr_only":
        merged_rows.extend(
            _serialize_archive_list_file_row(
                row,
                status_map=status_map,
                fallback_status=fallback_status,
                pinned_ids=pinned_ids,
                site_scope=site_scope,
            )
            for row in file_rows
        )

    normalized_status = status.lower()
    if normalized_presence != "with_file":
        for document_row in mdr_documents:
            if int(document_row.id or 0) in uploaded_document_ids:
                continue
            if archive_service._latest_live_file(document_row):
                continue
            latest_revision = _latest_revision_for_document(document_row)
            if search and not _matches_archive_search(document_row, latest_revision, search):
                continue
            if normalized_status:
                candidate_status = str(getattr(latest_revision, "status", "") or "").strip().lower()
                if candidate_status != normalized_status:
                    continue
            sort_dt = latest_revision.created_at if latest_revision and latest_revision.created_at else document_row.created_at
            if from_dt and (not sort_dt or sort_dt < from_dt):
                continue
            if to_dt and (not sort_dt or sort_dt >= (to_dt + timedelta(days=1))):
                continue
            merged_rows.append(_serialize_archive_list_mdr_only_row(document_row))

    merged_rows.sort(key=lambda row: (str(row.get("_sort_at") or ""), int(row.get("document_id") or 0)), reverse=True)
    total = len(merged_rows)
    summary = {
        "total_documents": total,
        "with_file": sum(1 for row in merged_rows if not bool(row.get("is_mdr_only"))),
        "mdr_only": sum(1 for row in merged_rows if bool(row.get("is_mdr_only"))),
    }
    data = merged_rows[skip : skip + limit]
    for row in data:
        row.pop("_sort_at", None)

    return {"ok": True, "total": total, "summary": summary, "data": data}


@router.get("/revision-history/{document_id}")
async def revision_history(
    document_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("archive:read")),
):
    document = (
        db.query(MdrDocument)
        .options(joinedload(MdrDocument.revisions).joinedload(DocumentRevision.archive_files))
        .filter(MdrDocument.id == document_id)
        .first()
    )
    if not document:
        raise HTTPException(status_code=404, detail="Document not found")

    enforce_scope_access(
        db,
        user,
        project_code=document.project_code,
        discipline_code=document.discipline_code,
    )
    all_file_ids: list[int] = []
    for rev in document.revisions or []:
        for af in rev.archive_files or []:
            if af.deleted_at is not None:
                continue
            all_file_ids.append(int(af.id or 0))
    status_map, fallback_status = _archive_openproject_status_map(db, all_file_ids)

    revisions_payload = []
    for rev in sorted(
        document.revisions or [],
        key=lambda r: (r.created_at is not None, r.created_at or ""),
        reverse=True,
    ):
        files_payload = []
        for af in sorted(
            rev.archive_files or [],
            key=lambda r: (r.uploaded_at is not None, r.uploaded_at or ""),
            reverse=True,
        ):
            if af.deleted_at is not None:
                continue
            op_payload = _archive_openproject_payload(status_map, fallback_status, int(af.id or 0))
            files_payload.append(
                {
                    "id": af.id,
                    "name": af.original_name,
                    "file_kind": _file_kind(af.file_kind),
                    "size": af.size_bytes,
                    "mime_type": af.mime_type,
                    "detected_mime": af.detected_mime,
                    "validation_status": af.validation_status,
                    "sha256": af.sha256,
                    "storage_backend": af.storage_backend,
                    "gdrive_file_id": af.gdrive_file_id,
                    "mirror_provider": getattr(af, "mirror_provider", None),
                    "mirror_remote_id": getattr(af, "mirror_remote_id", None),
                    "mirror_remote_url": getattr(af, "mirror_remote_url", None),
                    "mirror_status": af.mirror_status,
                    "mirror_updated_at": af.mirror_updated_at.isoformat() if af.mirror_updated_at else None,
                    "status": af.status,
                    "is_primary": True if af.is_primary is None else bool(af.is_primary),
                    "companion_file_id": af.companion_file_id,
                    "uploaded_at": af.uploaded_at.isoformat() if af.uploaded_at else None,
                    **archive_service.public_share_support_payload(af),
                    "public_share": archive_service.serialize_archive_public_share(
                        archive_service._active_archive_public_share(db, int(af.id or 0))
                    ),
                    **op_payload,
                }
            )

        revisions_payload.append(
            {
                "revision_id": rev.id,
                "revision": rev.revision,
                "status": rev.status,
                "created_at": rev.created_at.isoformat() if rev.created_at else None,
                "files": files_payload,
            }
        )

    return {
        "ok": True,
        "document": {
            "id": document.id,
            "doc_number": document.doc_number,
            "title_e": document.doc_title_e,
            "title_p": document.doc_title_p,
            "project_code": document.project_code,
            "discipline_code": document.discipline_code,
        },
        "revisions": revisions_payload,
    }


def _stream_from_webdav(
    db: Session,
    file_record: ArchiveFile,
    stored_path: str,
    *,
    inline: bool = False,
) -> StreamingResponse:
    """Stream file from Nextcloud WebDAV."""
    integrations = get_storage_integrations(db)
    runtime = resolve_nextcloud_runtime(integrations)

    if not runtime.get("enabled") or runtime.get("mode") != "webdav":
        raise HTTPException(status_code=503, detail="WebDAV storage not configured.")

    adapter = NextcloudAdapter(
        base_url=str(runtime.get("base_url") or ""),
        username=str(runtime.get("username") or ""),
        app_password=str(runtime.get("app_password") or ""),
        root_path=str(runtime.get("root_path") or ""),
        connect_timeout=float(runtime.get("connect_timeout") or 5),
        read_timeout=float(runtime.get("read_timeout") or 10),
        tls_verify=bool(runtime.get("tls_verify")),
    )

    # Strip "webdav://" prefix
    remote_path = stored_path.replace("webdav://", "", 1)

    # Check if file exists
    if not adapter.file_exists(remote_path):
        raise HTTPException(status_code=404, detail="File not found on Nextcloud.")

    # Stream response
    return StreamingResponse(
        adapter.download_file_stream(remote_path),
        media_type=file_record.mime_type or "application/octet-stream",
        headers={
            "Content-Disposition": _content_disposition_header(
                "inline" if inline else "attachment",
                file_record.original_name,
            )
        },
    )


@router.get("/download/{file_id}")
async def download_file(
    file_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("archive:read")),
):
    file_record = db.query(ArchiveFile).filter(ArchiveFile.id == file_id, ArchiveFile.deleted_at.is_(None)).first()
    if not file_record:
        raise HTTPException(status_code=404, detail="File not found.")

    # Access control
    if file_record.document_revision and file_record.document_revision.document:
        doc = file_record.document_revision.document
        enforce_scope_access(
            db,
            user,
            project_code=doc.project_code,
            discipline_code=doc.discipline_code,
        )

    stored_path = str(file_record.stored_path or "").strip()

    # WebDAV download
    if stored_path.startswith("webdav://"):
        return _stream_from_webdav(db, file_record, stored_path)

    # Local filesystem download
    if not os.path.exists(stored_path):
        raise HTTPException(status_code=404, detail="File not found on disk.")

    return FileResponse(
        path=stored_path,
        filename=file_record.original_name,
        media_type=file_record.mime_type,
    )


@router.post("/files/{file_id}/replace")
async def replace_archive_file(
    file_id: int,
    file: UploadFile = File(...),
    status: str | None = Form(default=None),
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("archive:update")),
):
    replacement = archive_service.replace_archive_file(
        db,
        int(file_id),
        file,
        user,
        status_code=status,
    )
    return {"ok": True, "file": _serialize_archive_file(replacement)}


@router.post("/revisions/{revision_id}/files")
async def add_archive_revision_file(
    revision_id: int,
    file_kind: str = Form("pdf"),
    status: str | None = Form(default=None),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("archive:update")),
):
    added = archive_service.add_revision_file(
        db,
        int(revision_id),
        file,
        user,
        file_kind=file_kind,
        status_code=status,
    )
    return {"ok": True, "file": _serialize_archive_file(added)}


@router.get("/files/{file_id}/public-share")
async def get_archive_file_public_share(
    file_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("archive:read")),
):
    return archive_service.get_archive_file_public_share(db, int(file_id), user)


@router.post("/files/{file_id}/public-share")
async def create_archive_file_public_share(
    file_id: int,
    body: ArchiveFilePublicShareCreateIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("archive:share")),
):
    return archive_service.create_archive_file_public_share(
        db,
        int(file_id),
        user,
        expire_date=body.expire_date,
        password=body.password,
        regenerate=body.regenerate,
    )


@router.delete("/files/{file_id}/public-share")
async def revoke_archive_file_public_share(
    file_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("archive:share")),
):
    return archive_service.revoke_archive_file_public_share(db, int(file_id), user)


@router.get("/files/{file_id}/integrity")
async def get_file_integrity(
    file_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("archive:read")),
):
    file_record = db.query(ArchiveFile).filter(ArchiveFile.id == file_id, ArchiveFile.deleted_at.is_(None)).first()
    if not file_record:
        raise HTTPException(status_code=404, detail="File not found")
    if file_record.document_revision and file_record.document_revision.document:
        doc = file_record.document_revision.document
        enforce_scope_access(
            db,
            user,
            project_code=doc.project_code,
            discipline_code=doc.discipline_code,
        )
    status_map, fallback_status = _archive_openproject_status_map(db, [int(file_record.id or 0)])
    op_payload = _archive_openproject_payload(status_map, fallback_status, int(file_record.id or 0))
    return {
        "ok": True,
        "file_id": file_record.id,
        "sha256": file_record.sha256,
        "declared_mime": file_record.mime_type,
        "detected_mime": file_record.detected_mime,
        "validation_status": file_record.validation_status,
        "storage_backend": file_record.storage_backend,
        "gdrive_file_id": file_record.gdrive_file_id,
        "mirror_provider": getattr(file_record, "mirror_provider", None),
        "mirror_remote_id": getattr(file_record, "mirror_remote_id", None),
        "mirror_remote_url": getattr(file_record, "mirror_remote_url", None),
        "mirror_status": file_record.mirror_status,
        "mirror_updated_at": file_record.mirror_updated_at.isoformat()
        if file_record.mirror_updated_at
        else None,
        **op_payload,
    }


@router.get("/documents/{document_id}")
async def get_document_detail(
    document_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("archive:read")),
):
    payload = archive_service.get_document_detail(db, int(document_id), user)
    document = payload.get("document")
    if not document:
        raise HTTPException(status_code=404, detail="Document not found")

    is_deleted = bool(payload.get("is_deleted"))
    capabilities = dict(payload.get("capabilities") or {})
    if is_deleted:
        capabilities.update(
            {
                "can_edit": False,
                "can_delete": False,
                "can_comment": False,
                "can_manage_relations": False,
                "can_manage_tags": False,
                "can_reclassify": False,
                "can_replace_files": False,
                "can_share_public": False,
            }
        )

    return {
        "ok": True,
        "document": _serialize_document_payload(document),
        "latest_revision": _serialize_revision_payload(payload.get("latest_revision")),
        "latest_files": {
            "preview": _serialize_archive_file((payload.get("latest_files") or {}).get("preview")),
            "latest": _serialize_archive_file((payload.get("latest_files") or {}).get("latest")),
        },
        "preview_meta": payload.get("preview_meta") or {},
        "counts": payload.get("counts") or {},
        "capabilities": capabilities,
        "is_deleted": is_deleted,
        "revisions": payload.get("revisions") or [],
        "comments": payload.get("comments") or [],
        "activities": [_serialize_activity_payload(row) for row in payload.get("activities") or []],
        "relations": {
            "outgoing": [
                _serialize_relation_payload(row, direction="outgoing")
                for row in (payload.get("relations") or {}).get("outgoing", [])
            ],
            "incoming": [
                _serialize_relation_payload(row, direction="incoming")
                for row in (payload.get("relations") or {}).get("incoming", [])
            ],
        },
        "tags": [_serialize_tag_assignment_payload(row) for row in payload.get("tags") or []],
        "transmittals": payload.get("transmittals") or [],
    }


@router.put("/documents/{document_id}")
async def update_document_metadata(
    document_id: int,
    body: DocumentMetadataUpdateIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("documents:update")),
):
    updates = body.model_dump(exclude_none=True)
    updated = archive_service.update_document_metadata(db, int(document_id), updates, user)
    detail = archive_service.get_document_detail(db, int(updated.id or 0), user)
    return {
        "ok": True,
        "document": _serialize_document_payload(updated),
        "capabilities": detail.get("capabilities") or {},
        "is_deleted": bool(updated.deleted_at),
    }


@router.post("/documents/{document_id}/reclassify/preview")
async def preview_document_reclassification(
    document_id: int,
    body: DocumentReclassifyIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("documents:reclassify")),
):
    preview = archive_service.preview_document_reclassification(
        db,
        int(document_id),
        body.model_dump(),
        user,
    )
    return {"ok": True, "preview": preview}


@router.post("/documents/{document_id}/reclassify")
async def reclassify_document(
    document_id: int,
    body: DocumentReclassifyIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("documents:reclassify")),
):
    updated = archive_service.reclassify_document(
        db,
        int(document_id),
        body.model_dump(),
        user,
    )
    detail = archive_service.get_document_detail(db, int(updated.id or 0), user)
    return {
        "ok": True,
        "document": _serialize_document_payload(updated),
        "capabilities": detail.get("capabilities") or {},
        "is_deleted": bool(updated.deleted_at),
    }


@router.delete("/documents/{document_id}")
async def delete_document(
    document_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("documents:delete")),
):
    deleted = archive_service.soft_delete_document(db, int(document_id), user)
    return {
        "ok": True,
        "document_id": int(deleted.id or 0),
        "deleted_at": deleted.deleted_at.isoformat() if deleted.deleted_at else None,
        "deleted_by_id": deleted.deleted_by_id,
    }


@router.get("/documents/{document_id}/preview")
async def stream_document_preview(
    document_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("archive:read")),
):
    payload = archive_service.get_document_detail(db, int(document_id), user)
    preview_file = (payload.get("latest_files") or {}).get("preview")
    if not preview_file:
        raise HTTPException(status_code=404, detail="Preview file not found")
    if preview_file.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Preview file not found")
    file_path = str(preview_file.stored_path or "").strip()
    if file_path.startswith("webdav://"):
        return _stream_from_webdav(db, preview_file, file_path, inline=True)
    if not file_path or not os.path.exists(file_path):
        raise HTTPException(status_code=404, detail="Preview file not found")
    media_type = str(preview_file.mime_type or preview_file.detected_mime or "application/octet-stream")
    return FileResponse(
        path=file_path,
        media_type=media_type,
        headers={
            "Content-Disposition": _content_disposition_header(
                "inline",
                preview_file.original_name or f"document_{document_id}",
            )
        },
    )


@router.get("/documents/{document_id}/activity")
async def list_document_activity(
    document_id: int,
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("archive:read")),
):
    payload = archive_service.list_document_activity(db, int(document_id), user, skip=skip, limit=limit)
    return {
        "ok": True,
        "total": int(payload.get("total") or 0),
        "data": [_serialize_activity_payload(row) for row in payload.get("data") or []],
    }


@router.get("/documents/{document_id}/comments")
async def list_document_comments(
    document_id: int,
    revision_id: Optional[int] = Query(default=None, ge=0),
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("archive:read")),
):
    rows = archive_service.list_document_comments(db, int(document_id), user, revision_id=revision_id)
    return {"ok": True, "items": _build_comment_tree(rows)}


@router.post("/documents/{document_id}/comments")
async def create_document_comment(
    document_id: int,
    body: DocumentCommentCreateIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("documents:comment_create")),
):
    row = archive_service.create_document_comment(
        db,
        int(document_id),
        body=str(body.body or "").strip(),
        user=user,
        parent_id=body.parent_id,
        revision_id=body.revision_id,
    )
    return {"ok": True, "item": _serialize_comment_payload(row)}


@router.get("/documents/{document_id}/comments/print-preview", response_class=HTMLResponse)
async def print_document_comments(
    document_id: int,
    revision_id: Optional[int] = Query(default=None, ge=0),
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("archive:read")),
):
    document = (
        db.query(MdrDocument)
        .options(joinedload(MdrDocument.revisions))
        .filter(MdrDocument.id == int(document_id))
        .first()
    )
    if not document:
        raise HTTPException(status_code=404, detail="Document not found")
    enforce_scope_access(
        db,
        user,
        project_code=document.project_code,
        discipline_code=document.discipline_code,
    )
    rows = archive_service.list_document_comments(db, int(document_id), user, revision_id=revision_id)
    return HTMLResponse(
        _document_comments_print_html(document=document, rows=rows, revision_id=revision_id)
    )


@router.put("/documents/{document_id}/comments/{comment_id}")
async def update_document_comment(
    document_id: int,
    comment_id: int,
    body: DocumentCommentUpdateIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("documents:comment_update")),
):
    row = archive_service.update_document_comment(
        db,
        int(document_id),
        int(comment_id),
        body=str(body.body or "").strip(),
        user=user,
    )
    return {"ok": True, "item": _serialize_comment_payload(row)}


@router.delete("/documents/{document_id}/comments/{comment_id}")
async def delete_document_comment(
    document_id: int,
    comment_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("documents:comment_delete")),
):
    row = archive_service.delete_document_comment(db, int(document_id), int(comment_id), user)
    return {"ok": True, "item": _serialize_comment_payload(row)}


@router.get("/documents/{document_id}/transmittals")
async def list_document_transmittals(
    document_id: int,
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=200),
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("archive:read")),
):
    payload = archive_service.list_document_transmittals(
        db,
        int(document_id),
        user=user,
        skip=skip,
        limit=limit,
    )
    return payload


@router.get("/documents/{document_id}/relations")
async def list_document_relations(
    document_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("archive:read")),
):
    payload = archive_service.list_document_relations(db, int(document_id), user)
    return {
        "ok": True,
        "outgoing": [_serialize_relation_payload(row, direction="outgoing") for row in payload.get("outgoing") or []],
        "incoming": [_serialize_relation_payload(row, direction="incoming") for row in payload.get("incoming") or []],
    }


@router.post("/documents/{document_id}/relations")
async def create_document_relation(
    document_id: int,
    body: DocumentRelationCreateIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("documents:relation_manage")),
):
    row = archive_service.create_document_relation(
        db,
        int(document_id),
        int(body.target_document_id or 0) or None,
        relation_type=str(body.relation_type or "related"),
        notes=body.notes,
        user=user,
        target_entity_type=str(body.target_entity_type or "document"),
        target_entity_id=int(body.target_entity_id or 0) or None,
        target_code=body.target_code,
    )
    return {"ok": True, "relation": _serialize_relation_payload(row, direction="outgoing")}


@router.delete("/documents/{document_id}/relations/{relation_id}")
async def delete_document_relation(
    document_id: int,
    relation_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("documents:relation_manage")),
):
    archive_service.delete_document_relation(db, int(document_id), relation_id, user)
    return {"ok": True, "document_id": int(document_id), "relation_id": str(relation_id)}


@router.get("/tags")
async def list_tags(
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("archive:read")),
):
    del user
    rows = tag_service.list_tags(db, scope=tag_service.TAG_SCOPE_DOCUMENT)
    return {"ok": True, "items": [_serialize_tag_payload(row) for row in rows]}


@router.post("/tags")
async def create_tag(
    body: DocumentTagCreateIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("documents:tag_manage")),
):
    row = tag_service.create_tag(
        db,
        name=body.name,
        color=body.color,
        user=user,
        scope=tag_service.TAG_SCOPE_DOCUMENT,
    )
    return {"ok": True, "tag": _serialize_tag_payload(row)}


@router.get("/documents/{document_id}/tags")
async def list_document_tags(
    document_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("archive:read")),
):
    rows = tag_service.list_document_tags(db, int(document_id), user)
    return {"ok": True, "items": [_serialize_tag_assignment_payload(row) for row in rows]}


@router.post("/documents/{document_id}/tags")
async def assign_document_tag(
    document_id: int,
    body: DocumentTagAssignIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("documents:tag_manage")),
):
    row = tag_service.assign_tag_to_document(
        db,
        int(document_id),
        tag_name=body.tag_name,
        tag_id=body.tag_id,
        color=body.color,
        user=user,
    )
    return {"ok": True, "item": _serialize_tag_assignment_payload(row)}


@router.delete("/documents/{document_id}/tags/{tag_id}")
async def remove_document_tag(
    document_id: int,
    tag_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("documents:tag_manage")),
):
    tag_service.remove_tag_from_document(db, int(document_id), int(tag_id), user)
    return {"ok": True, "document_id": int(document_id), "tag_id": int(tag_id)}


@router.get("/form-data")
def get_archive_form_data(
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("archive:read")),
):
    """??????? ???? ???? ???????????? ???? ?? ? ???"""
    scope_filters = get_user_scope_filters(db, user)
    allowed_projects = set(scope_filters["projects"])
    allowed_disciplines = set(scope_filters["disciplines"])
    projects_restricted = bool(scope_filters.get("projects_restricted"))
    disciplines_restricted = bool(scope_filters.get("disciplines_restricted"))

    data = {
        "projects": [
            {"code": p.code, "name": p.name_e or p.name_p or ""}
            for p in db.query(Project).order_by(Project.code).all()
            if (not projects_restricted) or p.code in allowed_projects
        ],
        "disciplines": [
            {"code": d.code, "name": d.name_e or d.name_p or ""}
            for d in db.query(Discipline).order_by(Discipline.code).all()
            if (not disciplines_restricted) or d.code in allowed_disciplines
        ],
        "mdr_categories": [
            {"code": c.code, "name": c.name_e or c.name_p or ""}
            for c in (
                db.query(MdrCategory)
                .filter(MdrCategory.is_active.is_(True))
                .order_by(MdrCategory.sort_order, MdrCategory.code)
                .all()
            )
        ],
        "phases": [
            {"code": p.ph_code, "name": p.name_e or p.name_p or ""}
            for p in db.query(Phase).order_by(Phase.ph_code).all()
        ],
        "packages": [
            {
                "code": p.package_code,
                "name": p.name_e or p.name_p or "",
                "name_e": p.name_e or p.name_p or "",
                "name_p": p.name_p or p.name_e or "",
                "discipline_code": p.discipline_code,
            }
            for p in db.query(Package).all()
            if (not disciplines_restricted) or p.discipline_code in allowed_disciplines
        ],
        "blocks": [
            {"code": b.code, "name": b.name_e or "", "project_code": b.project_code}
            for b in db.query(Block).all()
            if (not projects_restricted) or b.project_code in allowed_projects
        ],
        "levels": [l.code for l in db.query(Level.code).order_by(Level.code).all()],
        "organizations": [
            _serialize_preparer_org(row)
            for row in (
                db.query(Organization)
                .filter(Organization.is_active == True)
                .filter(Organization.org_type != "system")
                .order_by(Organization.name.asc(), Organization.code.asc())
                .all()
            )
        ],
    }
    return data


@router.get("/next-serial")
def get_next_serial_preview(
    project_code: str,
    mdr_code: str,
    phase: str,
    discipline: str,
    pkg: str,
    block: str,
    level: str,
    subject_e: Optional[str] = None,
    subject_p: Optional[str] = None,
    preparer_org_id: Optional[int] = Query(None),
    preparer_org_code: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("archive:read")),
):
    """?????? ????? ???? ?? ?? ??? ????? ????? ?????"""
    enforce_scope_access(
        db,
        user,
        project_code=project_code,
        discipline_code=discipline,
    )
    _ensure_active_mdr_category(db, mdr_code)
    try:
        resolved_preparer_org_id, resolved_preparer_org_code = _resolve_preparer_org(
            db,
            preparer_org_id=preparer_org_id,
            preparer_org_code=preparer_org_code,
        )
        subject_key = _subject_key_for_coding(subject_e, subject_p)
        if not subject_key:
            subjectless_doc = mdr_service.find_subjectless_document_by_scope(
                db,
                project_code=str(project_code or "").strip().upper(),
                mdr_code=str(mdr_code or "").strip().upper(),
                phase_code=str(phase or "").strip().upper(),
                discipline_code=str(discipline or "").strip().upper(),
                package_code=str(pkg or "").strip().upper(),
                block=str(block or "").strip().upper(),
                level_code=str(level or "").strip().upper(),
                preparer_org_code=resolved_preparer_org_code,
            )
            if subjectless_doc:
                prefix, suffix = docnum_service.build_doc_number_parts(
                    project_code=project_code,
                    mdr_code=mdr_code,
                    phase_code=phase,
                    discipline_code=discipline,
                    pkg_code=pkg,
                    block=block,
                    level=level,
                    preparer_org_code=resolved_preparer_org_code,
                )
                serial = _extract_serial_from_doc_number(subjectless_doc.doc_number, prefix, suffix) or "01"
                return {
                    "serial": serial,
                    "full_doc": subjectless_doc.doc_number,
                    "existing": True,
                    "existing_document_id": subjectless_doc.id,
                    "preparer_org_id": resolved_preparer_org_id,
                    "preparer_org_code": resolved_preparer_org_code,
                }

            doc_num, serial = docnum_service.generate_subjectless_doc_number(
                db,
                project_code=project_code,
                mdr_code=mdr_code,
                phase_code=phase,
                discipline_code=discipline,
                pkg_code=pkg,
                block=block,
                level=level,
                start_serial=1,
                preparer_org_code=resolved_preparer_org_code,
            )
            return {
                "serial": serial,
                "full_doc": doc_num,
                "existing": False,
                "existing_document_id": None,
                "preparer_org_id": resolved_preparer_org_id,
                "preparer_org_code": resolved_preparer_org_code,
            }

        existing_meta_doc = None
        if subject_key:
            existing_meta_doc = mdr_service.find_document_by_metadata_key(
                db,
                project_code=str(project_code or "").strip().upper(),
                mdr_code=str(mdr_code or "").strip().upper(),
                phase_code=str(phase or "").strip().upper(),
                discipline_code=str(discipline or "").strip().upper(),
                package_code=str(pkg or "").strip().upper(),
                block=str(block or "").strip().upper(),
                level_code=str(level or "").strip().upper(),
                subject=subject_key,
                preparer_org_code=resolved_preparer_org_code,
            )
        if existing_meta_doc:
            prefix, suffix = docnum_service.build_doc_number_parts(
                project_code=project_code,
                mdr_code=mdr_code,
                phase_code=phase,
                discipline_code=discipline,
                pkg_code=pkg,
                block=block,
                level=level,
                preparer_org_code=resolved_preparer_org_code,
            )
            serial = _extract_serial_from_doc_number(existing_meta_doc.doc_number, prefix, suffix) or ""
            return {
                "serial": serial,
                "full_doc": existing_meta_doc.doc_number,
                "existing": True,
                "existing_document_id": existing_meta_doc.id,
                "preparer_org_id": resolved_preparer_org_id,
                "preparer_org_code": resolved_preparer_org_code,
            }

        doc_num, serial = docnum_service.generate_next_doc_number(
            db,
            project_code=project_code,
            mdr_code=mdr_code,
            phase_code=phase,
            discipline_code=discipline,
            pkg_code=pkg,
            block=block,
            level=level,
            subject_p=subject_key,
            preparer_org_code=resolved_preparer_org_code,
        )
        return {
            "serial": serial,
            "full_doc": doc_num,
            "existing": False,
            "existing_document_id": None,
            "preparer_org_id": resolved_preparer_org_id,
            "preparer_org_code": resolved_preparer_org_code,
        }
    except HTTPException:
        raise
    except Exception as e:
        print(f"Serial Error: {e}")
        return {"serial": "01", "full_doc": "", "existing": False, "existing_document_id": None}
