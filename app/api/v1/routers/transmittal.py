from datetime import date, datetime
from html import escape as html_escape
import os
from pathlib import Path
import re
import tempfile
from types import SimpleNamespace
from typing import Any, Dict, List, Optional
import zipfile

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, or_
from sqlalchemy.orm import Session, aliased, selectinload

from app.api.dependencies import (
    User,
    apply_scope_query_filters,
    enforce_scope_access,
    get_db,
    require_permission,
)
from app.db.models import (
    ArchiveFile,
    ArchiveFilePublicShare,
    Correspondence,
    CorrespondenceExternalRelation,
    DocumentRevision,
    MdrDocument,
    Transmittal,
    TransmittalDoc,
)
from app.services.document_activity_service import log_document_activity
from app.services.archive_service import create_archive_file_public_share, public_share_support_payload
from app.services.folder_service import safe_name
from app.services.nextcloud_adapter import NextcloudAdapter
from app.services.pdf_service import generate_transmittal_pdf
from app.services.storage import StorageManager
from app.services.storage_policy import get_storage_integrations
from app.services.storage_sync import resolve_nextcloud_runtime
from app.services.transmittal_options import (
    transmittal_options_payload,
    transmittal_party_label,
)
from app.services.transmittal_query_service import (
    list_transmittals as list_transmittals_payload,
    transmittal_stats_summary,
)

router = APIRouter(prefix="/transmittal", tags=["Transmittal"])
STATE_DRAFT = "draft"
STATE_ISSUED = "issued"
STATE_VOID = "void"
EDITABLE_STATES = {STATE_DRAFT}
VOIDABLE_STATES = {STATE_DRAFT, STATE_ISSUED}
ZIP_CHUNK_SIZE = 1024 * 1024
SIGNED_FILE_ALLOWED_EXTENSIONS = {".pdf", ".png", ".jpg", ".jpeg"}
SIGNED_FILE_ALLOWED_MIMES = {"application/pdf", "application/x-pdf", "image/png", "image/jpeg"}


class TransmittalDocItem(BaseModel):
    document_code: str
    revision: str
    status: str
    file_kind: str = "pdf"
    electronic_copy: bool = True
    hard_copy: bool = False
    document_title: Optional[str] = None
    remarks: Optional[str] = None
    file_label: Optional[str] = None
    file_options: List[Dict[str, object]] = Field(default_factory=list)


class TransmittalCreate(BaseModel):
    project_code: str
    sender: str
    receiver: str
    direction: Optional[str] = None
    subject: Optional[str] = None
    location_zone: Optional[str] = None
    notes: Optional[str] = None
    documents: List[TransmittalDocItem]
    issue_now: bool = False


class TransmittalResponse(BaseModel):
    id: str
    transmittal_no: str
    subject: str
    created_at: datetime
    doc_count: int
    status: str
    direction: Optional[str] = None
    direction_label: Optional[str] = None
    sender_label: Optional[str] = None
    receiver_label: Optional[str] = None
    location_zone: Optional[str] = None
    void_reason: Optional[str] = None
    voided_by: Optional[str] = None
    voided_at: Optional[str] = None


class TransmittalDetailResponse(BaseModel):
    id: str
    transmittal_no: str
    project_code: str
    sender: str
    receiver: str
    direction: Optional[str] = None
    direction_label: Optional[str] = None
    sender_label: Optional[str] = None
    receiver_label: Optional[str] = None
    subject: str
    location_zone: Optional[str] = None
    created_at: datetime
    status: str
    void_reason: Optional[str] = None
    voided_by: Optional[str] = None
    voided_at: Optional[str] = None
    signed_file: Optional[Dict[str, Any]] = None
    documents: List[TransmittalDocItem]
    correspondence_relations: List[Dict[str, object]] = Field(default_factory=list)


class EligibleDocumentResponse(BaseModel):
    doc_number: str
    doc_title: str
    project_code: str
    discipline_code: Optional[str] = None
    revision: str
    status: str
    default_file_kind: str = "pdf"
    file_options: List[Dict[str, object]] = Field(default_factory=list)


class TransmittalVoidIn(BaseModel):
    reason: str = Field(..., min_length=1)


def _generate_transmittal_id(db: Session, project: str, sender: str, receiver: str) -> str:
    """
    Format: {PROJECT}-T-{SENDER}-{RECEIVER}-{YYMM}{SERIAL}
    Example: T202-T-O-C-2402001
    """
    prefix = f"{project}-T-{sender}-{receiver}-{datetime.now().strftime('%y%m')}"
    existing_ids = [
        str(row[0] or "")
        for row in (
            db.query(Transmittal.id)
            .filter(Transmittal.id.like(f"{prefix}%"))
            .order_by(Transmittal.id.desc())
            .all()
        )
    ]
    serials = []
    for existing_id in existing_ids:
        suffix = existing_id[len(prefix) :]
        if suffix.isdigit():
            serials.append(int(suffix))
    if serials:
        new_serial = max(serials) + 1
    else:
        new_serial = 1

    return f"{prefix}{new_serial:03d}"


def _display_subject(transmittal: Transmittal) -> str:
    if transmittal.docs:
        first_title = transmittal.docs[0].document_title
        if first_title:
            return first_title
    return f"{transmittal.sender} -> {transmittal.receiver}"


def _transmittal_sender_label(db: Session, code: Any) -> str:
    normalized = _normalize_code(code)
    if not normalized:
        return "-"
    label = transmittal_party_label(db, "recipient_options", normalized)
    if label != normalized:
        return label
    if normalized in {"I", "O"}:
        return transmittal_party_label(db, "direction_options", normalized)
    return label


def _transmittal_direction_label(db: Session, code: Any) -> str:
    return transmittal_party_label(db, "direction_options", _normalize_code(code, "O"))


def _transmittal_party_labels(db: Session, transmittal: Transmittal) -> Dict[str, str]:
    return {
        "sender_label": _transmittal_sender_label(db, transmittal.sender),
        "receiver_label": transmittal_party_label(db, "recipient_options", transmittal.receiver),
        "direction_label": _transmittal_direction_label(db, getattr(transmittal, "direction", None)),
    }


def _display_subject_with_labels(db: Session, transmittal: Transmittal) -> str:
    if transmittal.docs:
        first_title = transmittal.docs[0].document_title
        if first_title:
            return first_title
    labels = _transmittal_party_labels(db, transmittal)
    return f"{labels['sender_label']} -> {labels['receiver_label']}"


def _status_label(value: Any) -> str:
    key = str(value or "").strip().lower()
    return {
        STATE_DRAFT: "پیش‌نویس",
        STATE_ISSUED: "صادر شده",
        STATE_VOID: "باطل",
    }.get(key, str(value or "-").strip() or "-")


def _gregorian_to_jalali(g_year: int, g_month: int, g_day: int) -> tuple[int, int, int]:
    g_days_in_month = [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
    j_days_in_month = [31, 31, 31, 31, 31, 31, 30, 30, 30, 30, 30, 29]
    gy = g_year - 1600
    gm = g_month - 1
    gd = g_day - 1
    g_day_no = 365 * gy + (gy + 3) // 4 - (gy + 99) // 100 + (gy + 399) // 400
    for idx in range(gm):
        g_day_no += g_days_in_month[idx]
    if gm > 1 and ((gy + 1600) % 4 == 0 and ((gy + 1600) % 100 != 0 or (gy + 1600) % 400 == 0)):
        g_day_no += 1
    g_day_no += gd
    j_day_no = g_day_no - 79
    j_np = j_day_no // 12053
    j_day_no %= 12053
    jy = 979 + 33 * j_np + 4 * (j_day_no // 1461)
    j_day_no %= 1461
    if j_day_no >= 366:
        jy += (j_day_no - 1) // 365
        j_day_no = (j_day_no - 1) % 365
    jm = 0
    while jm < 11 and j_day_no >= j_days_in_month[jm]:
        j_day_no -= j_days_in_month[jm]
        jm += 1
    return jy, jm + 1, j_day_no + 1


def _format_jalali_date(value: Any) -> str:
    if value is None:
        return "-"
    parsed: date | datetime | None = None
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, date):
        parsed = value
    else:
        text = str(value or "").strip()
        if not text:
            return "-"
        try:
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except Exception:
            return text.split("T", 1)[0] or "-"
    jy, jm, jd = _gregorian_to_jalali(parsed.year, parsed.month, parsed.day)
    return f"{jy:04d}/{jm:02d}/{jd:02d}"


def _safe_text(value: Any, fallback: str = "-") -> str:
    text = str(value if value is not None else "").strip()
    return text or fallback


def _optional_text(value: Any, max_length: int = 255) -> Optional[str]:
    text = str(value if value is not None else "").strip()
    if not text:
        return None
    return text[:max_length]


def _uniq_join(values: List[Any]) -> str:
    seen: list[str] = []
    for value in values:
        text = _safe_text(value, "")
        if text and text not in seen:
            seen.append(text)
    return "، ".join(seen) if seen else "-"


def _normalize_transmittal_file_kind(value: Any) -> str:
    raw = str(value or "").strip().lower()
    if raw in {"native", "dwg", "dxf", "editable", "cad"}:
        return "native"
    return "pdf"


def _transmittal_file_label(value: Any) -> str:
    return "Native" if _normalize_transmittal_file_kind(value) == "native" else "PDF"


def _archive_file_kind(row: ArchiveFile) -> str:
    raw = str(row.file_kind or "").strip().lower()
    name = str(row.original_name or "").strip().lower()
    mime = str(row.mime_type or row.detected_mime or "").strip().lower()
    if raw in {"native", "dwg", "dxf", "editable", "cad"}:
        return "native"
    if name.endswith((".dwg", ".dxf")):
        return "native"
    if raw == "pdf" or mime in {"application/pdf", "application/x-pdf"} or name.endswith(".pdf"):
        return "pdf"
    return "pdf"


def _latest_revision(document: MdrDocument) -> Optional[DocumentRevision]:
    revisions = list(document.revisions or [])
    if not revisions:
        return None
    return sorted(
        revisions,
        key=lambda row: (row.created_at or datetime.min, int(row.id or 0)),
        reverse=True,
    )[0]


def _document_revision_by_code(document: MdrDocument, revision_code: Any) -> Optional[DocumentRevision]:
    revision = str(revision_code or "").strip()
    if revision:
        for row in document.revisions or []:
            if str(row.revision or "").strip() == revision:
                return row
    return _latest_revision(document)


def _revision_file_options(revision: Optional[DocumentRevision]) -> List[Dict[str, object]]:
    if revision is None:
        return []

    options: dict[str, Dict[str, object]] = {}
    for row in revision.archive_files or []:
        if getattr(row, "deleted_at", None) is not None:
            continue
        kind = _archive_file_kind(row)
        if kind not in options:
            options[kind] = {
                "value": kind,
                "label": _transmittal_file_label(kind),
                "file_id": int(row.id or 0),
                "file_name": row.original_name,
            }

    if "pdf" not in options:
        legacy_name = str(revision.file_name or revision.file_path or "").strip()
        if legacy_name.lower().endswith(".pdf"):
            options["pdf"] = {
                "value": "pdf",
                "label": _transmittal_file_label("pdf"),
                "file_id": None,
                "file_name": revision.file_name,
            }

    ordered: List[Dict[str, object]] = []
    for kind in ("pdf", "native"):
        if kind in options:
            ordered.append(options[kind])
    return ordered


def _default_file_kind(options: List[Dict[str, object]], fallback: Any = "pdf") -> str:
    values = {str(option.get("value") or "").strip().lower() for option in options}
    if "pdf" in values:
        return "pdf"
    if "native" in values:
        return "native"
    return _normalize_transmittal_file_kind(fallback)


def _copy_format_label(doc: TransmittalDoc) -> str:
    electronic = bool(doc.electronic_copy)
    hard = bool(doc.hard_copy)
    file_label = _transmittal_file_label(getattr(doc, "file_kind", "pdf"))
    if electronic and hard:
        return f"{file_label} / کاغذی"
    if electronic:
        return file_label
    if hard:
        return "کاغذی"
    return "-"


def _purpose_flags(docs: List[TransmittalDoc]) -> Dict[str, bool]:
    statuses = {str(doc.status or "").strip().upper() for doc in docs}
    return {
        "approval": any(item in statuses for item in {"IFA", "AFC", "APPROVAL"}),
        "review": any(item in statuses for item in {"IFR", "REVIEW"}),
        "info": any(item in statuses for item in {"IFI", "INFO", "INFORMATION"}),
        "execution": any(item in statuses for item in {"IFC", "AFC", "EXECUTION"}),
        "archive": False,
    }


def _checkbox_html(checked: bool) -> str:
    return '<span class="check is-checked"></span>' if checked else '<span class="check"></span>'


def _active_file_public_share_url(
    db: Session,
    document: Optional[MdrDocument],
    transmittal_doc: TransmittalDoc,
) -> Optional[str]:
    if document is None:
        return None
    if not bool(transmittal_doc.electronic_copy):
        return None
    file_record = _transmittal_doc_archive_file(db, document, transmittal_doc)
    return _active_public_share_url_for_file(db, file_record)


def _active_public_share_url_for_file(db: Session, file_record: Optional[ArchiveFile]) -> Optional[str]:
    file_id = int(getattr(file_record, "id", 0) or 0)
    if file_id <= 0:
        return None
    row = (
        db.query(ArchiveFilePublicShare)
        .filter(
            ArchiveFilePublicShare.file_id == file_id,
            ArchiveFilePublicShare.provider == "nextcloud",
            ArchiveFilePublicShare.revoked_at.is_(None),
            or_(ArchiveFilePublicShare.expires_at.is_(None), ArchiveFilePublicShare.expires_at > datetime.utcnow()),
        )
        .order_by(ArchiveFilePublicShare.created_at.desc(), ArchiveFilePublicShare.id.desc())
        .first()
    )
    return str(row.share_url or "").strip() if row is not None else None


_PUBLIC_SHARE_UNAVAILABLE_LABELS = {
    "not_nextcloud": "فایل روی Nextcloud/WebDAV نیست",
    "mirror_not_ready": "Mirror Nextcloud آماده نیست",
    "missing_remote_path": "مسیر Nextcloud فایل ثبت نشده",
}


def _public_share_unavailable_reason(
    db: Session,
    document: Optional[MdrDocument],
    transmittal_doc: TransmittalDoc,
) -> Optional[str]:
    if not bool(getattr(transmittal_doc, "electronic_copy", False)):
        return None
    if _active_file_public_share_url(db, document, transmittal_doc):
        return None
    file_label = _transmittal_file_label(getattr(transmittal_doc, "file_kind", "pdf"))
    if document is None:
        return "مدرک در آرشیو پیدا نشد"
    file_record = _transmittal_doc_archive_file(db, document, transmittal_doc)
    if file_record is None:
        return f"فایل {file_label} برای این ریویژن ثبت نشده"
    file_id = int(getattr(file_record, "id", 0) or 0)
    if file_id <= 0:
        return "فایل در جدول فایل‌های آرشیو ثبت نشده"
    support = public_share_support_payload(file_record)
    if not bool(support.get("public_share_supported")):
        status = str(support.get("public_share_status") or "missing_remote_path")
        return _PUBLIC_SHARE_UNAVAILABLE_LABELS.get(status, "فایل برای لینک عمومی آماده نیست")
    return "ساخت لینک عمومی Nextcloud ناموفق بود"


def _ensure_file_public_share_url(
    db: Session,
    user: User,
    document: Optional[MdrDocument],
    transmittal_doc: TransmittalDoc,
) -> Optional[str]:
    if document is None or not bool(getattr(transmittal_doc, "electronic_copy", False)):
        return None
    file_record = _transmittal_doc_archive_file(db, document, transmittal_doc)
    active_url = _active_public_share_url_for_file(db, file_record)
    if active_url:
        return active_url
    file_id = int(getattr(file_record, "id", 0) or 0)
    if file_id <= 0:
        return None
    try:
        payload = create_archive_file_public_share(db, file_id, user)
    except Exception:
        db.rollback()
        return None
    public_share = payload.get("public_share") if isinstance(payload, dict) else None
    if isinstance(public_share, dict):
        created_url = str(public_share.get("url") or "").strip()
        if created_url:
            return created_url
    return _active_public_share_url_for_file(db, file_record)


def _ensure_transmittal_e_copy_public_shares(db: Session, user: User, tr: Transmittal) -> None:
    doc_codes = [str(doc.document_code or "").strip() for doc in tr.docs if str(doc.document_code or "").strip()]
    if not doc_codes:
        return
    try:
        mdr_rows = {
            row.doc_number: row
            for row in db.query(MdrDocument).filter(MdrDocument.doc_number.in_(sorted(set(doc_codes)))).all()
        }
    except Exception:
        db.rollback()
        return
    for doc in list(tr.docs):
        try:
            _ensure_file_public_share_url(db, user, mdr_rows.get(str(doc.document_code or "").strip()), doc)
        except Exception:
            db.rollback()


def _download_link_html(url: Optional[str]) -> str:
    if not url:
        return "-"
    escaped_url = html_escape(url, quote=True)
    return f'<a class="download-link" href="{escaped_url}" target="_blank" rel="noopener noreferrer">دانلود</a>'


def _download_unavailable_html(reason: Optional[str]) -> str:
    if not reason:
        return "-"
    escaped_reason = html_escape(reason, quote=True)
    return f'<span class="download-unavailable" title="{escaped_reason}">لینک ندارد</span>'


def _receive_cell_html(
    transmittal_doc: TransmittalDoc,
    public_share_url: Optional[str],
    public_share_issue: Optional[str],
) -> str:
    if public_share_url:
        return _download_link_html(public_share_url)
    if bool(getattr(transmittal_doc, "electronic_copy", False)):
        reason = str(public_share_issue or "E-Copy ثبت شده اما لینک عمومی Nextcloud ساخته نشده است.").strip()
        escaped_reason = html_escape(reason, quote=True)
        return f'<span class="receive-chip is-ecopy" title="{escaped_reason}">E-Copy</span>'
    if bool(getattr(transmittal_doc, "hard_copy", False)):
        return '<span class="receive-chip is-hard">کاغذی</span>'
    return "-"


def _zip_safe_segment(value: Any, fallback: str) -> str:
    text = str(value if value is not None else "").strip() or fallback
    text = text.replace("\\", "_").replace("/", "_")
    text = re.sub(r'[<>:"|?*\x00-\x1f]+', "_", text)
    text = re.sub(r"\s+", " ", text).strip(" .")
    return text or fallback


def _unique_zip_name(used_names: set[str], name: str) -> str:
    normalized = name.strip("/")
    if normalized not in used_names:
        used_names.add(normalized)
        return normalized
    base, ext = os.path.splitext(normalized)
    counter = 2
    while True:
        candidate = f"{base}__{counter}{ext}"
        if candidate not in used_names:
            used_names.add(candidate)
            return candidate
        counter += 1


def _normalize_signed_file_mime(value: Any) -> str:
    return str(value or "").split(";", 1)[0].strip().lower()


def _signed_file_record(tr: Transmittal) -> Optional[SimpleNamespace]:
    stored_path = str(getattr(tr, "signed_file_path", None) or "").strip()
    if not stored_path:
        return None
    return SimpleNamespace(
        original_name=getattr(tr, "signed_file_name", None) or f"Signed_Transmittal_{tr.id}.pdf",
        stored_path=stored_path,
        mime_type=getattr(tr, "signed_file_mime_type", None),
        detected_mime=getattr(tr, "signed_file_detected_mime", None),
        size_bytes=getattr(tr, "signed_file_size_bytes", None),
        sha256=getattr(tr, "signed_file_sha256", None),
        uploaded_at=getattr(tr, "signed_file_uploaded_at", None),
    )


def _serialize_signed_file(tr: Transmittal) -> Optional[Dict[str, Any]]:
    record = _signed_file_record(tr)
    if record is None:
        return None
    uploaded_at = getattr(tr, "signed_file_uploaded_at", None)
    return {
        "file_name": getattr(tr, "signed_file_name", None),
        "mime_type": getattr(tr, "signed_file_mime_type", None),
        "detected_mime": getattr(tr, "signed_file_detected_mime", None),
        "sha256": getattr(tr, "signed_file_sha256", None),
        "size_bytes": getattr(tr, "signed_file_size_bytes", None),
        "uploaded_by_id": getattr(tr, "signed_file_uploaded_by_id", None),
        "uploaded_by_name": getattr(tr, "signed_file_uploaded_by_name", None),
        "uploaded_at": uploaded_at.isoformat() if uploaded_at else None,
        "download_url": f"/api/v1/transmittal/item/{tr.id}/signed-file/download",
        "preview_url": f"/api/v1/transmittal/item/{tr.id}/signed-file/preview",
    }


def _signed_file_preview_media_type(tr: Transmittal) -> Optional[str]:
    for raw in (getattr(tr, "signed_file_detected_mime", None), getattr(tr, "signed_file_mime_type", None)):
        mime = _normalize_signed_file_mime(raw)
        if mime in {"application/pdf", "application/x-pdf"}:
            return "application/pdf"
        if mime in {"image/png", "image/jpeg"}:
            return mime
    file_name = str(getattr(tr, "signed_file_name", None) or "").strip().lower()
    if file_name.endswith(".pdf"):
        return "application/pdf"
    if file_name.endswith(".png"):
        return "image/png"
    if file_name.endswith((".jpg", ".jpeg")):
        return "image/jpeg"
    return None


def _validate_signed_file_type(file_name: str, detected_mime: Any, declared_mime: Any) -> None:
    extension = Path(file_name).suffix.lower()
    if extension not in SIGNED_FILE_ALLOWED_EXTENSIONS:
        raise HTTPException(status_code=415, detail="Signed transmittal file must be PDF, PNG, JPG, or JPEG.")
    detected = _normalize_signed_file_mime(detected_mime)
    declared = _normalize_signed_file_mime(declared_mime)
    if detected and detected not in SIGNED_FILE_ALLOWED_MIMES:
        raise HTTPException(status_code=415, detail="Signed transmittal file must be PDF or image.")
    if not detected and declared and declared not in SIGNED_FILE_ALLOWED_MIMES:
        raise HTTPException(status_code=415, detail="Signed transmittal file must be PDF or image.")


def _signed_file_storage_dir(db: Session, tr: Transmittal) -> Path:
    storage_manager = StorageManager(db)
    path = storage_manager.get_mdr_base_path() / "transmittals" / safe_name(tr.id) / "Signed"
    if not storage_manager._is_webdav_primary_mode():
        path.mkdir(parents=True, exist_ok=True)
    return path


def _delete_stored_signed_file(db: Session, stored_path: str) -> None:
    raw_path = str(stored_path or "").strip()
    if not raw_path:
        return
    if raw_path.startswith("webdav://"):
        try:
            adapter = _package_nextcloud_adapter(db, {})
            adapter.delete_file(raw_path.replace("webdav://", "", 1))
        except Exception:
            pass
        return

    local_path = Path(_package_local_path(raw_path))
    try:
        if local_path.exists():
            os.remove(local_path)
    except Exception:
        pass


def _serve_signed_file(
    db: Session,
    tr: Transmittal,
    *,
    content_disposition_type: str = "attachment",
    media_type_override: Optional[str] = None,
):
    record = _signed_file_record(tr)
    if record is None:
        raise HTTPException(status_code=404, detail="Signed transmittal file not found")
    stored_path = str(record.stored_path or "").strip()
    filename = safe_name(record.original_name or f"Signed_Transmittal_{tr.id}") or f"Signed_Transmittal_{tr.id}"
    media_type = media_type_override or _normalize_signed_file_mime(record.detected_mime or record.mime_type) or "application/octet-stream"

    if stored_path.startswith("webdav://"):
        remote_path = stored_path.replace("webdav://", "", 1)
        adapter = _package_nextcloud_adapter(db, {})
        if not adapter.file_exists(remote_path):
            raise HTTPException(status_code=404, detail="Signed transmittal file not found")
        return StreamingResponse(
            adapter.download_file_stream(remote_path),
            media_type=media_type,
            headers={"Content-Disposition": f'{content_disposition_type}; filename="{filename}"'},
        )

    local_path = Path(_package_local_path(stored_path))
    if not local_path.exists():
        raise HTTPException(status_code=404, detail="Signed transmittal file not found")
    return FileResponse(
        path=str(local_path),
        filename=filename,
        media_type=media_type,
        content_disposition_type=content_disposition_type,
    )


def _package_local_path(stored_path: str) -> str:
    if stored_path.startswith("local://"):
        return stored_path.replace("local://", "", 1)
    return stored_path


def _package_nextcloud_adapter(db: Session, cache: dict[str, Any]) -> NextcloudAdapter:
    adapter = cache.get("nextcloud_adapter")
    if isinstance(adapter, NextcloudAdapter):
        return adapter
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
        read_timeout=float(runtime.get("read_timeout") or 60),
        tls_verify=bool(runtime.get("tls_verify")),
    )
    cache["nextcloud_adapter"] = adapter
    return adapter


def _package_archive_file_exists(db: Session, file_record: ArchiveFile, cache: dict[str, Any]) -> bool:
    stored_path = str(file_record.stored_path or "").strip()
    if not stored_path:
        return False
    if stored_path.startswith("webdav://"):
        adapter = _package_nextcloud_adapter(db, cache)
        return bool(adapter.file_exists(stored_path.replace("webdav://", "", 1)))
    return os.path.exists(_package_local_path(stored_path))


def _write_archive_file_to_zip(
    db: Session,
    zip_handle: zipfile.ZipFile,
    file_record: ArchiveFile,
    zip_name: str,
    cache: dict[str, Any],
) -> None:
    stored_path = str(file_record.stored_path or "").strip()
    if stored_path.startswith("webdav://"):
        adapter = _package_nextcloud_adapter(db, cache)
        remote_path = stored_path.replace("webdav://", "", 1)
        with zip_handle.open(zip_name, "w") as target:
            for chunk in adapter.download_file_stream(remote_path):
                if chunk:
                    target.write(chunk)
        return

    local_path = _package_local_path(stored_path)
    with open(local_path, "rb") as source, zip_handle.open(zip_name, "w") as target:
        while True:
            chunk = source.read(ZIP_CHUNK_SIZE)
            if not chunk:
                break
            target.write(chunk)


def _transmittal_doc_archive_file(
    db: Session,
    document: Optional[MdrDocument],
    transmittal_doc: TransmittalDoc,
) -> Optional[ArchiveFile]:
    if document is None:
        return None
    selected_kind = _normalize_transmittal_file_kind(getattr(transmittal_doc, "file_kind", "pdf"))
    revision_code = _safe_text(getattr(transmittal_doc, "revision", None), "").strip()
    rows = (
        db.query(ArchiveFile, DocumentRevision)
        .join(DocumentRevision, ArchiveFile.revision_id == DocumentRevision.id)
        .filter(
            DocumentRevision.document_id == document.id,
            ArchiveFile.deleted_at.is_(None),
        )
        .all()
    )

    def sort_key(pair: tuple[ArchiveFile, DocumentRevision]) -> tuple[int, datetime, datetime, int]:
        archive_file, revision = pair
        exact = 1 if revision_code and (
            str(revision.revision or "").strip() == revision_code
            or str(archive_file.revision or "").strip() == revision_code
        ) else 0
        return (
            exact,
            revision.created_at or datetime.min,
            archive_file.uploaded_at or datetime.min,
            int(archive_file.id or 0),
        )

    candidates = [
        (archive_file, revision)
        for archive_file, revision in rows
        if _archive_file_kind(archive_file) == selected_kind
    ]
    if candidates:
        candidates.sort(key=sort_key, reverse=True)
        return candidates[0][0]

    if selected_kind == "pdf":
        revision = _document_revision_by_code(document, revision_code)
        if revision is not None:
            legacy_path = str(revision.file_path or "").strip()
            legacy_name = str(revision.file_name or os.path.basename(legacy_path) or "").strip()
            if legacy_path and legacy_name.lower().endswith(".pdf"):
                return SimpleNamespace(
                    id=None,
                    original_name=legacy_name or f"{document.doc_number}.pdf",
                    stored_path=legacy_path,
                    mime_type="application/pdf",
                    detected_mime="application/pdf",
                    size_bytes=None,
                    file_kind="pdf",
                    revision=revision.revision,
                    status=revision.status,
                    uploaded_at=revision.created_at,
                )
    return None


def _build_transmittal_package_zip(db: Session, tr: Transmittal) -> tempfile.SpooledTemporaryFile:
    used_names: set[str] = set()
    adapter_cache: dict[str, Any] = {}
    package_file = tempfile.SpooledTemporaryFile(max_size=64 * 1024 * 1024, mode="w+b")

    doc_codes = [str(doc.document_code or "").strip() for doc in tr.docs if str(doc.document_code or "").strip()]
    mdr_rows: dict[str, MdrDocument] = {}
    if doc_codes:
        mdr_rows = {
            row.doc_number: row
            for row in db.query(MdrDocument).filter(MdrDocument.doc_number.in_(doc_codes)).all()
        }

    try:
        with zipfile.ZipFile(package_file, "w", compression=zipfile.ZIP_DEFLATED, allowZip64=True) as zip_handle:
            for idx, doc in enumerate(tr.docs, 1):
                selected_kind = _normalize_transmittal_file_kind(getattr(doc, "file_kind", "pdf"))
                file_label = _transmittal_file_label(selected_kind)
                doc_code = _safe_text(getattr(doc, "document_code", None), "-")
                revision = _safe_text(getattr(doc, "revision", None), "00")
                if not bool(getattr(doc, "electronic_copy", False)):
                    continue

                file_record = _transmittal_doc_archive_file(db, mdr_rows.get(doc_code), doc)
                if file_record is None:
                    continue
                if not _package_archive_file_exists(db, file_record, adapter_cache):
                    continue

                original_name = _zip_safe_segment(
                    getattr(file_record, "original_name", None),
                    f"{doc_code}.{'pdf' if selected_kind == 'pdf' else 'native'}",
                )
                extension = os.path.splitext(original_name)[1] or (".pdf" if selected_kind == "pdf" else "")
                zip_doc_name = _unique_zip_name(
                    used_names,
                    f"{idx:03d}_{_zip_safe_segment(doc_code, 'document')}_"
                    f"Rev-{_zip_safe_segment(revision, '00')}_{file_label}{extension}",
                )
                _write_archive_file_to_zip(db, zip_handle, file_record, zip_doc_name, adapter_cache)
            signed_record = _signed_file_record(tr)
            if signed_record is not None and _package_archive_file_exists(db, signed_record, adapter_cache):
                signed_name = _zip_safe_segment(
                    getattr(signed_record, "original_name", None),
                    f"Signed_Transmittal_{tr.id}.pdf",
                )
                signed_extension = os.path.splitext(signed_name)[1] or ".pdf"
                zip_signed_name = _unique_zip_name(
                    used_names,
                    f"000_Signed_Transmittal_{_zip_safe_segment(tr.id, 'transmittal')}{signed_extension}",
                )
                _write_archive_file_to_zip(db, zip_handle, signed_record, zip_signed_name, adapter_cache)
        package_file.seek(0)
        return package_file
    except Exception:
        package_file.close()
        raise


def _build_transmittal_pdf_payload(db: Session, tr: Transmittal) -> SimpleNamespace:
    doc_codes = [str(doc.document_code or "").strip() for doc in tr.docs if str(doc.document_code or "").strip()]
    mdr_rows: dict[str, MdrDocument] = {}
    if doc_codes:
        mdr_rows = {
            row.doc_number: row
            for row in db.query(MdrDocument).filter(MdrDocument.doc_number.in_(doc_codes)).all()
        }
    pdf_docs = [
        SimpleNamespace(
            document_code=d.document_code,
            revision=d.revision,
            status=d.status,
            document_title=d.document_title,
            remarks=getattr(d, "remarks", None),
            file_kind=_normalize_transmittal_file_kind(getattr(d, "file_kind", "pdf")),
            file_label=_transmittal_file_label(getattr(d, "file_kind", "pdf")),
            electronic_copy=d.electronic_copy,
            hard_copy=d.hard_copy,
            public_share_url=_active_file_public_share_url(db, mdr_rows.get(str(d.document_code or "").strip()), d),
            public_share_issue=_public_share_unavailable_reason(
                db,
                mdr_rows.get(str(d.document_code or "").strip()),
                d,
            ),
        )
        for d in tr.docs
    ]
    return SimpleNamespace(
        transmittal_no=tr.id,
        subject=_display_subject_with_labels(db, tr),
        created_at=tr.created_at or datetime.utcnow(),
        sender=_transmittal_sender_label(db, tr.sender),
        receiver=transmittal_party_label(db, "recipient_options", tr.receiver),
        notes=None,
        documents=pdf_docs,
    )


def _render_transmittal_print_html(db: Session, tr: Transmittal) -> str:
    state_record = _get_transmittal_state_record(tr)
    sender_label = _transmittal_sender_label(db, tr.sender)
    receiver_label = transmittal_party_label(db, "recipient_options", tr.receiver)
    project = tr.project
    project_name = _safe_text(getattr(project, "name_p", None) or getattr(project, "name_e", None), f"Project {tr.project_code}")
    project_code = _safe_text(tr.project_code)
    doc_codes = [str(doc.document_code or "").strip() for doc in tr.docs if str(doc.document_code or "").strip()]
    mdr_rows: dict[str, MdrDocument] = {}
    if doc_codes:
        mdr_rows = {
            row.doc_number: row
            for row in db.query(MdrDocument).filter(MdrDocument.doc_number.in_(doc_codes)).all()
        }
    disciplines = _uniq_join([getattr(mdr_rows.get(code), "discipline_code", None) for code in doc_codes])
    purposes = _purpose_flags(tr.docs)
    rows: list[str] = []
    for idx, doc in enumerate(tr.docs, 1):
        mdr_doc = mdr_rows.get(str(doc.document_code or "").strip())
        public_share_url = _active_file_public_share_url(db, mdr_doc, doc)
        public_share_issue = _public_share_unavailable_reason(db, mdr_doc, doc) if not public_share_url else None
        receive_note = (
            "لینک عمومی Nextcloud"
            if public_share_url
            else (
                public_share_issue
                if public_share_issue
                else (
                    "نسخه کاغذی"
                    if doc.hard_copy
                    else (
                        f"فایل {_transmittal_file_label(getattr(doc, 'file_kind', 'pdf'))}"
                        if doc.electronic_copy
                        else "-"
                    )
                )
            )
        )
        row_remarks = _safe_text(getattr(doc, "remarks", None), receive_note)
        rows.append(
            "<tr>"
            f"<td class=\"row-index\">{idx}</td>"
            f"<td class=\"doc-no\">{html_escape(_safe_text(doc.document_code))}</td>"
            f"<td class=\"doc-title\">{html_escape(_safe_text(doc.document_title))}</td>"
            f"<td>{html_escape(_safe_text(doc.revision, '00'))}</td>"
            f"<td>{html_escape(_safe_text(doc.status, 'IFA'))}</td>"
            f"<td>1</td>"
            f"<td><span class=\"format-badge\">{html_escape(_copy_format_label(doc))}</span></td>"
            f"<td class=\"download-cell\">"
            f"{_receive_cell_html(doc, public_share_url, public_share_issue)}"
            f"</td>"
            f"<td class=\"remarks-cell\">{html_escape(row_remarks)}</td>"
            "</tr>"
        )
    if not rows:
        rows.append('<tr><td colspan="9" class="empty-row">مدرکی در این ترنسمیتال ثبت نشده است.</td></tr>')

    subject_label = _display_subject_with_labels(db, tr)
    status_label = _status_label(state_record["status"])
    direction_label = _transmittal_direction_label(db, getattr(tr, "direction", None))
    discipline_label = _safe_text(disciplines, "همه دیسیپلین‌ها")
    location_zone_label = _safe_text(getattr(tr, "location_zone", None))
    notes_label = _safe_text(getattr(tr, "notes", None))
    created_date = _format_jalali_date(tr.created_at)
    printed_date = _format_jalali_date(datetime.utcnow())
    document_count = len(tr.docs)

    html = f"""<!doctype html>
<html lang="fa" dir="rtl">
<head>
  <meta charset="utf-8">
  <title>برگه ارسال مدارک - {html_escape(_safe_text(tr.id))}</title>
  <style>
    @page {{ size: A4; margin: 8mm; }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      background: #eef2f7;
      color: #111827;
      font-family: Tahoma, Arial, sans-serif;
      direction: rtl;
      font-size: 11px;
      line-height: 1.55;
    }}
    .sheet {{
      width: 210mm;
      min-height: 297mm;
      margin: 18px auto;
      padding: 8mm;
      background: #fff;
      box-shadow: 0 14px 34px rgba(15,23,42,.16);
      display: flex;
      flex-direction: column;
      overflow: hidden;
      border-top: 5px solid #0f5f9e;
    }}
    table {{ width: 100%; border-collapse: collapse; table-layout: fixed; }}
    td, th {{ border: 1px solid #cbd5e1; padding: 5px 7px; vertical-align: middle; }}
    th {{
      background: #e8eef8;
      color: #0f2f56;
      font-weight: 900;
      text-align: center;
    }}
    .print-header {{
      flex: 0 0 auto;
      border: 1px solid #b8c7da;
      border-radius: 6px;
      overflow: hidden;
      margin-bottom: 5mm;
    }}
    .brand-strip {{
      display: grid;
      grid-template-columns: 42mm 1fr 46mm;
      align-items: stretch;
      min-height: 25mm;
      background: linear-gradient(135deg, #f8fbff 0%, #eef5ff 100%);
      border-bottom: 1px solid #b8c7da;
    }}
    .brand-box {{
      display: flex;
      flex-direction: column;
      justify-content: center;
      gap: 2px;
      padding: 6px 9px;
      border-left: 1px solid #cbd5e1;
      text-align: right;
    }}
    .brand-mark {{
      direction: ltr;
      font-size: 16px;
      font-weight: 900;
      color: #0f5f9e;
      letter-spacing: 0;
    }}
    .brand-subtitle {{
      font-size: 9px;
      color: #64748b;
    }}
    .title-cell {{
      display: flex;
      flex-direction: column;
      justify-content: center;
      align-items: center;
      text-align: center;
      padding: 7px 10px;
    }}
    .title-fa {{ font-size: 22px; font-weight: 900; letter-spacing: 0; color: #0f172a; }}
    .title-en {{ margin-top: 1px; direction: ltr; font-size: 11px; font-weight: 900; color: #0f5f9e; }}
    .subtitle {{ margin-top: 3px; font-size: 10px; color: #475569; }}
    .meta-panel {{
      display: grid;
      grid-template-columns: 16mm 1fr;
      align-content: stretch;
      border-right: 1px solid #cbd5e1;
      background: #fff;
      font-size: 10px;
    }}
    .meta-panel span,
    .meta-panel strong {{
      display: flex;
      align-items: center;
      min-height: 8.3mm;
      padding: 4px 6px;
      border-bottom: 1px solid #dbe3ee;
    }}
    .meta-panel span {{
      justify-content: center;
      background: #f1f5f9;
      color: #334155;
      font-weight: 900;
    }}
    .meta-panel strong {{
      justify-content: center;
      font-weight: 900;
      color: #0f172a;
    }}
    .meta-panel span:last-of-type,
    .meta-panel strong:last-of-type {{ border-bottom: 0; }}
    .summary-bar {{
      display: grid;
      grid-template-columns: repeat(4, 1fr);
      gap: 0;
      background: #fff;
    }}
    .summary-item {{
      min-height: 12mm;
      padding: 5px 8px;
      border-left: 1px solid #dbe3ee;
    }}
    .summary-item:last-child {{ border-left: 0; }}
    .summary-item span {{
      display: block;
      font-size: 9px;
      color: #64748b;
      font-weight: 800;
    }}
    .summary-item strong {{
      display: block;
      margin-top: 2px;
      font-size: 11px;
      color: #0f172a;
      font-weight: 900;
    }}
    .status-pill {{
      display: inline-block;
      padding: 2px 9px;
      border-radius: 999px;
      background: #e0f2fe;
      color: #075985;
      border: 1px solid #bae6fd;
      font-size: 10px;
      font-weight: 900;
    }}
    .print-content {{
      flex: 1 1 auto;
    }}
    .print-footer {{
      flex: 0 0 auto;
      margin-top: auto;
    }}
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
      font-size: 9px;
      color: #64748b;
      font-weight: 800;
    }}
    .info {{
      border: 1px solid #cbd5e1;
    }}
    .info td {{
      border-color: #d7e0ec;
    }}
    .info td:nth-child(odd) {{
      width: 24mm;
      background: #f8fafc;
      color: #334155;
      font-weight: 900;
      text-align: center;
    }}
    .info td:nth-child(even) {{
      text-align: right;
      font-weight: 700;
      color: #0f172a;
    }}
    .purpose {{
      border: 1px solid #cbd5e1;
    }}
    .purpose td {{
      height: 10mm;
      text-align: center;
      font-weight: 800;
      border-color: #d7e0ec;
    }}
    .check {{
      display: inline-block;
      width: 10px;
      height: 10px;
      margin-right: 5px;
      border: 1.5px solid #0f5f9e;
      vertical-align: -1px;
      background: #fff;
    }}
    .check.is-checked {{ background: #0f5f9e; box-shadow: inset 0 0 0 2px #fff; }}
    .docs {{
      border: 1px solid #cbd5e1;
    }}
    .docs th {{ font-size: 9.5px; border-color: #c7d4e5; }}
    .docs td {{
      text-align: center;
      font-size: 9.4px;
      border-color: #d7e0ec;
      color: #111827;
    }}
    .docs tbody tr:nth-child(even) {{ background: #f8fafc; }}
    .row-index {{ color: #64748b; font-weight: 900; }}
    .docs .doc-no {{
      direction: ltr;
      font-family: Consolas, 'Courier New', monospace;
      font-weight: 900;
      font-size: 8.8px;
      color: #0f2f56;
    }}
    .docs .doc-title {{ text-align: right; font-size: 9.2px; font-weight: 700; }}
    .format-badge {{
      display: inline-block;
      min-width: 18mm;
      padding: 2px 6px;
      border-radius: 999px;
      background: #e0f2fe;
      color: #075985;
      border: 1px solid #bae6fd;
      font-weight: 900;
      font-size: 9px;
    }}
    .download-cell {{ font-weight: 900; }}
    .receive-chip {{
      display: inline-block;
      padding: 2px 7px;
      border-radius: 999px;
      font-weight: 900;
      font-size: 8.6px;
      line-height: 1.25;
      white-space: nowrap;
    }}
    .receive-chip.is-ecopy {{
      background: #eff6ff;
      color: #1d4ed8;
      border: 1px solid #bfdbfe;
    }}
    .receive-chip.is-hard {{
      background: #f8fafc;
      color: #475569;
      border: 1px solid #cbd5e1;
    }}
    .download-link {{
      display: inline-block;
      padding: 2px 7px;
      border-radius: 999px;
      background: #ecfdf5;
      color: #047857;
      border: 1px solid #bbf7d0;
      font-weight: 900;
      text-decoration: none;
    }}
    .download-unavailable {{
      display: inline-block;
      padding: 2px 7px;
      border-radius: 999px;
      background: #fff7ed;
      color: #9a3412;
      border: 1px solid #fed7aa;
      font-weight: 900;
      font-size: 8.2px;
      line-height: 1.25;
    }}
    .remarks-cell {{ color: #334155; font-size: 9px; }}
    .empty-row {{ height: 26mm; color: #64748b; font-weight: 800; }}
    .notes-box {{
      min-height: 12mm;
      border: 1px solid #cbd5e1;
      padding: 7px 9px;
      color: #334155;
      font-weight: 700;
      background: #fff;
    }}
    .signatures {{
      border: 1px solid #cbd5e1;
    }}
    .signatures td {{
      height: 22mm;
      text-align: center;
      font-weight: 900;
      border-color: #d7e0ec;
      background: linear-gradient(180deg, #fff 0%, #fbfdff 100%);
    }}
    .signature-line {{
      display: block;
      width: 66%;
      height: 1px;
      margin: 9mm auto 3px;
      background: #94a3b8;
    }}
    .footer-note {{
      display: flex;
      justify-content: space-between;
      gap: 8px;
      margin-top: 3mm;
      padding-top: 2mm;
      border-top: 1px solid #e2e8f0;
      color: #64748b;
      font-size: 9px;
      font-weight: 700;
    }}
    .muted {{ color: #64748b; font-size: 10px; }}
    .ltr {{ direction: ltr; unicode-bidi: embed; }}
    @media print {{
      body {{ background: #fff; }}
      body, .sheet {{ -webkit-print-color-adjust: exact; print-color-adjust: exact; }}
      .sheet {{
        width: auto;
        min-height: auto;
        margin: 0;
        padding: 0;
        box-shadow: none;
      }}
      .print-header, .section-title, .info, .purpose, .docs, .signatures, .notes-box {{
        break-inside: avoid;
      }}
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
          <div class="title-fa">برگه ارسال مدارک / ترنسمیتال</div>
          <div class="title-en">DOCUMENT TRANSMITTAL</div>
          <div class="subtitle">{html_escape(project_name)}</div>
        </div>
        <div class="meta-panel">
          <span>شماره</span><strong class="ltr">{html_escape(_safe_text(tr.id))}</strong>
          <span>ویرایش</span><strong>00</strong>
          <span>تاریخ</span><strong>{html_escape(created_date)}</strong>
        </div>
      </div>
      <div class="summary-bar">
        <div class="summary-item"><span>وضعیت</span><strong><span class="status-pill">{html_escape(status_label)}</span></strong></div>
        <div class="summary-item"><span>جهت</span><strong>{html_escape(direction_label)}</strong></div>
        <div class="summary-item"><span>تعداد مدارک</span><strong>{document_count}</strong></div>
        <div class="summary-item"><span>تاریخ چاپ</span><strong>{html_escape(printed_date)}</strong></div>
      </div>
    </header>

    <section class="print-content">
    <div class="section-title"><span>مشخصات پروژه و ترنسمیتال</span><small>Project & Transmittal Details</small></div>
    <table class="info">
      <tr><td>نام پروژه</td><td>{html_escape(project_name)}</td><td>شماره پروژه</td><td class="ltr">{html_escape(project_code)}</td></tr>
      <tr><td>از</td><td>{html_escape(sender_label)}</td><td>به</td><td>{html_escape(receiver_label)}</td></tr>
      <tr><td>دیسیپلین</td><td>{html_escape(discipline_label)}</td><td>محل / زون</td><td>{html_escape(location_zone_label)}</td></tr>
      <tr><td>موضوع</td><td colspan="3">{html_escape(subject_label)}</td></tr>
    </table>

    <div class="section-title"><span>هدف از ارسال</span><small>Purpose of Issue</small></div>
    <table class="purpose">
      <tr>
        <td>{_checkbox_html(purposes['approval'])} جهت تایید</td>
        <td>{_checkbox_html(purposes['review'])} جهت بررسی</td>
        <td>{_checkbox_html(purposes['info'])} جهت اطلاع</td>
        <td>{_checkbox_html(purposes['execution'])} جهت اجرا</td>
        <td>{_checkbox_html(purposes['archive'])} جهت بایگانی</td>
      </tr>
    </table>

    <div class="section-title"><span>فهرست مدارک ارسالی</span><small>{document_count} آیتم</small></div>
    <table class="docs">
      <thead>
        <tr>
          <th style="width: 8mm;">ردیف</th>
          <th style="width: 38mm;">شماره مدرک</th>
          <th>عنوان مدرک</th>
          <th style="width: 14mm;">ویرایش</th>
          <th style="width: 18mm;">وضعیت</th>
          <th style="width: 14mm;">تعداد</th>
          <th style="width: 22mm;">فرمت</th>
          <th style="width: 22mm;">دریافت</th>
          <th style="width: 31mm;">توضیحات</th>
        </tr>
      </thead>
      <tbody>{''.join(rows)}</tbody>
    </table>

    <div class="section-title"><span>یادداشت</span><small>Notes</small></div>
    <div class="notes-box">{html_escape(notes_label)}</div>

    </section>

    <footer class="print-footer">
    <div class="section-title"><span>تایید و دریافت</span><small>Approval & Receipt</small></div>
    <table class="signatures">
      <tr>
        <td>تهیه‌کننده / صادرکننده<span class="signature-line"></span><span class="muted">نام، امضا، تاریخ</span></td>
        <td>کنترل مدارک<span class="signature-line"></span><span class="muted">نام، امضا، تاریخ</span></td>
        <td>دریافت‌کننده<span class="signature-line"></span><span class="muted">نام، امضا، تاریخ</span></td>
      </tr>
    </table>
    <div class="footer-note">
      <span>این برگه توسط سامانه کنترل مدارک تولید شده است.</span>
      <span class="ltr">{html_escape(_safe_text(tr.id))}</span>
    </div>
    </footer>
  </main>
</body>
</html>"""
    return html


def _serialize_transmittal_correspondence_relation(
    row: CorrespondenceExternalRelation,
    correspondence: Correspondence,
) -> Dict[str, object]:
    return {
        "id": f"correspondence_external:{int(row.id or 0)}",
        "relation_id": int(row.id or 0),
        "correspondence_id": int(correspondence.id or 0),
        "reference_no": correspondence.reference_no or f"CORR-{int(correspondence.id or 0)}",
        "subject": correspondence.subject,
        "project_code": correspondence.project_code,
        "direction": correspondence.direction,
        "doc_type": correspondence.doc_type,
        "status": correspondence.status,
        "relation_type": row.relation_type,
        "notes": row.notes,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


def _list_transmittal_correspondence_relations(
    db: Session,
    user: User,
    transmittal: Transmittal,
) -> List[Dict[str, object]]:
    query = (
        db.query(CorrespondenceExternalRelation, Correspondence)
        .join(Correspondence, Correspondence.id == CorrespondenceExternalRelation.correspondence_id)
        .filter(
            CorrespondenceExternalRelation.target_entity_type == "transmittal",
            CorrespondenceExternalRelation.target_entity_id == str(transmittal.id),
        )
    )
    query = apply_scope_query_filters(
        query,
        db,
        user,
        project_column=Correspondence.project_code,
    )
    rows = query.order_by(
        CorrespondenceExternalRelation.created_at.desc(),
        CorrespondenceExternalRelation.id.desc(),
    ).all()
    return [_serialize_transmittal_correspondence_relation(row, corr) for row, corr in rows]


def _normalize_code(value: str | None, fallback: str = "") -> str:
    return (value or fallback).strip().upper()


def _normalize_code_list(value: Any) -> List[str]:
    if isinstance(value, (list, tuple, set)):
        raw_items = value
    else:
        raw_items = str(value or "").replace(";", ",").split(",")
    seen: set[str] = set()
    output: List[str] = []
    for item in raw_items:
        code = _normalize_code(str(item or ""))
        if code and code not in seen:
            seen.add(code)
            output.append(code)
    return output


def _resolve_transmittal_direction(direction: Any, sender: Any) -> str:
    normalized = _normalize_code(str(direction or ""))
    if normalized in {"I", "O"}:
        return normalized
    sender_code = _normalize_code(str(sender or ""))
    if sender_code in {"I", "O"}:
        return sender_code
    return "O"


def _normalize_state(value: str | None) -> str:
    state = str(value or "").strip().lower()
    if state in {STATE_DRAFT, STATE_ISSUED, STATE_VOID}:
        return state
    # Legacy fallback for missing rows/columns.
    return STATE_ISSUED


def _get_transmittal_state_record(transmittal: Transmittal) -> Dict[str, Optional[str]]:
    status = _normalize_state(getattr(transmittal, "lifecycle_status", None))
    # Legacy fallback: transmittals created before lifecycle columns.
    if not getattr(transmittal, "lifecycle_status", None):
        status = STATE_ISSUED if transmittal.send_date else STATE_DRAFT
    return {
        "status": status,
        "void_reason": getattr(transmittal, "void_reason", None),
        "voided_by": getattr(transmittal, "voided_by", None),
        "voided_at": transmittal.voided_at.isoformat() if getattr(transmittal, "voided_at", None) else None,
    }


def _set_transmittal_state(
    transmittal: Transmittal,
    state: str,
    *,
    void_reason: Optional[str] = None,
    voided_by: Optional[str] = None,
    voided_at: Optional[datetime] = None,
) -> None:
    normalized_state = _normalize_state(state)
    transmittal.lifecycle_status = normalized_state
    if normalized_state == STATE_VOID:
        transmittal.void_reason = str(void_reason or "").strip() or None
        transmittal.voided_by = str(voided_by or "").strip() or None
        transmittal.voided_at = voided_at
    else:
        transmittal.void_reason = None
        transmittal.voided_by = None
        transmittal.voided_at = None


def _validate_payload_documents(
    db: Session,
    user: User,
    project_code: str,
    documents: List[TransmittalDocItem],
) -> dict[str, MdrDocument]:
    doc_numbers = [d.document_code.strip() for d in documents if d.document_code.strip()]
    doc_file_keys = [
        (d.document_code.strip(), _normalize_transmittal_file_kind(d.file_kind))
        for d in documents
        if d.document_code.strip()
    ]
    if len(set(doc_file_keys)) != len(doc_file_keys):
        raise HTTPException(status_code=400, detail="Duplicate document_code and file_kind in payload")

    docs_by_code: dict[str, MdrDocument] = {}
    if not doc_numbers:
        return docs_by_code

    unique_doc_numbers = sorted(set(doc_numbers))
    found_docs = db.query(MdrDocument).filter(MdrDocument.doc_number.in_(unique_doc_numbers)).all()
    docs_by_code = {d.doc_number: d for d in found_docs}

    missing = sorted(set(unique_doc_numbers) - set(docs_by_code.keys()))
    if missing:
        raise HTTPException(
            status_code=400,
            detail=f"Some documents were not found: {', '.join(missing[:5])}",
        )

    for doc in docs_by_code.values():
        if doc.deleted_at is not None:
            raise HTTPException(
                status_code=400,
                detail=f"Document {doc.doc_number} is deleted and cannot be used",
            )
        if _normalize_code(doc.project_code) != project_code:
            raise HTTPException(
                status_code=400,
                detail=f"Document {doc.doc_number} does not belong to project {project_code}",
            )
        enforce_scope_access(
            db,
            user,
            project_code=doc.project_code,
            discipline_code=doc.discipline_code,
        )
    for doc_item in documents:
        doc_code = doc_item.document_code.strip()
        doc = docs_by_code.get(doc_code)
        if doc is None:
            continue
        selected_kind = _normalize_transmittal_file_kind(doc_item.file_kind)
        revision = _document_revision_by_code(doc, doc_item.revision)
        options = _revision_file_options(revision)
        allowed = {str(option.get("value") or "").strip().lower() for option in options}
        if allowed and selected_kind not in allowed:
            raise HTTPException(
                status_code=400,
                detail=(
                    f"Selected file_kind '{doc_item.file_kind}' is not available for "
                    f"document {doc_code} revision {doc_item.revision or '-'}"
                ),
            )
    return docs_by_code


@router.get("/options")
def get_transmittal_options(
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("transmittal:read")),
):
    del user
    return {"ok": True, **transmittal_options_payload(db, active_only=True)}


@router.get("/next-number")
def get_next_transmittal_number(
    project_code: str,
    sender: str = "O",
    receiver: str = "C",
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("transmittal:create")),
):
    project = _normalize_code(project_code)
    if not project:
        raise HTTPException(status_code=400, detail="project_code is required")
    enforce_scope_access(db, user, project_code=project)
    number = _generate_transmittal_id(
        db,
        project=project,
        sender=_normalize_code(sender, "O"),
        receiver=_normalize_code(receiver, "C"),
    )
    return {"ok": True, "transmittal_no": number}


@router.get("/eligible-docs", response_model=List[EligibleDocumentResponse])
def get_eligible_documents(
    project_code: str,
    discipline_code: Optional[str] = None,
    q: Optional[str] = None,
    limit: int = 30,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("transmittal:create")),
):
    project = _normalize_code(project_code)
    if not project:
        raise HTTPException(status_code=400, detail="project_code is required")
    discipline_codes = _normalize_code_list(discipline_code)
    enforce_scope_access(db, user, project_code=project)
    for discipline in discipline_codes:
        enforce_scope_access(db, user, discipline_code=discipline)

    latest_subq = (
        db.query(
            DocumentRevision.document_id.label("document_id"),
            func.max(DocumentRevision.created_at).label("max_created_at"),
        )
        .group_by(DocumentRevision.document_id)
        .subquery()
    )
    Rev = aliased(DocumentRevision)

    query = (
        db.query(MdrDocument, Rev)
        .outerjoin(latest_subq, latest_subq.c.document_id == MdrDocument.id)
        .outerjoin(
            Rev,
            (Rev.document_id == MdrDocument.id) & (Rev.created_at == latest_subq.c.max_created_at),
        )
    )
    query = apply_scope_query_filters(
        query,
        db,
        user,
        project_column=MdrDocument.project_code,
        discipline_column=MdrDocument.discipline_code,
    )
    query = query.filter(MdrDocument.project_code == project, MdrDocument.deleted_at.is_(None))

    if discipline_codes:
        query = query.filter(MdrDocument.discipline_code.in_(discipline_codes))

    if q:
        term = f"%{q.strip()}%"
        query = query.filter(
            or_(
                MdrDocument.doc_number.ilike(term),
                MdrDocument.doc_title_e.ilike(term),
                MdrDocument.doc_title_p.ilike(term),
                MdrDocument.subject.ilike(term),
            )
        )

    rows = (
        query.order_by(MdrDocument.created_at.desc())
        .limit(max(1, min(limit, 100)))
        .all()
    )
    output = []
    for doc, rev in rows:
        file_options = _revision_file_options(rev)
        output.append(
            {
                "doc_number": doc.doc_number,
                "doc_title": doc.doc_title_p or doc.doc_title_e or doc.subject or doc.doc_number,
                "project_code": doc.project_code,
                "discipline_code": doc.discipline_code,
                "revision": rev.revision if rev else "00",
                "status": rev.status if rev else "Registered",
                "default_file_kind": _default_file_kind(file_options),
                "file_options": file_options,
            }
        )
    return output


@router.get("/", response_model=List[TransmittalResponse])
def get_transmittals(
    skip: int = 0,
    limit: int = 50,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("transmittal:read")),
):
    return list_transmittals_payload(db, user, skip=skip, limit=limit)


@router.post("/create")
def create_transmittal(
    payload: TransmittalCreate,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("transmittal:create")),
):
    project_code = _normalize_code(payload.project_code)
    sender = _normalize_code(payload.sender, "O")
    receiver = _normalize_code(payload.receiver, "C")

    enforce_scope_access(db, user, project_code=project_code)
    direction = _resolve_transmittal_direction(payload.direction, sender)

    docs_by_code = _validate_payload_documents(db, user, project_code, payload.documents)

    transmittal_id = _generate_transmittal_id(db, project_code, sender, receiver)

    new_tr = Transmittal(
        id=transmittal_id,
        project_code=project_code,
        direction=direction,
        sender=sender,
        receiver=receiver,
        location_zone=_optional_text(payload.location_zone),
        created_by_id=user.id,
        created_by_name=user.full_name or user.email,
        created_at=datetime.utcnow(),
    )
    db.add(new_tr)

    for doc_item in payload.documents:
        mdr_doc = docs_by_code.get(doc_item.document_code.strip())
        doc_title = mdr_doc.doc_title_e if mdr_doc else "Unknown Title"

        tr_doc = TransmittalDoc(
            transmittal_id=new_tr.id,
            document_code=doc_item.document_code,
            document_title=doc_title,
            revision=doc_item.revision,
            status=doc_item.status,
            file_kind=_normalize_transmittal_file_kind(doc_item.file_kind),
            remarks=str(doc_item.remarks or "").strip() or None,
            electronic_copy=doc_item.electronic_copy,
            hard_copy=doc_item.hard_copy,
        )
        db.add(tr_doc)

    try:
        initial_state = STATE_ISSUED if payload.issue_now else STATE_DRAFT
        _set_transmittal_state(new_tr, initial_state)
        if initial_state == STATE_ISSUED and not new_tr.send_date:
            new_tr.send_date = datetime.utcnow().date().isoformat()
        if initial_state == STATE_ISSUED:
            for doc in docs_by_code.values():
                log_document_activity(
                    db,
                    int(doc.id or 0),
                    "transmittal_sent",
                    user,
                    detail=f"transmittal:{transmittal_id}",
                    after_data={
                        "transmittal_id": transmittal_id,
                        "document_code": doc.doc_number,
                    },
                )
        db.commit()
        db.refresh(new_tr)
        _ensure_transmittal_e_copy_public_shares(db, user, new_tr)
        return {
            "ok": True,
            "transmittal_no": transmittal_id,
            "status": initial_state,
            "message": "Transmittal created successfully",
        }
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/item/{transmittal_id}", response_model=TransmittalDetailResponse)
def get_transmittal_detail(
    transmittal_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("transmittal:read")),
):
    tr = db.query(Transmittal).filter(Transmittal.id == transmittal_id).first()
    if not tr:
        raise HTTPException(status_code=404, detail="Transmittal not found")

    enforce_scope_access(db, user, project_code=tr.project_code)
    state_record = _get_transmittal_state_record(tr)
    correspondence_relations = _list_transmittal_correspondence_relations(db, user, tr)
    party_labels = _transmittal_party_labels(db, tr)
    doc_codes = [str(d.document_code or "").strip() for d in tr.docs if str(d.document_code or "").strip()]
    mdr_rows: dict[str, MdrDocument] = {}
    if doc_codes:
        mdr_rows = {
            row.doc_number: row
            for row in (
                db.query(MdrDocument)
                .options(selectinload(MdrDocument.revisions).selectinload(DocumentRevision.archive_files))
                .filter(MdrDocument.doc_number.in_(doc_codes))
                .all()
            )
        }
    document_items: List[Dict[str, object]] = []
    for d in tr.docs:
        mdr_doc = mdr_rows.get(str(d.document_code or "").strip())
        revision = _document_revision_by_code(mdr_doc, d.revision) if mdr_doc is not None else None
        file_options = _revision_file_options(revision)
        file_kind = _normalize_transmittal_file_kind(getattr(d, "file_kind", "pdf"))
        document_items.append(
            {
                "document_code": d.document_code,
                "revision": d.revision or "00",
                "status": d.status or "IFA",
                "file_kind": file_kind,
                "file_label": _transmittal_file_label(file_kind),
                "file_options": file_options,
                "remarks": d.remarks,
                "electronic_copy": bool(d.electronic_copy),
                "hard_copy": bool(d.hard_copy),
                "document_title": d.document_title,
            }
        )
    return {
        "id": tr.id,
        "transmittal_no": tr.id,
        "project_code": tr.project_code,
        "sender": tr.sender,
        "receiver": tr.receiver,
        "direction": tr.direction,
        **party_labels,
        "subject": _display_subject_with_labels(db, tr),
        "location_zone": getattr(tr, "location_zone", None),
        "created_at": tr.created_at,
        "status": state_record["status"],
        "void_reason": state_record["void_reason"],
        "voided_by": state_record["voided_by"],
        "voided_at": state_record["voided_at"],
        "signed_file": _serialize_signed_file(tr),
        "documents": document_items,
        "correspondence_relations": correspondence_relations,
    }


@router.post("/item/{transmittal_id}/signed-file")
def upload_signed_transmittal_file(
    transmittal_id: str,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("transmittal:update")),
):
    tr = db.query(Transmittal).filter(Transmittal.id == transmittal_id).first()
    if not tr:
        raise HTTPException(status_code=404, detail="Transmittal not found")
    enforce_scope_access(db, user, project_code=tr.project_code)
    if not file or not file.filename:
        raise HTTPException(status_code=400, detail="file is required")

    original_name = safe_name(file.filename) or "signed-transmittal.pdf"
    _validate_signed_file_type(original_name, None, None)
    now = datetime.utcnow()
    unique_name = safe_name(f"{now.strftime('%Y%m%d%H%M%S%f')}_{original_name}") or original_name
    old_path = str(getattr(tr, "signed_file_path", None) or "").strip()
    storage_manager = StorageManager(db)
    stored_path = ""

    try:
        if storage_manager._is_webdav_primary_mode():
            integrations = get_storage_integrations(db)
            runtime = resolve_nextcloud_runtime(integrations)
            root_path = str(runtime.get("root_path") or "")
            base = storage_manager.get_mdr_webdav_base()
            absolute_path = f"{base}/transmittals/{safe_name(tr.id)}/Signed/{unique_name}"
            relative_path = StorageManager.relativize_webdav_path(absolute_path, root_path)
            saved = storage_manager.save_upload_to_webdav(
                file=file,
                remote_relative_path=relative_path,
                file_kind="attachment",
            )
            stored_path = saved.stored_path
        else:
            folder = _signed_file_storage_dir(db, tr)
            saved = storage_manager.save_upload_secure(
                file=file,
                destination_folder=str(folder),
                new_name=unique_name,
                file_kind="attachment",
            )
            stored_path = str(Path(saved.stored_path))

        _validate_signed_file_type(original_name, saved.detected_mime, saved.declared_mime or file.content_type)
        tr.signed_file_name = original_name
        tr.signed_file_path = stored_path
        tr.signed_file_mime_type = saved.declared_mime or str(file.content_type or "").strip() or None
        tr.signed_file_detected_mime = saved.detected_mime
        tr.signed_file_sha256 = saved.sha256
        tr.signed_file_size_bytes = saved.size_bytes
        tr.signed_file_uploaded_by_id = getattr(user, "id", None)
        tr.signed_file_uploaded_by_name = str(getattr(user, "full_name", None) or getattr(user, "email", None) or "").strip() or None
        tr.signed_file_uploaded_at = now
        db.commit()
        db.refresh(tr)
    except HTTPException:
        db.rollback()
        if stored_path:
            _delete_stored_signed_file(db, stored_path)
        raise
    except Exception as exc:
        db.rollback()
        if stored_path:
            _delete_stored_signed_file(db, stored_path)
        raise HTTPException(status_code=500, detail=str(exc))

    if old_path and old_path != stored_path:
        _delete_stored_signed_file(db, old_path)
    return {"ok": True, "data": _serialize_signed_file(tr)}


@router.get("/item/{transmittal_id}/signed-file/download")
def download_signed_transmittal_file(
    transmittal_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("transmittal:read")),
):
    tr = db.query(Transmittal).filter(Transmittal.id == transmittal_id).first()
    if not tr:
        raise HTTPException(status_code=404, detail="Transmittal not found")
    enforce_scope_access(db, user, project_code=tr.project_code)
    return _serve_signed_file(db, tr, content_disposition_type="attachment")


@router.get("/item/{transmittal_id}/signed-file/preview")
def preview_signed_transmittal_file(
    transmittal_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("transmittal:read")),
):
    tr = db.query(Transmittal).filter(Transmittal.id == transmittal_id).first()
    if not tr:
        raise HTTPException(status_code=404, detail="Transmittal not found")
    enforce_scope_access(db, user, project_code=tr.project_code)
    media_type = _signed_file_preview_media_type(tr)
    if not media_type:
        raise HTTPException(status_code=415, detail="Preview is supported only for PDF and image files.")
    return _serve_signed_file(db, tr, content_disposition_type="inline", media_type_override=media_type)


@router.delete("/item/{transmittal_id}/signed-file")
def delete_signed_transmittal_file(
    transmittal_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("transmittal:update")),
):
    tr = db.query(Transmittal).filter(Transmittal.id == transmittal_id).first()
    if not tr:
        raise HTTPException(status_code=404, detail="Transmittal not found")
    enforce_scope_access(db, user, project_code=tr.project_code)
    old_path = str(getattr(tr, "signed_file_path", None) or "").strip()
    tr.signed_file_name = None
    tr.signed_file_path = None
    tr.signed_file_mime_type = None
    tr.signed_file_detected_mime = None
    tr.signed_file_sha256 = None
    tr.signed_file_size_bytes = None
    tr.signed_file_uploaded_by_id = None
    tr.signed_file_uploaded_by_name = None
    tr.signed_file_uploaded_at = None
    db.commit()
    if old_path:
        _delete_stored_signed_file(db, old_path)
    return {"ok": True}


@router.put("/item/{transmittal_id}")
def edit_transmittal(
    transmittal_id: str,
    payload: TransmittalCreate,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("transmittal:update")),
):
    tr = db.query(Transmittal).filter(Transmittal.id == transmittal_id).first()
    if not tr:
        raise HTTPException(status_code=404, detail="Transmittal not found")

    enforce_scope_access(db, user, project_code=tr.project_code)

    state = _get_transmittal_state_record(tr)["status"]
    if state not in EDITABLE_STATES:
        raise HTTPException(status_code=409, detail=f"Only draft transmittals are editable (state={state})")

    payload_project = _normalize_code(payload.project_code)
    if payload_project != _normalize_code(tr.project_code):
        raise HTTPException(status_code=400, detail="project_code cannot be changed in edit")

    sender = _normalize_code(payload.sender, "O")
    receiver = _normalize_code(payload.receiver, "C")
    direction = _resolve_transmittal_direction(payload.direction, sender)
    docs_by_code = _validate_payload_documents(db, user, payload_project, payload.documents)

    tr.sender = sender
    tr.receiver = receiver
    tr.direction = direction
    tr.location_zone = _optional_text(payload.location_zone)

    db.query(TransmittalDoc).filter(TransmittalDoc.transmittal_id == tr.id).delete(synchronize_session=False)
    for doc_item in payload.documents:
        mdr_doc = docs_by_code.get(doc_item.document_code.strip())
        doc_title = mdr_doc.doc_title_e if mdr_doc else "Unknown Title"
        db.add(
            TransmittalDoc(
                transmittal_id=tr.id,
                document_code=doc_item.document_code,
                document_title=doc_title,
                revision=doc_item.revision,
                status=doc_item.status,
                file_kind=_normalize_transmittal_file_kind(doc_item.file_kind),
                remarks=str(doc_item.remarks or "").strip() or None,
                electronic_copy=doc_item.electronic_copy,
                hard_copy=doc_item.hard_copy,
            )
        )

    db.commit()
    db.refresh(tr)
    _ensure_transmittal_e_copy_public_shares(db, user, tr)
    return {"ok": True, "id": tr.id, "status": state, "message": "Transmittal draft updated"}


@router.post("/item/{transmittal_id}/issue")
def issue_transmittal(
    transmittal_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("transmittal:issue")),
):
    tr = db.query(Transmittal).filter(Transmittal.id == transmittal_id).first()
    if not tr:
        raise HTTPException(status_code=404, detail="Transmittal not found")

    enforce_scope_access(db, user, project_code=tr.project_code)

    state = _get_transmittal_state_record(tr)["status"]
    if state != STATE_DRAFT:
        raise HTTPException(status_code=409, detail=f"Only draft transmittals can be issued (state={state})")

    _set_transmittal_state(tr, STATE_ISSUED)
    tr.send_date = tr.send_date or datetime.utcnow().date().isoformat()
    doc_codes = [str(row.document_code or "").strip() for row in (tr.docs or []) if str(row.document_code or "").strip()]
    if doc_codes:
        docs = (
            db.query(MdrDocument)
            .filter(
                MdrDocument.doc_number.in_(doc_codes),
                MdrDocument.project_code == tr.project_code,
            )
            .all()
        )
        for doc in docs:
            log_document_activity(
                db,
                int(doc.id or 0),
                "transmittal_sent",
                user,
                detail=f"transmittal:{tr.id}",
                after_data={
                    "transmittal_id": tr.id,
                    "document_code": doc.doc_number,
                },
            )
    db.commit()
    db.refresh(tr)
    _ensure_transmittal_e_copy_public_shares(db, user, tr)
    return {"ok": True, "id": tr.id, "status": STATE_ISSUED, "message": "Transmittal issued"}


@router.post("/item/{transmittal_id}/void")
def void_transmittal(
    transmittal_id: str,
    payload: TransmittalVoidIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("transmittal:void")),
):
    tr = db.query(Transmittal).filter(Transmittal.id == transmittal_id).first()
    if not tr:
        raise HTTPException(status_code=404, detail="Transmittal not found")

    enforce_scope_access(db, user, project_code=tr.project_code)

    reason = (payload.reason or "").strip()
    if not reason:
        raise HTTPException(status_code=400, detail="Void reason is required")

    state_record = _get_transmittal_state_record(tr)
    state = state_record["status"]
    if state == STATE_VOID:
        return {
            "ok": True,
            "id": tr.id,
            "status": STATE_VOID,
            "void_reason": state_record["void_reason"],
            "voided_by": state_record["voided_by"],
            "voided_at": state_record["voided_at"],
            "message": "Transmittal already void",
        }
    if state not in VOIDABLE_STATES:
        raise HTTPException(status_code=409, detail=f"Cannot void transmittal in state={state}")

    voided_by = (user.full_name or user.email or "").strip() or "Unknown User"
    voided_at = datetime.utcnow()
    _set_transmittal_state(
        tr,
        STATE_VOID,
        void_reason=reason,
        voided_by=voided_by,
        voided_at=voided_at,
    )
    db.commit()
    return {
        "ok": True,
        "id": tr.id,
        "status": STATE_VOID,
        "void_reason": reason,
        "voided_by": voided_by,
        "voided_at": voided_at,
        "message": "Transmittal voided",
    }


@router.get("/{transmittal_id}/print-preview", response_class=HTMLResponse)
def print_preview_transmittal(
    transmittal_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("transmittal:read")),
):
    tr = db.query(Transmittal).filter(Transmittal.id == transmittal_id).first()
    if not tr:
        raise HTTPException(status_code=404, detail="Transmittal not found")
    enforce_scope_access(db, user, project_code=tr.project_code)
    _ensure_transmittal_e_copy_public_shares(db, user, tr)
    return HTMLResponse(_render_transmittal_print_html(db, tr))


@router.get("/{transmittal_id}/download-cover")
def download_cover_sheet(
    transmittal_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("transmittal:read")),
):
    tr = db.query(Transmittal).filter(Transmittal.id == transmittal_id).first()
    if not tr:
        raise HTTPException(status_code=404, detail="Transmittal not found")
    enforce_scope_access(db, user, project_code=tr.project_code)
    _ensure_transmittal_e_copy_public_shares(db, user, tr)
    state_record = _get_transmittal_state_record(tr)
    state = state_record["status"]
    watermark_text = None
    if state == STATE_DRAFT:
        watermark_text = "DRAFT - NOT ISSUED"
    elif state == STATE_VOID:
        watermark_text = "VOID"

    pdf_buffer = generate_transmittal_pdf(
        _build_transmittal_pdf_payload(db, tr),
        project_name=f"Project {tr.project_code}",
        watermark_text=watermark_text,
    )
    filename = f"Transmittal_{tr.id}.pdf"

    return StreamingResponse(
        pdf_buffer,
        media_type="application/pdf",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


@router.get("/{transmittal_id}/download-package")
def download_transmittal_package(
    transmittal_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("transmittal:read")),
):
    tr = db.query(Transmittal).filter(Transmittal.id == transmittal_id).first()
    if not tr:
        raise HTTPException(status_code=404, detail="Transmittal not found")
    enforce_scope_access(db, user, project_code=tr.project_code)
    _ensure_transmittal_e_copy_public_shares(db, user, tr)
    package_file = _build_transmittal_package_zip(db, tr)
    filename = f"Transmittal_{_zip_safe_segment(tr.id, 'transmittal')}_package.zip"

    def file_iterator():
        try:
            while True:
                chunk = package_file.read(ZIP_CHUNK_SIZE)
                if not chunk:
                    break
                yield chunk
        finally:
            package_file.close()

    return StreamingResponse(
        file_iterator(),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/stats/summary")
def get_transmittal_stats(
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("transmittal:read")),
):
    return transmittal_stats_summary(db, user)
