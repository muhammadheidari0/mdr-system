from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path

from fastapi import HTTPException, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from sqlalchemy.orm import Session, joinedload

from app.db.models import PermitQcPermit, PermitQcPermitAttachment
from app.services.folder_service import safe_name
from app.services.nextcloud_adapter import NextcloudAdapter
from app.services.storage import StorageManager
from app.services.storage_policy import get_storage_integrations
from app.services.storage_sync import resolve_nextcloud_runtime


def _lower(value: object) -> str:
    return str(value or "").strip().lower()


def _norm(value: object) -> str:
    return str(value or "").strip()


def permit_attachment_dir(db: Session, permit: PermitQcPermit) -> Path:
    storage_manager = StorageManager(db)
    base = storage_manager.get_correspondence_base_path()
    permit_code = safe_name(permit.permit_no or f"permit-{permit.id}")
    project_code = safe_name(permit.project_code or "project")
    path = base / "permit_qc" / project_code / permit_code / "attachments"
    if not storage_manager._is_webdav_primary_mode():
        path.mkdir(parents=True, exist_ok=True)
    return path


def create_attachment_from_upload(
    db: Session,
    *,
    permit: PermitQcPermit,
    file: UploadFile,
    file_kind: str | None,
    uploaded_by_id: int | None,
) -> PermitQcPermitAttachment:
    if not file or not file.filename:
        raise HTTPException(status_code=400, detail="file is required")

    now = datetime.utcnow()
    original_name = safe_name(file.filename)
    unique_name = safe_name(f"{now.strftime('%Y%m%d%H%M%S%f')}_{original_name}")
    storage_manager = StorageManager(db)
    normalized_kind = _lower(file_kind) or "attachment"

    if storage_manager._is_webdav_primary_mode():
        integrations = get_storage_integrations(db)
        runtime = resolve_nextcloud_runtime(integrations)
        root_path = str(runtime.get("root_path") or "")
        corr_base = storage_manager.get_correspondence_webdav_base()
        permit_code = safe_name(permit.permit_no or f"permit-{permit.id}")
        project_code = safe_name(permit.project_code or "project")
        absolute_path = f"{corr_base}/permit_qc/{project_code}/{permit_code}/attachments/{unique_name}"
        relative_path = StorageManager.relativize_webdav_path(absolute_path, root_path)
        saved = storage_manager.save_upload_to_webdav(
            file=file,
            remote_relative_path=relative_path,
            file_kind=normalized_kind,
        )
        stored_path = saved.stored_path
    else:
        folder = permit_attachment_dir(db, permit)
        saved = storage_manager.save_upload_secure(
            file=file,
            destination_folder=str(folder),
            new_name=unique_name,
            file_kind=normalized_kind,
        )
        stored_path = str(Path(saved.stored_path))

    attachment = PermitQcPermitAttachment(
        permit_id=int(permit.id),
        file_name=original_name,
        stored_path=stored_path,
        file_kind=normalized_kind,
        mime_type=saved.declared_mime or _norm(file.content_type) or None,
        detected_mime=saved.detected_mime,
        validation_status=saved.validation_status,
        sha256=saved.sha256,
        size_bytes=saved.size_bytes,
        storage_backend=storage_manager.resolve_storage_backend_for_path(saved.stored_path),
        uploaded_by_id=uploaded_by_id,
        uploaded_at=datetime.utcnow(),
    )
    db.add(attachment)
    db.flush()
    return attachment


def upload_permit_attachment(
    db: Session,
    *,
    permit: PermitQcPermit,
    file: UploadFile,
    file_kind: str | None,
    note: str | None,
    uploaded_by_id: int | None,
) -> PermitQcPermitAttachment:
    attachment = create_attachment_from_upload(
        db,
        permit=permit,
        file=file,
        file_kind=file_kind,
        uploaded_by_id=uploaded_by_id,
    )
    from app.services.permit_qc.permit_workflow_service import record_event

    record_event(
        db,
        permit_id=int(permit.id),
        event_type="ATTACHMENT_UPLOAD",
        created_by_id=uploaded_by_id,
        from_status_code=permit.status_code,
        to_status_code=permit.status_code,
        note=note,
        payload={
            "attachment_id": int(attachment.id),
            "file_name": attachment.file_name,
        },
    )
    db.commit()
    db.refresh(attachment)
    return attachment


def list_attachments(db: Session, *, permit_id: int) -> list[PermitQcPermitAttachment]:
    return (
        db.query(PermitQcPermitAttachment)
        .options(joinedload(PermitQcPermitAttachment.uploaded_by))
        .filter(PermitQcPermitAttachment.permit_id == int(permit_id))
        .order_by(PermitQcPermitAttachment.uploaded_at.desc(), PermitQcPermitAttachment.id.desc())
        .all()
    )


def get_attachment_or_404(db: Session, attachment_id: int) -> PermitQcPermitAttachment:
    row = (
        db.query(PermitQcPermitAttachment)
        .filter(PermitQcPermitAttachment.id == int(attachment_id))
        .first()
    )
    if not row:
        raise HTTPException(status_code=404, detail="Attachment not found")
    return row


def get_permit_attachment_or_404(
    db: Session,
    *,
    permit_id: int,
    attachment_id: int,
) -> PermitQcPermitAttachment:
    row = (
        db.query(PermitQcPermitAttachment)
        .filter(
            PermitQcPermitAttachment.id == int(attachment_id),
            PermitQcPermitAttachment.permit_id == int(permit_id),
        )
        .first()
    )
    if not row:
        raise HTTPException(status_code=404, detail="Attachment not found for this permit")
    return row


def download_attachment_response(db: Session, row: PermitQcPermitAttachment) -> FileResponse | StreamingResponse:
    if str(row.stored_path or "").strip().startswith("webdav://"):
        return download_webdav_attachment(db, row)
    file_path = Path(row.stored_path)
    if not file_path.exists():
        raise HTTPException(status_code=404, detail="Attachment file not found")
    return FileResponse(path=str(file_path), filename=row.file_name, media_type=row.mime_type)


def mark_attachment_deleted(db: Session, row: PermitQcPermitAttachment) -> str:
    stored_path = str(row.stored_path or "")
    db.delete(row)
    return stored_path


def delete_permit_attachment(
    db: Session,
    *,
    permit: PermitQcPermit,
    attachment_id: int,
    deleted_by_id: int | None,
) -> None:
    row = get_permit_attachment_or_404(db, permit_id=int(permit.id), attachment_id=attachment_id)
    stored_path = mark_attachment_deleted(db, row)
    from app.services.permit_qc.permit_workflow_service import record_event

    record_event(
        db,
        permit_id=int(permit.id),
        event_type="ATTACHMENT_DELETE",
        created_by_id=deleted_by_id,
        from_status_code=permit.status_code,
        to_status_code=permit.status_code,
        payload={"attachment_id": int(attachment_id)},
    )
    db.commit()
    delete_stored_attachment_file(db, stored_path)


def nextcloud_adapter_for_webdav(db: Session) -> NextcloudAdapter:
    integrations = get_storage_integrations(db)
    runtime = resolve_nextcloud_runtime(integrations)
    if not runtime.get("enabled") or runtime.get("mode") != "webdav":
        raise HTTPException(status_code=503, detail="WebDAV storage not configured.")
    return NextcloudAdapter(
        base_url=str(runtime.get("base_url") or ""),
        username=str(runtime.get("username") or ""),
        app_password=str(runtime.get("app_password") or ""),
        root_path=str(runtime.get("root_path") or ""),
        connect_timeout=float(runtime.get("connect_timeout") or 5),
        read_timeout=float(runtime.get("read_timeout") or 10),
        tls_verify=bool(runtime.get("tls_verify")),
    )


def download_webdav_attachment(db: Session, row: PermitQcPermitAttachment) -> StreamingResponse:
    stored_path = str(row.stored_path or "").strip()
    remote_path = stored_path.replace("webdav://", "", 1)
    adapter = nextcloud_adapter_for_webdav(db)
    if not adapter.file_exists(remote_path):
        raise HTTPException(status_code=404, detail="Attachment file not found")
    filename = safe_name(row.file_name or f"attachment-{row.id}") or f"attachment-{row.id}"
    media_type = str(row.mime_type or row.detected_mime or "").strip() or "application/octet-stream"
    return StreamingResponse(
        adapter.download_file_stream(remote_path),
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def delete_stored_attachment_file(db: Session, stored_path: str) -> None:
    raw_path = str(stored_path or "").strip()
    if not raw_path:
        return
    if raw_path.startswith("webdav://"):
        try:
            adapter = nextcloud_adapter_for_webdav(db)
            adapter.delete_file(raw_path.replace("webdav://", "", 1))
        except Exception:
            pass
        return

    file_path = Path(raw_path)
    try:
        if file_path.exists():
            os.remove(file_path)
    except Exception:
        pass
