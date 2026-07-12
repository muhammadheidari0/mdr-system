from __future__ import annotations

from html import escape as html_escape
from io import BytesIO
import os
from datetime import date, datetime, time as dt_time
from pathlib import Path
from typing import Any, Optional
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile, status
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials
from pydantic import BaseModel, Field
from sqlalchemy import and_, func, inspect, or_
from sqlalchemy.orm import Session, joinedload, load_only, selectinload

from app.api.dependencies import (
    User,
    apply_organization_query_filters,
    apply_scope_query_filters,
    enforce_organization_access,
    enforce_scope_access,
    get_db,
    get_current_user,
    has_permission_for_user,
    require_permission,
)
from app.core.organizations import OrganizationType
from app.db.models import (
    Block,
    CommItem,
    Discipline,
    Level,
    Organization,
    OrganizationContract,
    PermitQcPermit,
    Project,
    SiteLog,
    SiteLogActivityCatalog,
    SiteLogActivityPmsMapping,
    SiteLogActivityPmsStep,
    SiteLogActivityRow,
    SiteLogAttachment,
    SiteLogAttachmentRow,
    SiteLogAttachmentTypeCatalog,
    SiteLogComment,
    SiteLogEquipmentCatalog,
    SiteLogEquipmentRow,
    SiteLogEquipmentStatusCatalog,
    SiteLogIssueTypeCatalog,
    SiteLogIssueRow,
    SiteLogLocationCatalog,
    SiteLogManpowerRow,
    SiteLogMaterialCatalog,
    SiteLogMaterialRow,
    SiteLogRoleCatalog,
    SiteLogSequence,
    SiteLogShiftCatalog,
    SiteLogStatusLog,
    SiteLogUnitCatalog,
    SiteLogWeatherCatalog,
    SiteLogWorkSectionCatalog,
    SiteLogWorkflowStatus,
    TechDetail,
    User as DbUser,
)
from app.services.access_control import resolve_effective_access
from app.services.folder_service import safe_name
from app.services.nextcloud_adapter import NextcloudAdapter
from app.services.power_bi_tokens import (
    POWER_BI_SITE_LOG_SCOPE,
    PowerBiReportAccess,
    is_power_bi_token_value,
    resolve_power_bi_report_access,
)
from app.services.site_log_list_payload import serialize_site_log_list_row, site_log_list_counts
from app.services.site_log_legacy_reports import (
    build_site_log_progress_report,
    build_site_log_variance_report,
    build_site_log_volume_report,
)
from app.services.site_log_report_payload import build_site_log_table_payload
from app.services.site_log_report_table import (
    normalize_site_log_report_csv_format,
    site_log_report_csv_bytes,
    site_log_report_csv_filename,
    site_log_report_csv_headers,
)
from app.services.storage import StorageManager
from app.services.storage_policy import get_storage_integrations
from app.services.storage_sync import resolve_nextcloud_runtime


router = APIRouter(prefix="/site-logs", tags=["Site Logs"])

LOG_TYPES = {"DAILY", "WEEKLY", "SAFETY_INCIDENT"}
STATUSES = {"DRAFT", "SUBMITTED", "RETURNED", "VERIFIED"}
WORK_STATUSES = {"ACTIVE", "HOLIDAY", "INACTIVE"}
ISSUE_REVIEW_STATUSES = {"PENDING", "APPROVED", "REJECTED"}
SECTIONS = {"GENERAL", "MANPOWER", "EQUIPMENT", "ACTIVITY", "MATERIAL", "ISSUE", "REPORT_ATTACHMENT"}
FILE_KINDS = {"pdf", "native", "attachment"}
LOG_TYPE_LABELS = {"DAILY": "روزانه", "WEEKLY": "هفتگی", "SAFETY_INCIDENT": "حادثه ایمنی"}
STATUS_LABELS = {"DRAFT": "پیش‌نویس", "SUBMITTED": "ارسال‌شده", "RETURNED": "برگشت‌شده", "VERIFIED": "تاییدشده"}
WORK_STATUS_LABELS = {"ACTIVE": "فعال", "HOLIDAY": "تعطیل", "INACTIVE": "غیرفعال"}

def _extract_bearer_token(request: Request) -> str:
    auth_header = str(request.headers.get("authorization") or "").strip()
    if auth_header.lower().startswith("bearer "):
        return auth_header.split(" ", 1)[1].strip()
    return ""


def _request_client_ip(request: Request) -> str:
    forwarded = str(request.headers.get("x-forwarded-for") or "").strip()
    if forwarded:
        return forwarded.split(",", 1)[0].strip()
    client = getattr(request, "client", None)
    return str(getattr(client, "host", "") or "").strip()


def _site_log_csv_report_reader(
    request: Request,
    db: Session = Depends(get_db),
) -> User | PowerBiReportAccess:
    token = _extract_bearer_token(request)
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing bearer token",
            headers={"WWW-Authenticate": "Bearer"},
        )

    jwt_error: HTTPException | None = None
    try:
        user = get_current_user(
            request,
            HTTPAuthorizationCredentials(scheme="Bearer", credentials=token),
            db,
        )
        if not has_permission_for_user(db, user, POWER_BI_SITE_LOG_SCOPE):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Access denied. Missing permission: {POWER_BI_SITE_LOG_SCOPE}",
            )
        return user
    except HTTPException as exc:
        jwt_error = exc

    if is_power_bi_token_value(token):
        _, access = resolve_power_bi_report_access(
            db,
            token_value=token,
            client_ip=_request_client_ip(request),
            required_scope=POWER_BI_SITE_LOG_SCOPE,
        )
        return access

    raise jwt_error or HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )


def _norm(value: Any) -> str:
    return str(value or "").strip()


def _upper(value: Any) -> str:
    return _norm(value).upper()


def _material_catalog_has_excel_columns(db: Session) -> bool:
    try:
        columns = {column["name"] for column in inspect(db.get_bind()).get_columns("site_log_material_catalog")}
    except Exception:
        return False
    return {"category", "main_group", "subgroup", "unit"}.issubset(columns)


def _material_catalog_query(db: Session):
    if _material_catalog_has_excel_columns(db):
        return db.query(SiteLogMaterialCatalog)
    return db.query(SiteLogMaterialCatalog).options(
        load_only(
            SiteLogMaterialCatalog.id,
            SiteLogMaterialCatalog.code,
            SiteLogMaterialCatalog.label,
            SiteLogMaterialCatalog.sort_order,
            SiteLogMaterialCatalog.is_active,
        )
    )


def _to_iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _to_day_start(value: date | datetime | None) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        row = value
    else:
        row = datetime.combine(value, dt_time.min)
    return row.replace(hour=0, minute=0, second=0, microsecond=0, tzinfo=None)


def _parse_query_day(value: str | None, field_name: str) -> datetime | None:
    raw = _norm(value)
    if not raw:
        return None
    try:
        if "T" in raw:
            return _to_day_start(datetime.fromisoformat(raw.replace("Z", "+00:00")))
        return _to_day_start(date.fromisoformat(raw[:10]))
    except Exception:
        raise HTTPException(status_code=400, detail=f"Invalid {field_name}. Use YYYY-MM-DD.")


def _to_int(value: Any) -> int | None:
    if value is None:
        return None
    try:
        parsed = int(value)
    except Exception:
        return None
    return parsed if parsed >= 0 else None


def _to_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        parsed = float(value)
    except Exception:
        return None
    return parsed if parsed >= 0 else None


def _compose_summary_text(
    current_work_summary: str | None,
    next_plan_summary: str | None,
    legacy_summary: str | None = None,
) -> str | None:
    current = _norm(current_work_summary)
    next_plan = _norm(next_plan_summary)
    if current or next_plan:
        parts: list[str] = []
        if current:
            parts.append(f"کارهای در حال انجام: {current}")
        if next_plan:
            parts.append(f"برنامه بعدی: {next_plan}")
        return "\n".join(parts)
    return _norm(legacy_summary) or None


def _normalize_log_type(value: str | None) -> str:
    code = _upper(value)
    if code not in LOG_TYPES:
        raise HTTPException(status_code=400, detail=f"Unsupported log_type: {value}")
    return code


def _normalize_status(value: str | None, default: str = "DRAFT") -> str:
    code = _upper(value) or _upper(default)
    if code not in STATUSES:
        raise HTTPException(status_code=400, detail=f"Unsupported status_code: {value}")
    return code


def _normalize_work_status(value: str | None, default: str = "ACTIVE") -> str:
    code = _upper(value) or _upper(default)
    if code not in WORK_STATUSES:
        raise HTTPException(status_code=400, detail=f"Unsupported work_status: {value}")
    return code


def _normalize_issue_review_status(value: str | None) -> str | None:
    code = _upper(value)
    if not code:
        return None
    if code not in ISSUE_REVIEW_STATUSES:
        raise HTTPException(status_code=400, detail=f"Unsupported issue review_status: {value}")
    return code


def _safe_work_status(value: str | None, default: str = "ACTIVE") -> str:
    try:
        return _normalize_work_status(value, default)
    except HTTPException:
        return _upper(default) if _upper(default) in WORK_STATUSES else "ACTIVE"


def _normalize_section(value: str | None) -> str:
    code = _upper(value) or "GENERAL"
    if code not in SECTIONS:
        raise HTTPException(status_code=400, detail=f"Unsupported section_code: {value}")
    return code


def _normalize_file_kind(value: str | None) -> str:
    code = _norm(value).lower() or "attachment"
    if code not in FILE_KINDS:
        raise HTTPException(status_code=400, detail=f"Unsupported file_kind: {value}")
    return code


def _is_admin(user: User) -> bool:
    return bool(resolve_effective_access(user).is_system_admin)


def _category(user: User) -> str:
    return str(resolve_effective_access(user).permission_category or "").strip().lower()


def _require_contractor_flow(user: User) -> None:
    if _is_admin(user):
        return
    if _category(user) == OrganizationType.CONSULTANT.value:
        raise HTTPException(status_code=403, detail="Consultant users cannot create or submit site logs.")


def _require_consultant_flow(user: User) -> None:
    if _is_admin(user):
        return
    if _category(user) != OrganizationType.CONSULTANT.value:
        raise HTTPException(status_code=403, detail="Only consultant users can verify site logs.")


def _enforce_editable_draft(row: SiteLog, user: User) -> None:
    if _is_admin(user):
        return
    status = _upper(row.status_code)
    if status == "VERIFIED":
        raise HTTPException(status_code=409, detail="Verified site logs are read-only.")
    if status not in {"DRAFT", "RETURNED"}:
        raise HTTPException(status_code=409, detail="Only DRAFT or RETURNED site logs can be edited.")


def _enforce_not_verified_for_write(row: SiteLog, user: User) -> None:
    if _is_admin(user):
        return
    if _upper(row.status_code) == "VERIFIED":
        raise HTTPException(status_code=409, detail="Verified site logs are read-only.")


def _load_log_or_404(db: Session, log_id: int) -> SiteLog:
    row = (
        db.query(SiteLog)
        .options(
            joinedload(SiteLog.organization),
            joinedload(SiteLog.organization_contract).joinedload(OrganizationContract.block),
            joinedload(SiteLog.created_by),
            joinedload(SiteLog.submitted_by),
            joinedload(SiteLog.verified_by),
            selectinload(SiteLog.manpower_rows),
            selectinload(SiteLog.equipment_rows),
            selectinload(SiteLog.activity_rows),
            selectinload(SiteLog.material_rows),
            selectinload(SiteLog.issue_rows).selectinload(SiteLogIssueRow.reviewed_by_user),
            selectinload(SiteLog.attachment_rows).selectinload(SiteLogAttachmentRow.linked_attachment),
            selectinload(SiteLog.attachments).selectinload(SiteLogAttachment.uploaded_by),
            selectinload(SiteLog.status_logs).selectinload(SiteLogStatusLog.changed_by),
            selectinload(SiteLog.comments).selectinload(SiteLogComment.created_by),
        )
        .filter(SiteLog.id == log_id)
        .first()
    )
    if not row:
        raise HTTPException(status_code=404, detail="Site log not found")
    return row


def _load_attachment_or_404(db: Session, attachment_id: int) -> SiteLogAttachment:
    row = (
        db.query(SiteLogAttachment)
        .options(joinedload(SiteLogAttachment.uploaded_by))
        .filter(SiteLogAttachment.id == attachment_id)
        .first()
    )
    if not row:
        raise HTTPException(status_code=404, detail="Attachment not found")
    return row

def _enforce_log_scope(db: Session, user: User, row: SiteLog) -> None:
    enforce_scope_access(
        db,
        user,
        project_code=row.project_code,
    )
    enforce_organization_access(db, user, organization_id=row.organization_id)


def _check_project_exists(db: Session, project_code: str) -> None:
    if not db.query(Project.code).filter(Project.code == _upper(project_code)).first():
        raise HTTPException(status_code=404, detail="Project not found")


def _check_optional_discipline(db: Session, discipline_code: str | None) -> None:
    code = _upper(discipline_code)
    if not code:
        return
    if not db.query(Discipline.code).filter(Discipline.code == code).first():
        raise HTTPException(status_code=404, detail="Discipline not found")


def _check_optional_org(db: Session, org_id: int | None) -> None:
    if not org_id:
        return
    if not db.query(Organization.id).filter(Organization.id == int(org_id)).first():
        raise HTTPException(status_code=404, detail=f"Organization not found: {org_id}")


def _load_contract_or_404(db: Session, contract_id: int) -> OrganizationContract:
    row = (
        db.query(OrganizationContract)
        .options(joinedload(OrganizationContract.block))
        .filter(OrganizationContract.id == int(contract_id))
        .first()
    )
    if not row:
        raise HTTPException(status_code=404, detail=f"Organization contract not found: {contract_id}")
    return row


def _check_optional_org_contract(db: Session, contract_id: int | None, organization_id: int | None = None) -> OrganizationContract | None:
    if not contract_id:
        return None
    contract = _load_contract_or_404(db, int(contract_id))
    if organization_id and int(contract.organization_id or 0) != int(organization_id):
        raise HTTPException(status_code=400, detail="Selected contract does not belong to the organization.")
    return contract


def _check_optional_user(db: Session, user_id: int | None) -> None:
    if not user_id:
        return
    if not db.query(DbUser.id).filter(DbUser.id == int(user_id)).first():
        raise HTTPException(status_code=404, detail=f"User not found: {user_id}")


def _choice_label_map(db: Session, model: Any) -> dict[str, str]:
    rows = db.query(model).all()
    return {_upper(getattr(row, "code", None)): _norm(getattr(row, "label", None)) for row in rows if _upper(getattr(row, "code", None))}


def _site_log_material_metadata(db: Session) -> dict[str, dict[str, str | None]]:
    if not _material_catalog_has_excel_columns(db):
        return {}
    rows = _material_catalog_query(db).all()
    return {
        _upper(row.code): {
            "category": _norm(getattr(row, "category", None)) or None,
            "main_group": _norm(getattr(row, "main_group", None)) or None,
            "technical_specs": _norm(getattr(row, "subgroup", None)) or None,
        }
        for row in rows
        if _upper(row.code)
    }


def _site_log_choice_labels(db: Session, *, include_material_meta: bool = False) -> dict[str, dict[str, Any]]:
    labels: dict[str, dict[str, Any]] = {
        "shift": _choice_label_map(db, SiteLogShiftCatalog),
        "weather": _choice_label_map(db, SiteLogWeatherCatalog),
        "issue_type": _choice_label_map(db, SiteLogIssueTypeCatalog),
    }
    if include_material_meta:
        labels["material_meta"] = _site_log_material_metadata(db)
    return labels


def _choice_label(labels: dict[str, dict[str, str]] | None, catalog_type: str, code: Any) -> str | None:
    value = _upper(code)
    if not value:
        return None
    return (labels or {}).get(catalog_type, {}).get(value) or value


def _validate_active_choice_code(
    db: Session,
    model: Any,
    value: Any,
    field_name: str,
    *,
    previous_value: Any = None,
    allow_unchanged_legacy: bool = False,
) -> str | None:
    code = _upper(value)
    if not code:
        return None
    previous_code = _upper(previous_value)
    if allow_unchanged_legacy and previous_code and code == previous_code:
        return code
    exists = (
        db.query(model.id)
        .filter(func.upper(model.code) == code, model.is_active == True)
        .first()
    )
    if not exists:
        raise HTTPException(status_code=400, detail=f"Invalid {field_name}: {code}")
    return code


def _next_log_no(db: Session, *, project_code: str, log_type: str, log_date: datetime) -> str:
    pcode = _upper(project_code)
    ltype = _upper(log_type)
    day = _to_day_start(log_date)
    if not day:
        raise HTTPException(status_code=400, detail="log_date is required")
    seq = (
        db.query(SiteLogSequence)
        .filter(
            SiteLogSequence.project_code == pcode,
            SiteLogSequence.log_type == ltype,
            SiteLogSequence.log_date == day,
        )
        .with_for_update()
        .first()
    )
    if seq:
        value = int(seq.next_value or 1)
        seq.next_value = value + 1
        seq.updated_at = datetime.utcnow()
        return f"{pcode}-SLOG-{ltype}-{day.strftime('%Y%m%d')}-{value:04d}"
    db.add(
        SiteLogSequence(
            project_code=pcode,
            log_type=ltype,
            log_date=day,
            next_value=2,
            updated_at=datetime.utcnow(),
        )
    )
    return f"{pcode}-SLOG-{ltype}-{day.strftime('%Y%m%d')}-0001"


def _record_status(db: Session, *, site_log_id: int, from_status: str | None, to_status: str, user_id: int | None, note: str | None = None) -> None:
    db.add(
        SiteLogStatusLog(
            site_log_id=site_log_id,
            from_status=_upper(from_status) or None,
            to_status=_upper(to_status),
            changed_by_id=user_id,
            changed_at=datetime.utcnow(),
            note=_norm(note) or None,
        )
    )


def _storage_dir(db: Session, row: SiteLog, section_code: str, file_kind: str) -> Path:
    storage_manager = StorageManager(db)
    base = storage_manager.get_site_log_base_path()
    section = {
        "GENERAL": "General",
        "MANPOWER": "Manpower",
        "EQUIPMENT": "Equipment",
        "ACTIVITY": "Activity",
        "MATERIAL": "Materials",
        "ISSUE": "Issues",
        "REPORT_ATTACHMENT": "ReportAttachments",
    }.get(_upper(section_code), "General")
    kind = {"pdf": "PDF", "native": "Native", "attachment": "Attachment"}.get(file_kind, "Attachment")
    slug = safe_name(row.log_no or f"SLOG-{row.id}")
    path = base / "site_logs" / slug / section / kind
    if not storage_manager._is_webdav_primary_mode():
        path.mkdir(parents=True, exist_ok=True)
    return path


def _nextcloud_adapter_for_webdav(db: Session) -> NextcloudAdapter:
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


def _download_webdav_attachment(
    db: Session,
    row: SiteLogAttachment,
    content_disposition_type: str = "attachment",
    media_type_override: str | None = None,
) -> StreamingResponse:
    stored_path = str(row.stored_path or "").strip()
    remote_path = stored_path.replace("webdav://", "", 1)
    adapter = _nextcloud_adapter_for_webdav(db)
    if not adapter.file_exists(remote_path):
        raise HTTPException(status_code=404, detail="Attachment file not found")
    filename = safe_name(row.file_name or f"attachment-{row.id}") or f"attachment-{row.id}"
    media_type = media_type_override or _norm(row.detected_mime or row.mime_type) or "application/octet-stream"
    return StreamingResponse(
        adapter.download_file_stream(remote_path),
        media_type=media_type,
        headers={"Content-Disposition": f'{content_disposition_type}; filename="{filename}"'},
    )


def _serve_attachment_file(
    db: Session,
    row: SiteLogAttachment,
    content_disposition_type: str = "attachment",
    media_type_override: str | None = None,
):
    if str(row.stored_path or "").strip().startswith("webdav://"):
        return _download_webdav_attachment(db, row, content_disposition_type, media_type_override)
    path = Path(row.stored_path)
    if not path.exists():
        raise HTTPException(status_code=404, detail="Attachment file not found")
    return FileResponse(
        path=str(path),
        filename=row.file_name,
        media_type=media_type_override or row.detected_mime or row.mime_type,
        content_disposition_type=content_disposition_type,
    )


def _attachment_preview_media_type(row: SiteLogAttachment) -> str | None:
    raw_mimes = [
        str(row.detected_mime or "").split(";", 1)[0].strip().lower(),
        str(row.mime_type or "").split(";", 1)[0].strip().lower(),
    ]
    for mime in raw_mimes:
        if mime in {"application/pdf", "application/x-pdf"}:
            return "application/pdf"
        if mime.startswith("image/"):
            return mime
    ext = Path(str(row.file_name or "")).suffix.lower()
    if ext == ".pdf":
        return "application/pdf"
    return {
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".gif": "image/gif",
        ".webp": "image/webp",
        ".bmp": "image/bmp",
    }.get(ext)


def _delete_stored_attachment_file(db: Session, stored_path: str) -> None:
    raw_path = str(stored_path or "").strip()
    if not raw_path:
        return
    if raw_path.startswith("webdav://"):
        try:
            adapter = _nextcloud_adapter_for_webdav(db)
            adapter.delete_file(raw_path.replace("webdav://", "", 1))
        except Exception:
            pass
        return

    path = Path(raw_path)
    try:
        if path.exists():
            os.remove(path)
    except Exception:
        pass


def _has_verified_payload(
    manpower: list[dict[str, Any]],
    equipment: list[dict[str, Any]],
    activity: list[dict[str, Any]],
    issue: list[dict[str, Any]] | None = None,
) -> bool:
    return any(
        (row.get("verified_count") is not None or row.get("verified_hours") is not None) for row in manpower
    ) or any(
        (row.get("verified_count") is not None or row.get("verified_status") or row.get("verified_hours") is not None)
        for row in equipment
    ) or any(
        (
            row.get("verified_progress_pct") is not None
            or _norm(row.get("supervisor_pms_step_code"))
            or _norm(row.get("supervisor_pms_step_title"))
            or row.get("supervisor_pms_step_weight_pct") is not None
        )
        for row in activity
    ) or any(
        (row.get("review_status") or row.get("review_note")) for row in (issue or [])
    )


def _verified_payload_value_is_present(field_name: str, value: Any) -> bool:
    if field_name in {"verified_status", "review_status", "review_note", "supervisor_pms_step_code", "supervisor_pms_step_title"}:
        return bool(_norm(value))
    return value is not None


def _verified_payload_value_matches(field_name: str, payload_value: Any, current_value: Any) -> bool:
    if field_name in {"verified_status", "review_status", "supervisor_pms_step_code"}:
        return _upper(payload_value) == _upper(current_value)
    if field_name in {"review_note", "supervisor_pms_step_title"}:
        return _norm(payload_value) == _norm(current_value)
    left = _to_float(payload_value)
    right = _to_float(current_value)
    if left is None or right is None:
        return left is None and right is None
    return abs(left - right) < 0.000001


def _matching_existing_row(existing_rows: list[Any], payload: dict[str, Any]) -> Any | None:
    payload_id = _to_int(payload.get("id"))
    if payload_id:
        for row in existing_rows:
            if int(getattr(row, "id", 0) or 0) == payload_id:
                return row
    sort_order = _to_int(payload.get("sort_order"))
    if sort_order is not None:
        for row in existing_rows:
            if int(getattr(row, "sort_order", 0) or 0) == sort_order:
                return row
    return None


def _has_changed_verified_payload(
    existing_rows: list[Any],
    payload_rows: list[dict[str, Any]],
    field_names: tuple[str, ...],
) -> bool:
    current_rows = list(existing_rows or [])
    for payload in payload_rows or []:
        present_fields = [
            field_name
            for field_name in field_names
            if _verified_payload_value_is_present(field_name, payload.get(field_name))
        ]
        if not present_fields:
            continue
        target = _matching_existing_row(current_rows, payload)
        if target is None:
            return True
        for field_name in present_fields:
            if not _verified_payload_value_matches(field_name, payload.get(field_name), getattr(target, field_name, None)):
                return True
    return False


def _has_forbidden_contractor_verified_payload(
    row: SiteLog,
    manpower: list[dict[str, Any]],
    equipment: list[dict[str, Any]],
    activity: list[dict[str, Any]],
    issue: list[dict[str, Any]] | None = None,
) -> bool:
    return (
        _has_changed_verified_payload(list(row.manpower_rows or []), manpower, ("verified_count", "verified_hours"))
        or _has_changed_verified_payload(
            list(row.equipment_rows or []),
            equipment,
            ("verified_count", "verified_status", "verified_hours"),
        )
        or _has_changed_verified_payload(
            list(row.activity_rows or []),
            activity,
            (
                "verified_progress_pct",
                "supervisor_pms_step_code",
                "supervisor_pms_step_title",
                "supervisor_pms_step_weight_pct",
            ),
        )
        or _has_changed_verified_payload(list(row.issue_rows or []), issue or [], ("review_status", "review_note"))
    )


def _has_rows(row: SiteLog) -> bool:
    return bool(
        row.manpower_rows
        or row.equipment_rows
        or row.activity_rows
        or row.material_rows
        or row.issue_rows
        or row.attachment_rows
    )


def _has_verified_values(row: SiteLog) -> bool:
    return any((x.verified_count is not None or x.verified_hours is not None) for x in row.manpower_rows) or any(
        (x.verified_count is not None or _norm(x.verified_status) or x.verified_hours is not None) for x in row.equipment_rows
    ) or any((x.verified_progress_pct is not None) for x in row.activity_rows) or any(
        (_norm(getattr(x, "review_status", None)) or _norm(getattr(x, "review_note", None))) for x in row.issue_rows
    )


def _latest_consultant_review_note(row: SiteLog) -> str | None:
    status = _upper(row.status_code)
    if status == "VERIFIED":
        target_statuses = {"VERIFIED"}
    elif status == "RETURNED":
        target_statuses = {"RETURNED"}
    else:
        return None
    for item in sorted(row.status_logs or [], key=lambda value: (value.changed_at or datetime.min, value.id or 0), reverse=True):
        if _upper(item.to_status) in target_statuses and _norm(item.note):
            return _norm(item.note)
    return None


def _review_draft_comments(row: SiteLog) -> list[SiteLogComment]:
    return [item for item in (row.comments or []) if _upper(item.comment_type) == "REVIEW_DRAFT"]


def _latest_review_draft_comment(row: SiteLog) -> SiteLogComment | None:
    drafts = _review_draft_comments(row)
    if not drafts:
        return None
    return sorted(drafts, key=lambda value: (value.created_at or datetime.min, value.id or 0), reverse=True)[0]


def _latest_review_draft_note(row: SiteLog) -> str | None:
    draft = _latest_review_draft_comment(row)
    if not draft:
        return None
    return _norm(draft.comment_text) or None


def _clear_extra_review_drafts(db: Session, row: SiteLog, keep: SiteLogComment | None = None) -> None:
    keep_id = int(getattr(keep, "id", 0) or 0)
    for item in _review_draft_comments(row):
        if keep_id and int(item.id or 0) == keep_id:
            continue
        db.delete(item)


def _save_review_draft_note(db: Session, row: SiteLog, note: str | None, user_id: int | None) -> None:
    text = _norm(note)
    draft = _latest_review_draft_comment(row)
    if not text:
        _clear_extra_review_drafts(db, row)
        return
    if draft:
        draft.comment_text = text
        draft.created_by_id = user_id
        draft.created_at = datetime.utcnow()
        _clear_extra_review_drafts(db, row, keep=draft)
    else:
        db.add(SiteLogComment(site_log_id=row.id, comment_text=text, comment_type="review_draft", created_by_id=user_id, created_at=datetime.utcnow()))


def _finalize_review_note_comment(db: Session, row: SiteLog, note: str | None, comment_type: str, user_id: int | None) -> str | None:
    text = _norm(note) or _latest_review_draft_note(row)
    draft = _latest_review_draft_comment(row)
    if text:
        if draft:
            draft.comment_text = text
            draft.comment_type = comment_type
            draft.created_by_id = user_id
            draft.created_at = datetime.utcnow()
            _clear_extra_review_drafts(db, row, keep=draft)
        else:
            db.add(SiteLogComment(site_log_id=row.id, comment_text=text, comment_type=comment_type, created_by_id=user_id, created_at=datetime.utcnow()))
    else:
        _clear_extra_review_drafts(db, row)
    return text or None


def _serialize(row: SiteLog, include_rows: bool = False, catalog_labels: dict[str, dict[str, str]] | None = None) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "id": row.id,
        "log_no": row.log_no,
        "log_type": row.log_type,
        "project_code": row.project_code,
        "discipline_code": row.discipline_code,
        "organization_id": row.organization_id,
        "organization_name": row.organization.name if row.organization else None,
        "organization_contract_id": row.organization_contract_id,
        "log_date": _to_iso(row.log_date),
        "work_status": _safe_work_status(row.work_status),
        "work_status_label": WORK_STATUS_LABELS.get(_safe_work_status(row.work_status), row.work_status),
        "shift": row.shift,
        "shift_label": _choice_label(catalog_labels, "shift", row.shift),
        "contract_number": row.contract_number,
        "contract_subject": row.contract_subject,
        "contract_block": row.contract_block,
        "qc_test_count": row.qc_test_count,
        "qc_inspection_count": row.qc_inspection_count,
        "qc_open_ncr_count": row.qc_open_ncr_count,
        "qc_open_punch_count": row.qc_open_punch_count,
        "qc_summary_note": row.qc_summary_note,
        "qc_snapshot_at": _to_iso(row.qc_snapshot_at),
        "weather": row.weather,
        "weather_label": _choice_label(catalog_labels, "weather", row.weather),
        "summary": row.summary,
        "current_work_summary": row.current_work_summary,
        "next_plan_summary": row.next_plan_summary,
        "consultant_review_note": _latest_consultant_review_note(row),
        "consultant_review_draft_note": _latest_review_draft_note(row),
        "status_code": row.status_code,
        "created_by_id": row.created_by_id,
        "created_by_name": row.created_by.full_name if row.created_by else None,
        "submitted_by_id": row.submitted_by_id,
        "submitted_by_name": row.submitted_by.full_name if row.submitted_by else None,
        "submitted_at": _to_iso(row.submitted_at),
        "verified_by_id": row.verified_by_id,
        "verified_by_name": row.verified_by.full_name if row.verified_by else None,
        "verified_at": _to_iso(row.verified_at),
        "created_at": _to_iso(row.created_at),
        "updated_at": _to_iso(row.updated_at),
        "manpower_count": len(row.manpower_rows or []),
        "equipment_count": len(row.equipment_rows or []),
        "activity_count": len(row.activity_rows or []),
        "material_count": len(row.material_rows or []),
        "issue_count": len(row.issue_rows or []),
        "attachment_row_count": len(row.attachment_rows or []),
    }
    if include_rows:
        attachments_by_section_row_id: dict[tuple[str, int], list[SiteLogAttachment]] = {}
        for attachment in sorted(row.attachments or [], key=lambda v: (v.uploaded_at or datetime.min, v.id or 0)):
            section_code = _upper(attachment.section_code)
            row_id = _to_int(attachment.row_id)
            if not row_id:
                continue
            attachments_by_section_row_id.setdefault((section_code, row_id), []).append(attachment)

        payload["manpower_rows"] = [
            {
                "id": x.id,
                "role_code": x.role_code,
                "role_label": x.role_label,
                "work_section_label": x.work_section_label,
                "work_block": getattr(x, "work_block", None),
                "work_location": x.work_location,
                "work_floor": x.work_floor,
                "claimed_count": x.claimed_count,
                "claimed_hours": x.claimed_hours,
                "verified_count": x.verified_count,
                "verified_hours": x.verified_hours,
                "note": x.note,
                "sort_order": x.sort_order,
                "attachment_files": _row_attachment_payload(attachments_by_section_row_id, "MANPOWER", x.sort_order, x.id),
            }
            for x in sorted(row.manpower_rows, key=lambda v: (v.sort_order or 0, v.id or 0))
        ]
        payload["equipment_rows"] = [
            {
                "id": x.id,
                "equipment_code": x.equipment_code,
                "equipment_label": x.equipment_label,
                "work_block": getattr(x, "work_block", None),
                "work_location": x.work_location,
                "work_floor": x.work_floor,
                "claimed_count": x.claimed_count,
                "claimed_status": x.claimed_status,
                "claimed_hours": x.claimed_hours,
                "verified_count": x.verified_count,
                "verified_status": x.verified_status,
                "verified_hours": x.verified_hours,
                "note": x.note,
                "sort_order": x.sort_order,
                "attachment_files": _row_attachment_payload(attachments_by_section_row_id, "EQUIPMENT", x.sort_order, x.id),
            }
            for x in sorted(row.equipment_rows, key=lambda v: (v.sort_order or 0, v.id or 0))
        ]
        payload["activity_rows"] = [
            {
                "id": x.id,
                "activity_code": x.activity_code,
                "activity_title": x.activity_title,
                "source_system": x.source_system,
                "external_ref": x.external_ref,
                "claimed_progress_pct": x.claimed_progress_pct,
                "verified_progress_pct": x.verified_progress_pct,
                "block": getattr(x, "block", None),
                "location": x.location,
                "floor": x.floor,
                "unit": x.unit,
                "personnel_count": x.personnel_count,
                "pms_mapping_id": x.pms_mapping_id,
                "pms_template_code": x.pms_template_code,
                "pms_template_title": x.pms_template_title,
                "pms_template_version": x.pms_template_version,
                "pms_step_code": x.pms_step_code,
                "pms_step_title": x.pms_step_title,
                "pms_step_weight_pct": x.pms_step_weight_pct,
                "supervisor_pms_step_code": getattr(x, "supervisor_pms_step_code", None),
                "supervisor_pms_step_title": getattr(x, "supervisor_pms_step_title", None),
                "supervisor_pms_step_weight_pct": getattr(x, "supervisor_pms_step_weight_pct", None),
                "today_quantity": x.today_quantity,
                "cumulative_quantity": x.cumulative_quantity,
                "supervisor_today_quantity": getattr(x, "supervisor_today_quantity", None),
                "supervisor_cumulative_quantity": getattr(x, "supervisor_cumulative_quantity", None),
                "supervisor_unit": getattr(x, "supervisor_unit", None),
                "qc_status": getattr(x, "qc_status", None),
                "qc_at": _to_iso(getattr(x, "qc_at", None)),
                "qc_by_user_id": getattr(x, "qc_by_user_id", None),
                "qc_note": getattr(x, "qc_note", None),
                "measurement_status": getattr(x, "measurement_status", None),
                "measurement_updated_at": _to_iso(getattr(x, "measurement_updated_at", None)),
                "measurement_updated_by_user_id": getattr(x, "measurement_updated_by_user_id", None),
                "activity_status": x.activity_status,
                "stop_reason": x.stop_reason,
                "note": x.note,
                "sort_order": x.sort_order,
                "attachment_files": _row_attachment_payload(attachments_by_section_row_id, "ACTIVITY", x.sort_order, x.id),
            }
            for x in sorted(row.activity_rows, key=lambda v: (v.sort_order or 0, v.id or 0))
        ]
        payload["material_rows"] = [
            {
                "id": x.id,
                "material_code": x.material_code,
                "title": x.title,
                "consumption_block": getattr(x, "consumption_block", None),
                "consumption_location": x.consumption_location,
                "consumption_floor": x.consumption_floor,
                "unit": x.unit,
                "incoming_quantity": x.incoming_quantity,
                "consumed_quantity": x.consumed_quantity,
                "cumulative_quantity": x.cumulative_quantity,
                "note": x.note,
                "sort_order": x.sort_order,
                "attachment_files": _row_attachment_payload(attachments_by_section_row_id, "MATERIAL", x.sort_order, x.id),
            }
            for x in sorted(row.material_rows, key=lambda v: (v.sort_order or 0, v.id or 0))
        ]
        payload["issue_rows"] = [
            {
                "id": x.id,
                "issue_type": x.issue_type,
                "issue_type_label": _choice_label(catalog_labels, "issue_type", x.issue_type),
                "description": x.description,
                "responsible_party": x.responsible_party,
                "due_date": _to_iso(x.due_date),
                "status": x.status,
                "note": x.note,
                "review_status": getattr(x, "review_status", None),
                "review_note": getattr(x, "review_note", None),
                "reviewed_by_user_id": getattr(x, "reviewed_by_user_id", None),
                "reviewed_by_name": getattr(getattr(x, "reviewed_by_user", None), "full_name", None)
                or getattr(getattr(x, "reviewed_by_user", None), "username", None),
                "reviewed_at": _to_iso(getattr(x, "reviewed_at", None)),
                "sort_order": x.sort_order,
                "attachment_files": _row_attachment_payload(attachments_by_section_row_id, "ISSUE", x.sort_order, x.id),
            }
            for x in sorted(row.issue_rows, key=lambda v: (v.sort_order or 0, v.id or 0))
        ]
        payload["attachment_rows"] = [
            _serialize_attachment_row(
                x,
                attachments_by_section_row_id.get(("REPORT_ATTACHMENT", int(_to_int(x.sort_order) or 0) + 1), []),
            )
            for x in sorted(row.attachment_rows, key=lambda v: (v.sort_order or 0, v.id or 0))
        ]
    return payload


def _site_log_pdf_font_name() -> str:
    try:
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont

        candidates = [
            Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts" / "tahoma.ttf",
            Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts" / "arial.ttf",
            Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
        ]
        for path in candidates:
            if not path.exists():
                continue
            font_name = f"SiteLogPdf-{path.stem}"
            if font_name not in pdfmetrics.getRegisteredFontNames():
                pdfmetrics.registerFont(TTFont(font_name, str(path)))
            return font_name
    except Exception:
        pass
    return "Helvetica"


def _site_log_pdf_text(value: Any, default: str = "-") -> str:
    text = _norm(value)
    return text or default


def _site_log_pdf_date(value: Any) -> str:
    text = _norm(value)
    if not text:
        return "-"
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        return parsed.strftime("%Y-%m-%d")
    except Exception:
        return text.split("T", 1)[0] or text


SITE_LOG_CONSULTANT_REVIEW_PDF_STATUS = "رویت و ثبت توسط مشاور"
SITE_LOG_APPROVAL_SCOPE_NOTE = (
    "توضیح دامنه تأیید: مقادیر فعالیت‌های اجرایی، مصالح مصرفی، مقادیر تجمیعی، نفرات و تجهیزات "
    "بر اساس اعلام پیمانکار و مستندات پیوست همان روز ثبت شده است. رؤیت یا امضای مشاور/ناظر در این گزارش "
    "صرفاً به منزله ثبت و بررسی اولیه گزارش روزانه است و تأیید نهایی مقدار کار، مصرف واقعی مصالح، کیفیت اجرا، "
    "مالکیت یا تحویل قطعی مصالح یا قابلیت پرداخت در صورت‌وضعیت نیست؛ رسیدگی نهایی حسب مورد در متره، صورت‌جلسه، "
    "کنترل کیفیت، اسناد انبار، بالانس مصالح، صورت‌وضعیت و مفاد قرارداد انجام می‌شود."
)


def _site_log_pdf_status_label(value: Any) -> str:
    status = _norm(value).strip().upper()
    if status == "VERIFIED":
        return SITE_LOG_CONSULTANT_REVIEW_PDF_STATUS
    return _site_log_pdf_text(value)


def _site_log_pdf_number(value: Any, digits: int = 0) -> str:
    if value is None or value == "":
        return "-"
    try:
        number = float(value)
    except Exception:
        return _site_log_pdf_text(value)
    if digits <= 0:
        return str(int(round(number)))
    return f"{number:.{digits}f}".rstrip("0").rstrip(".")


def _build_site_log_pdf(payload: dict[str, Any]) -> bytes:
    try:
        from reportlab.lib import colors
        from reportlab.lib.enums import TA_CENTER, TA_RIGHT
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
        from reportlab.lib.units import cm
        from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    except Exception as exc:
        raise HTTPException(status_code=500, detail="PDF generation dependency is unavailable.") from exc

    font_name = _site_log_pdf_font_name()
    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        rightMargin=1.1 * cm,
        leftMargin=1.1 * cm,
        topMargin=1.0 * cm,
        bottomMargin=1.0 * cm,
    )
    base_styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "SiteLogTitle",
        parent=base_styles["Title"],
        fontName=font_name,
        fontSize=16,
        leading=20,
        alignment=TA_CENTER,
        textColor=colors.HexColor("#0f172a"),
        spaceAfter=8,
    )
    heading_style = ParagraphStyle(
        "SiteLogHeading",
        parent=base_styles["Heading2"],
        fontName=font_name,
        fontSize=11,
        leading=14,
        alignment=TA_RIGHT,
        textColor=colors.HexColor("#0f172a"),
        spaceBefore=8,
        spaceAfter=5,
    )
    cell_style = ParagraphStyle(
        "SiteLogCell",
        parent=base_styles["BodyText"],
        fontName=font_name,
        fontSize=7.6,
        leading=10,
        alignment=TA_RIGHT,
        wordWrap="CJK",
    )
    label_style = ParagraphStyle(
        "SiteLogLabel",
        parent=cell_style,
        textColor=colors.HexColor("#475569"),
    )
    note_style = ParagraphStyle(
        "SiteLogApprovalScopeNote",
        parent=cell_style,
        fontSize=7,
        leading=10,
        alignment=TA_RIGHT,
        textColor=colors.HexColor("#1e3a8a"),
    )

    def cell(value: Any, *, label: bool = False):
        return Paragraph(html_escape(_site_log_pdf_text(value)), label_style if label else cell_style)

    def note_cell(value: Any):
        return Paragraph(html_escape(_site_log_pdf_text(value)), note_style)

    def table_style(header: bool = False) -> TableStyle:
        commands: list[tuple[Any, ...]] = [
            ("FONTNAME", (0, 0), (-1, -1), font_name),
            ("FONTSIZE", (0, 0), (-1, -1), 7.6),
            ("ALIGN", (0, 0), (-1, -1), "RIGHT"),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#cbd5e1")),
            ("ROWBACKGROUNDS", (0, 1 if header else 0), (-1, -1), [colors.white, colors.HexColor("#f8fafc")]),
            ("LEFTPADDING", (0, 0), (-1, -1), 4),
            ("RIGHTPADDING", (0, 0), (-1, -1), 4),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ]
        if header:
            commands.extend(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1d4ed8")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ]
            )
        return TableStyle(commands)

    elements: list[Any] = [
        Paragraph("Site Log Report", title_style),
        Paragraph(html_escape(_site_log_pdf_text(payload.get("log_no"))), title_style),
        Spacer(1, 0.15 * cm),
    ]

    header_rows = [
        [cell("Log No", label=True), cell(payload.get("log_no")), cell("Status", label=True), cell(_site_log_pdf_status_label(payload.get("status_code")))],
        [cell("Project", label=True), cell(payload.get("project_code")), cell("Date", label=True), cell(_site_log_pdf_date(payload.get("log_date")))],
        [cell("Organization", label=True), cell(payload.get("organization_name")), cell("Log Type", label=True), cell(payload.get("log_type"))],
        [cell("Contract No", label=True), cell(payload.get("contract_number")), cell("Contract Subject", label=True), cell(payload.get("contract_subject"))],
        [cell("Shift", label=True), cell(payload.get("shift_label") or payload.get("shift")), cell("Weather", label=True), cell(payload.get("weather_label") or payload.get("weather"))],
    ]
    info_table = Table(header_rows, colWidths=[2.2 * cm, 6.5 * cm, 2.4 * cm, 6.5 * cm])
    info_table.setStyle(table_style())
    elements.append(info_table)

    elements.append(Paragraph("Management Summary", heading_style))
    summary_rows = [
        [cell("Current Work", label=True), cell(payload.get("current_work_summary") or payload.get("summary"))],
        [cell("Consultant Note", label=True), cell(payload.get("consultant_review_note"))],
        [cell("QC Summary", label=True), cell(payload.get("qc_summary_note"))],
    ]
    summary_table = Table(summary_rows, colWidths=[3.2 * cm, 14.4 * cm])
    summary_table.setStyle(table_style())
    elements.append(summary_table)

    elements.append(Paragraph("Counts", heading_style))
    count_rows = [
        [cell("Manpower", label=True), cell(payload.get("manpower_count")), cell("Equipment", label=True), cell(payload.get("equipment_count"))],
        [cell("Activities", label=True), cell(payload.get("activity_count")), cell("Materials", label=True), cell(payload.get("material_count"))],
        [cell("Issues", label=True), cell(payload.get("issue_count")), cell("Attachments", label=True), cell(payload.get("attachment_row_count"))],
        [cell("QC Tests", label=True), cell(payload.get("qc_test_count")), cell("Open NCR", label=True), cell(payload.get("qc_open_ncr_count"))],
    ]
    counts_table = Table(count_rows, colWidths=[3.2 * cm, 5.6 * cm, 3.2 * cm, 5.6 * cm])
    counts_table.setStyle(table_style())
    elements.append(counts_table)

    def add_section(title: str, rows: list[Any], headers: list[str], mapper, widths: list[float]) -> None:
        elements.append(Paragraph(title, heading_style))
        if not rows:
            empty_table = Table([[cell("No rows registered.")]], colWidths=[17.6 * cm])
            empty_table.setStyle(table_style())
            elements.append(empty_table)
            return
        data = [[cell(item) for item in headers]]
        for index, row in enumerate(rows[:60], 1):
            data.append([cell(item) for item in mapper(row, index)])
        if len(rows) > 60:
            data.append([cell(f"{len(rows) - 60} more rows omitted.")] + [cell("") for _ in headers[1:]])
        table = Table(data, colWidths=[w * cm for w in widths], repeatRows=1)
        table.setStyle(table_style(header=True))
        elements.append(table)

    add_section(
        "Manpower",
        list(payload.get("manpower_rows") or []),
        ["#", "Role", "Work Section", "Block", "Location", "Floor", "Claimed Count", "Claimed Hours", "Verified Count", "Verified Hours", "Note"],
        lambda row, index: [
            index,
            row.get("role_label") or row.get("role_code"),
            row.get("work_section_label"),
            row.get("work_block"),
            row.get("work_location"),
            row.get("work_floor"),
            _site_log_pdf_number(row.get("claimed_count")),
            _site_log_pdf_number(row.get("claimed_hours"), 1),
            _site_log_pdf_number(row.get("verified_count")),
            _site_log_pdf_number(row.get("verified_hours"), 1),
            row.get("note"),
        ],
        [0.8, 2.2, 2.0, 1.5, 1.8, 1.2, 1.4, 1.4, 1.4, 1.4, 2.7],
    )

    add_section(
        "Equipment",
        list(payload.get("equipment_rows") or []),
        ["#", "Equipment", "Block", "Work Location", "Floor", "Claimed Count", "Claimed Status", "Claimed Hours", "Verified Count", "Verified Status", "Verified Hours"],
        lambda row, index: [
            index,
            row.get("equipment_label") or row.get("equipment_code"),
            row.get("work_block"),
            row.get("work_location"),
            row.get("work_floor"),
            _site_log_pdf_number(row.get("claimed_count")),
            row.get("claimed_status"),
            _site_log_pdf_number(row.get("claimed_hours"), 1),
            _site_log_pdf_number(row.get("verified_count")),
            row.get("verified_status"),
            _site_log_pdf_number(row.get("verified_hours"), 1),
        ],
        [0.8, 2.6, 1.5, 1.8, 1.2, 1.4, 1.5, 1.4, 1.4, 1.5, 1.4],
    )

    add_section(
        "Activities",
        list(payload.get("activity_rows") or []),
        ["#", "Block", "Floor", "Code", "Title", "Unit", "Today", "Cumulative", "Status"],
        lambda row, index: [
            index,
            row.get("block"),
            row.get("floor"),
            row.get("activity_code"),
            row.get("activity_title"),
            row.get("unit"),
            _site_log_pdf_number(row.get("today_quantity"), 2),
            _site_log_pdf_number(row.get("cumulative_quantity"), 2),
            row.get("activity_status"),
        ],
        [0.8, 1.4, 1.1, 1.6, 4.0, 1.1, 1.4, 1.5, 1.8],
    )

    add_section(
        "Materials",
        list(payload.get("material_rows") or []),
        ["#", "Code", "Title", "Block", "Consumption Location", "Floor", "Unit", "Consumed", "Cumulative", "Note"],
        lambda row, index: [
            index,
            row.get("material_code"),
            row.get("title"),
            row.get("consumption_block"),
            row.get("consumption_location"),
            row.get("consumption_floor"),
            row.get("unit"),
            _site_log_pdf_number(row.get("consumed_quantity"), 2),
            _site_log_pdf_number(row.get("cumulative_quantity"), 2),
            row.get("note"),
        ],
        [0.8, 1.4, 2.8, 1.4, 2.0, 1.1, 1.1, 1.4, 1.4, 3.2],
    )

    add_section(
        "Issues / Risks",
        list(payload.get("issue_rows") or []),
        ["#", "Type", "Description", "Responsible", "Due", "Status"],
        lambda row, index: [
            index,
            row.get("issue_type_label") or row.get("issue_type"),
            row.get("description"),
            row.get("responsible_party"),
            _site_log_pdf_date(row.get("due_date")),
            row.get("status"),
        ],
        [0.8, 3.0, 5.8, 3.0, 2.2, 2.8],
    )

    attachment_rows = list(payload.get("attachment_rows") or [])
    if attachment_rows:
        add_section(
            "Report Attachments",
            attachment_rows,
            ["#", "Type", "Title", "Reference", "File"],
            lambda row, index: [
                index,
                row.get("attachment_type_label") or row.get("attachment_type"),
                row.get("title"),
                row.get("reference_no"),
                row.get("linked_attachment_file_name"),
            ],
            [0.8, 3.0, 6.2, 3.2, 4.4],
        )

    elements.append(PageBreak())
    approval_scope_table = Table([[note_cell(SITE_LOG_APPROVAL_SCOPE_NOTE)]], colWidths=[17.6 * cm])
    approval_scope_table.setStyle(
        TableStyle(
            [
                ("FONTNAME", (0, 0), (-1, -1), font_name),
                ("FONTSIZE", (0, 0), (-1, -1), 7),
                ("ALIGN", (0, 0), (-1, -1), "RIGHT"),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#eff6ff")),
                ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#bfdbfe")),
                ("LEFTPADDING", (0, 0), (-1, -1), 6),
                ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    elements.append(Paragraph("Approval Scope", heading_style))
    elements.append(approval_scope_table)
    elements.append(Spacer(1, 0.15 * cm))

    footer_table = Table(
        [
            [cell("Created By", label=True), cell(payload.get("created_by_name")), cell("Created At", label=True), cell(_site_log_pdf_date(payload.get("created_at")))],
            [cell("Submitted By", label=True), cell(payload.get("submitted_by_name")), cell("Submitted At", label=True), cell(_site_log_pdf_date(payload.get("submitted_at")))],
            [cell("Consultant Review By", label=True), cell(payload.get("verified_by_name")), cell("Review At", label=True), cell(_site_log_pdf_date(payload.get("verified_at")))],
        ],
        colWidths=[2.8 * cm, 6.0 * cm, 2.8 * cm, 6.0 * cm],
    )
    footer_table.setStyle(table_style())
    elements.append(Paragraph("Workflow", heading_style))
    elements.append(footer_table)

    doc.build(elements)
    buffer.seek(0)
    return buffer.getvalue()


def _serialize_status(row: SiteLogStatusLog) -> dict[str, Any]:
    return {
        "id": row.id,
        "site_log_id": row.site_log_id,
        "from_status": row.from_status,
        "to_status": row.to_status,
        "changed_by_id": row.changed_by_id,
        "changed_by_name": row.changed_by.full_name if row.changed_by else None,
        "changed_at": _to_iso(row.changed_at),
        "note": row.note,
    }


def _serialize_comment(row: SiteLogComment) -> dict[str, Any]:
    return {
        "id": row.id,
        "site_log_id": row.site_log_id,
        "comment_text": row.comment_text,
        "comment_type": row.comment_type,
        "created_by_id": row.created_by_id,
        "created_by_name": row.created_by.full_name if row.created_by else None,
        "created_at": _to_iso(row.created_at),
    }


def _serialize_attachment(row: SiteLogAttachment) -> dict[str, Any]:
    attachment_id = int(row.id or 0)
    return {
        "id": row.id,
        "site_log_id": row.site_log_id,
        "section_code": row.section_code,
        "row_id": row.row_id,
        "file_name": row.file_name,
        "stored_path": row.stored_path,
        "file_kind": row.file_kind,
        "note": row.note,
        "mime_type": row.mime_type,
        "detected_mime": row.detected_mime,
        "validation_status": row.validation_status,
        "sha256": row.sha256,
        "size_bytes": row.size_bytes,
        "uploaded_by_id": row.uploaded_by_id,
        "uploaded_by_name": row.uploaded_by.full_name if row.uploaded_by else None,
        "uploaded_at": _to_iso(row.uploaded_at),
        "preview_url": f"/api/v1/site-logs/attachments/{attachment_id}/preview" if attachment_id > 0 else None,
        "download_url": f"/api/v1/site-logs/attachments/{attachment_id}/download" if attachment_id > 0 else None,
    }


def _row_attachment_payload(
    attachments_by_section_row_id: dict[tuple[str, int], list[SiteLogAttachment]],
    section_code: str,
    sort_order: Any,
    db_row_id: Any = None,
) -> list[dict[str, Any]]:
    section = _upper(section_code)
    target_row_ids: list[int] = []
    stable_row_id = _to_int(db_row_id)
    if stable_row_id:
        target_row_ids.append(int(stable_row_id))
    ordinal_row_id = int(_to_int(sort_order) or 0) + 1
    if ordinal_row_id not in target_row_ids:
        target_row_ids.append(ordinal_row_id)

    seen_ids: set[int] = set()
    files: list[dict[str, Any]] = []
    for row_id in target_row_ids:
        for attachment in attachments_by_section_row_id.get((section, row_id), []):
            attachment_id = int(attachment.id or 0)
            if attachment_id in seen_ids:
                continue
            seen_ids.add(attachment_id)
            files.append(_serialize_attachment(attachment))
    return files


def _serialize_attachment_row(row: SiteLogAttachmentRow, attachment_files: list[SiteLogAttachment] | None = None) -> dict[str, Any]:
    attachment = row.linked_attachment
    attachment_id = int(row.linked_attachment_id or 0) if row.linked_attachment_id else None
    files = [_serialize_attachment(x) for x in (attachment_files or [])]
    if attachment and not any(int(item.get("id") or 0) == attachment_id for item in files):
        files.insert(0, _serialize_attachment(attachment))
    return {
        "id": row.id,
        "attachment_type": row.attachment_type,
        "title": row.title,
        "reference_no": row.reference_no,
        "note": row.note,
        "linked_attachment_id": attachment_id,
        "linked_attachment_file_name": attachment.file_name if attachment else None,
        "linked_attachment_file_kind": attachment.file_kind if attachment else None,
        "linked_attachment_download_url": (
            f"/api/v1/site-logs/attachments/{attachment_id}/download" if attachment_id else None
        ),
        "attachment_files": files,
        "linked_attachment_ids": [int(item.get("id") or 0) for item in files if int(item.get("id") or 0) > 0],
        "sort_order": row.sort_order,
    }


def _day_bounds(value: date | datetime | None) -> tuple[datetime | None, datetime | None]:
    start = _to_day_start(value)
    if not start:
        return None, None
    return start, start.replace(hour=23, minute=59, second=59, microsecond=999999)


def _comm_item_org_clause(organization_id: int | None):
    oid = int(organization_id or 0)
    if oid <= 0:
        return None
    return or_(
        CommItem.organization_id == oid,
        CommItem.contractor_org_id == oid,
        CommItem.recipient_org_id == oid,
    )


def _permit_org_clause(organization_id: int | None):
    oid = int(organization_id or 0)
    if oid <= 0:
        return None
    return or_(
        PermitQcPermit.organization_id == oid,
        PermitQcPermit.contractor_org_id == oid,
    )


def _build_qc_snapshot(
    db: Session,
    *,
    project_code: str | None,
    organization_id: int | None,
    log_date: date | datetime | None,
) -> dict[str, Any]:
    project_value = _upper(project_code)
    oid = int(organization_id or 0) or None
    day_start, day_end = _day_bounds(log_date)
    if not project_value or not oid or not day_start or not day_end:
        return {
            "qc_test_count": 0,
            "qc_inspection_count": 0,
            "qc_open_ncr_count": 0,
            "qc_snapshot_at": _to_iso(datetime.utcnow()),
        }

    permit_query = db.query(PermitQcPermit.id).filter(PermitQcPermit.project_code == project_value)
    permit_org_clause = _permit_org_clause(oid)
    if permit_org_clause is not None:
        permit_query = permit_query.filter(permit_org_clause)
    permit_query = permit_query.filter(
        PermitQcPermit.permit_date.is_not(None),
        PermitQcPermit.permit_date >= day_start,
        PermitQcPermit.permit_date <= day_end,
    )

    inspection_query = (
        db.query(CommItem.id)
        .join(TechDetail, TechDetail.comm_item_id == CommItem.id)
        .filter(
            CommItem.project_code == project_value,
            CommItem.item_type == "TECH",
            TechDetail.tech_subtype_code == "IR",
            CommItem.created_at >= day_start,
            CommItem.created_at <= day_end,
        )
    )
    comm_org_clause = _comm_item_org_clause(oid)
    if comm_org_clause is not None:
        inspection_query = inspection_query.filter(comm_org_clause)

    ncr_query = db.query(CommItem.id).filter(
        CommItem.project_code == project_value,
        CommItem.item_type == "NCR",
        CommItem.status_code != "CLOSED",
    )
    if comm_org_clause is not None:
        ncr_query = ncr_query.filter(comm_org_clause)

    return {
        "qc_test_count": int(permit_query.count()),
        "qc_inspection_count": int(inspection_query.count()),
        "qc_open_ncr_count": int(ncr_query.count()),
        "qc_snapshot_at": _to_iso(datetime.utcnow()),
    }


def _resolve_contract_snapshot(
    db: Session,
    *,
    organization_id: int | None,
    organization_contract_id: int | None,
    contract_number: str | None,
    contract_subject: str | None,
    contract_block: str | None,
) -> tuple[int | None, str | None, str | None, str | None]:
    contract = _check_optional_org_contract(db, organization_contract_id, organization_id)
    if contract:
        block_name = None
        if contract.block:
            block_name = contract.block.name_e or contract.block.name_p or contract.block.code
        return (
            int(contract.id),
            _norm(contract.contract_number) or None,
            _norm(contract.subject) or None,
            _norm(contract_block) or _norm(block_name) or None,
        )
    return (
        None,
        _norm(contract_number) or None,
        _norm(contract_subject) or None,
        _norm(contract_block) or None,
    )


def _serialize_activity_catalog_item(row: SiteLogActivityCatalog) -> dict[str, Any]:
    contract = row.organization_contract
    contract_number = _norm(getattr(contract, "contract_number", None))
    contract_subject = _norm(getattr(contract, "subject", None))
    scope = "project"
    if row.organization_contract_id:
        scope = "contract"
    elif row.organization_id:
        scope = "organization"
    pms_payload = _serialize_activity_catalog_pms_payload(getattr(row, "pms_mapping", None))
    return {
        "id": int(row.id or 0),
        "project_code": row.project_code,
        "organization_id": row.organization_id,
        "organization_name": getattr(getattr(row, "organization", None), "name", None),
        "organization_contract_id": row.organization_contract_id,
        "contract_number": contract_number or None,
        "contract_subject": contract_subject or None,
        "activity_code": row.activity_code,
        "activity_title": row.activity_title,
        "activity_type": row.activity_type,
        "activity_type_code": row.activity_type_code,
        "floor": row.floor,
        "wbs_code": row.wbs_code,
        "work_package": row.work_package,
        "default_quantity": float(row.default_quantity) if row.default_quantity is not None else None,
        "default_location": row.default_location,
        "direction_location": row.direction_location,
        "default_unit": row.default_unit,
        "sort_order": int(row.sort_order or 0),
        "is_active": bool(row.is_active),
        "scope_code": scope,
        "scope_label": (
            "سطح قرارداد"
            if scope == "contract"
            else "سطح سازمان" if scope == "organization" else "سطح پروژه"
        ),
        **pms_payload,
    }


def _serialize_activity_catalog_pms_payload(mapping: SiteLogActivityPmsMapping | None) -> dict[str, Any]:
    if not mapping:
        return {
            "pms_mapping_id": None,
            "pms_template_id": None,
            "pms_template_code": None,
            "pms_template_title": None,
            "pms_snapshot_version": None,
            "pms_template_version": None,
            "pms_status": "none",
            "pms_steps": [],
        }
    template_version = int(getattr(getattr(mapping, "template", None), "version", None) or mapping.snapshot_version or 1)
    snapshot_version = int(mapping.snapshot_version or 1)
    return {
        "pms_mapping_id": int(mapping.id or 0),
        "pms_template_id": int(mapping.template_id or 0),
        "pms_template_code": _upper(mapping.template_code),
        "pms_template_title": _norm(mapping.template_title),
        "pms_snapshot_version": snapshot_version,
        "pms_template_version": template_version,
        "pms_status": "stale" if template_version != snapshot_version else "mapped",
        "pms_steps": [
            {
                "id": int(step.id or 0),
                "step_code": _upper(step.step_code),
                "step_title": _norm(step.step_title),
                "weight_pct": float(step.weight_pct or 0),
                "sort_order": int(step.sort_order or 0),
                "is_active": bool(step.is_active),
            }
            for step in sorted(mapping.steps or [], key=lambda item: (int(item.sort_order or 0), int(item.id or 0)))
            if bool(step.is_active)
        ],
    }


def _load_activity_option_rows(
    db: Session,
    *,
    project_code: str,
    organization_id: int | None,
    organization_contract_id: int | None,
) -> list[dict[str, Any]]:
    project_value = _upper(project_code)
    org_id = int(organization_id or 0) or None
    contract_id = int(organization_contract_id or 0) or None
    query = (
        db.query(SiteLogActivityCatalog)
        .options(
            joinedload(SiteLogActivityCatalog.organization),
            joinedload(SiteLogActivityCatalog.organization_contract).joinedload(OrganizationContract.block),
            joinedload(SiteLogActivityCatalog.pms_mapping).joinedload(SiteLogActivityPmsMapping.template),
            joinedload(SiteLogActivityCatalog.pms_mapping).selectinload(SiteLogActivityPmsMapping.steps),
        )
        .filter(
            SiteLogActivityCatalog.project_code == project_value,
            SiteLogActivityCatalog.is_active == True,
        )
    )
    rows = query.order_by(
        SiteLogActivityCatalog.sort_order.asc(),
        SiteLogActivityCatalog.activity_code.asc(),
        SiteLogActivityCatalog.id.asc(),
    ).all()

    selected: list[SiteLogActivityCatalog] = []
    seen_codes: set[str] = set()

    def append_matches(matches: list[SiteLogActivityCatalog]) -> None:
        for item in matches:
            code = _upper(item.activity_code)
            if not code or code in seen_codes:
                continue
            seen_codes.add(code)
            selected.append(item)

    if contract_id:
        append_matches(
            [item for item in rows if int(item.organization_contract_id or 0) == contract_id]
        )
    if org_id:
        append_matches(
            [
                item
                for item in rows
                if int(item.organization_id or 0) == org_id and not item.organization_contract_id
            ]
        )
    append_matches(
        [item for item in rows if item.organization_id is None and item.organization_contract_id is None]
    )
    return [_serialize_activity_catalog_item(item) for item in selected]

class ManpowerIn(BaseModel):
    id: Optional[int] = Field(default=None, ge=1)
    role_code: Optional[str] = Field(default=None, max_length=64)
    role_label: Optional[str] = Field(default=None, max_length=255)
    work_section_label: Optional[str] = Field(default=None, max_length=255)
    work_block: Optional[str] = Field(default=None, max_length=255)
    work_location: Optional[str] = Field(default=None, max_length=255)
    work_floor: Optional[str] = Field(default=None, max_length=64)
    claimed_count: Optional[int] = Field(default=None, ge=0)
    claimed_hours: Optional[float] = Field(default=None, ge=0)
    verified_count: Optional[int] = Field(default=None, ge=0)
    verified_hours: Optional[float] = Field(default=None, ge=0)
    note: Optional[str] = None
    sort_order: Optional[int] = 0


class EquipmentIn(BaseModel):
    id: Optional[int] = Field(default=None, ge=1)
    equipment_code: Optional[str] = Field(default=None, max_length=64)
    equipment_label: Optional[str] = Field(default=None, max_length=255)
    work_block: Optional[str] = Field(default=None, max_length=255)
    work_location: Optional[str] = Field(default=None, max_length=255)
    work_floor: Optional[str] = Field(default=None, max_length=64)
    claimed_count: Optional[int] = Field(default=None, ge=0)
    claimed_status: Optional[str] = Field(default=None, max_length=32)
    claimed_hours: Optional[float] = Field(default=None, ge=0)
    verified_count: Optional[int] = Field(default=None, ge=0)
    verified_status: Optional[str] = Field(default=None, max_length=32)
    verified_hours: Optional[float] = Field(default=None, ge=0)
    note: Optional[str] = None
    sort_order: Optional[int] = 0


class ActivityIn(BaseModel):
    id: Optional[int] = Field(default=None, ge=1)
    activity_code: Optional[str] = Field(default=None, max_length=64)
    activity_title: Optional[str] = Field(default=None, max_length=255)
    source_system: Optional[str] = Field(default="MANUAL", max_length=32)
    external_ref: Optional[str] = Field(default=None, max_length=128)
    claimed_progress_pct: Optional[float] = Field(default=None, ge=0, le=100)
    verified_progress_pct: Optional[float] = Field(default=None, ge=0, le=100)
    block: Optional[str] = Field(default=None, max_length=255)
    location: Optional[str] = Field(default=None, max_length=255)
    floor: Optional[str] = Field(default=None, max_length=64)
    unit: Optional[str] = Field(default=None, max_length=64)
    personnel_count: Optional[int] = Field(default=None, ge=0)
    pms_mapping_id: Optional[int] = Field(default=None, ge=1)
    pms_template_code: Optional[str] = Field(default=None, max_length=64)
    pms_template_title: Optional[str] = Field(default=None, max_length=255)
    pms_template_version: Optional[int] = Field(default=None, ge=1)
    pms_step_code: Optional[str] = Field(default=None, max_length=64)
    pms_step_title: Optional[str] = Field(default=None, max_length=255)
    pms_step_weight_pct: Optional[float] = Field(default=None, ge=0, le=100)
    supervisor_pms_step_code: Optional[str] = Field(default=None, max_length=64)
    supervisor_pms_step_title: Optional[str] = Field(default=None, max_length=255)
    supervisor_pms_step_weight_pct: Optional[float] = Field(default=None, ge=0, le=100)
    today_quantity: Optional[float] = Field(default=None, ge=0)
    cumulative_quantity: Optional[float] = Field(default=None, ge=0)
    activity_status: Optional[str] = Field(default=None, max_length=64)
    stop_reason: Optional[str] = Field(default=None, max_length=255)
    note: Optional[str] = None
    sort_order: Optional[int] = 0


class MaterialIn(BaseModel):
    id: Optional[int] = Field(default=None, ge=1)
    material_code: Optional[str] = Field(default=None, max_length=64)
    title: Optional[str] = Field(default=None, max_length=255)
    consumption_block: Optional[str] = Field(default=None, max_length=255)
    consumption_location: Optional[str] = Field(default=None, max_length=255)
    consumption_floor: Optional[str] = Field(default=None, max_length=64)
    unit: Optional[str] = Field(default=None, max_length=64)
    incoming_quantity: Optional[float] = Field(default=None, ge=0)
    consumed_quantity: Optional[float] = Field(default=None, ge=0)
    cumulative_quantity: Optional[float] = Field(default=None, ge=0)
    note: Optional[str] = None
    sort_order: Optional[int] = 0


class IssueIn(BaseModel):
    id: Optional[int] = Field(default=None, ge=1)
    issue_type: Optional[str] = Field(default=None, max_length=64)
    description: Optional[str] = None
    responsible_party: Optional[str] = Field(default=None, max_length=255)
    due_date: Optional[datetime | date] = None
    status: Optional[str] = Field(default=None, max_length=64)
    note: Optional[str] = None
    review_status: Optional[str] = Field(default=None, max_length=32)
    review_note: Optional[str] = None
    sort_order: Optional[int] = 0


class AttachmentRowIn(BaseModel):
    id: Optional[int] = Field(default=None, ge=1)
    attachment_type: Optional[str] = Field(default=None, max_length=64)
    title: Optional[str] = Field(default=None, max_length=255)
    reference_no: Optional[str] = Field(default=None, max_length=128)
    note: Optional[str] = None
    linked_attachment_id: Optional[int] = Field(default=None, ge=1)
    sort_order: Optional[int] = 0


class SiteLogCreateIn(BaseModel):
    log_type: str = Field(..., max_length=32)
    project_code: str = Field(..., max_length=50)
    discipline_code: Optional[str] = Field(default=None, max_length=20)
    organization_id: Optional[int] = Field(default=None, ge=1)
    organization_contract_id: Optional[int] = Field(default=None, ge=1)
    log_date: datetime | date
    work_status: Optional[str] = Field(default="ACTIVE", max_length=32)
    shift: Optional[str] = Field(default=None, max_length=64)
    contract_number: Optional[str] = Field(default=None, max_length=128)
    contract_subject: Optional[str] = Field(default=None, max_length=500)
    contract_block: Optional[str] = Field(default=None, max_length=255)
    qc_open_punch_count: Optional[int] = Field(default=None, ge=0)
    qc_summary_note: Optional[str] = None
    weather: Optional[str] = Field(default=None, max_length=64)
    summary: Optional[str] = None
    current_work_summary: Optional[str] = None
    next_plan_summary: Optional[str] = None
    status_code: Optional[str] = Field(default="DRAFT", max_length=32)
    manpower_rows: list[ManpowerIn] = Field(default_factory=list)
    equipment_rows: list[EquipmentIn] = Field(default_factory=list)
    activity_rows: list[ActivityIn] = Field(default_factory=list)
    material_rows: list[MaterialIn] = Field(default_factory=list)
    issue_rows: list[IssueIn] = Field(default_factory=list)
    attachment_rows: list[AttachmentRowIn] = Field(default_factory=list)


class SiteLogUpdateIn(BaseModel):
    log_type: Optional[str] = Field(default=None, max_length=32)
    project_code: Optional[str] = Field(default=None, max_length=50)
    discipline_code: Optional[str] = Field(default=None, max_length=20)
    organization_id: Optional[int] = Field(default=None, ge=1)
    organization_contract_id: Optional[int] = Field(default=None, ge=1)
    log_date: Optional[datetime | date] = None
    work_status: Optional[str] = Field(default=None, max_length=32)
    shift: Optional[str] = Field(default=None, max_length=64)
    contract_number: Optional[str] = Field(default=None, max_length=128)
    contract_subject: Optional[str] = Field(default=None, max_length=500)
    contract_block: Optional[str] = Field(default=None, max_length=255)
    qc_open_punch_count: Optional[int] = Field(default=None, ge=0)
    qc_summary_note: Optional[str] = None
    weather: Optional[str] = Field(default=None, max_length=64)
    summary: Optional[str] = None
    current_work_summary: Optional[str] = None
    next_plan_summary: Optional[str] = None
    manpower_rows: Optional[list[ManpowerIn]] = None
    equipment_rows: Optional[list[EquipmentIn]] = None
    activity_rows: Optional[list[ActivityIn]] = None
    material_rows: Optional[list[MaterialIn]] = None
    issue_rows: Optional[list[IssueIn]] = None
    attachment_rows: Optional[list[AttachmentRowIn]] = None


class SubmitIn(BaseModel):
    note: Optional[str] = None


class ReturnIn(BaseModel):
    note: Optional[str] = None


class VerifyIn(BaseModel):
    note: Optional[str] = None
    manpower_rows: list[ManpowerIn] = Field(default_factory=list)
    equipment_rows: list[EquipmentIn] = Field(default_factory=list)
    activity_rows: list[ActivityIn] = Field(default_factory=list)
    issue_rows: list[IssueIn] = Field(default_factory=list)


class CommentIn(BaseModel):
    comment_text: str = Field(..., min_length=1)
    comment_type: Optional[str] = Field(default="comment", max_length=32)


def _sanitize_manpower(rows: list[ManpowerIn] | None) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for i, r in enumerate(rows or []):
        row = {
            "id": _to_int(r.id),
            "role_code": _upper(r.role_code) or None,
            "role_label": _norm(r.role_label) or None,
            "work_section_label": _norm(r.work_section_label) or None,
            "work_block": _norm(r.work_block) or None,
            "work_location": _norm(r.work_location) or None,
            "work_floor": _norm(r.work_floor) or None,
            "claimed_count": _to_int(r.claimed_count),
            "claimed_hours": _to_float(r.claimed_hours),
            "verified_count": _to_int(r.verified_count),
            "verified_hours": _to_float(r.verified_hours),
            "note": _norm(r.note) or None,
            "sort_order": int(r.sort_order if r.sort_order is not None else i),
        }
        if any([row["role_code"], row["role_label"], row["work_section_label"], row["work_block"], row["work_location"], row["work_floor"], row["claimed_count"] is not None, row["claimed_hours"] is not None, row["verified_count"] is not None, row["verified_hours"] is not None, row["note"]]):
            out.append(row)
    return out


def _sanitize_equipment(rows: list[EquipmentIn] | None) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for i, r in enumerate(rows or []):
        row = {
            "id": _to_int(r.id),
            "equipment_code": _upper(r.equipment_code) or None,
            "equipment_label": _norm(r.equipment_label) or None,
            "work_block": _norm(r.work_block) or None,
            "work_location": _norm(r.work_location) or None,
            "work_floor": _norm(r.work_floor) or None,
            "claimed_count": _to_int(r.claimed_count),
            "claimed_status": _upper(r.claimed_status) or None,
            "claimed_hours": _to_float(r.claimed_hours),
            "verified_count": _to_int(r.verified_count),
            "verified_status": _upper(r.verified_status) or None,
            "verified_hours": _to_float(r.verified_hours),
            "note": _norm(r.note) or None,
            "sort_order": int(r.sort_order if r.sort_order is not None else i),
        }
        if any([
            row["equipment_code"],
            row["equipment_label"],
            row["work_block"],
            row["work_location"],
            row["work_floor"],
            row["claimed_count"] is not None,
            row["claimed_status"],
            row["claimed_hours"] is not None,
            row["verified_count"] is not None,
            row["verified_status"],
            row["verified_hours"] is not None,
            row["note"],
        ]):
            out.append(row)
    return out


def _sanitize_activity(rows: list[ActivityIn] | None) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for i, r in enumerate(rows or []):
        row = {
            "id": _to_int(r.id),
            "activity_code": _upper(r.activity_code) or None,
            "activity_title": _norm(r.activity_title) or None,
            "source_system": _upper(r.source_system) or "MANUAL",
            "external_ref": _norm(r.external_ref) or None,
            "claimed_progress_pct": _to_float(r.claimed_progress_pct),
            "verified_progress_pct": _to_float(r.verified_progress_pct),
            "block": _norm(r.block) or None,
            "location": _norm(r.location) or None,
            "floor": _norm(r.floor) or None,
            "unit": _norm(r.unit) or None,
            "personnel_count": _to_int(r.personnel_count),
            "pms_mapping_id": _to_int(r.pms_mapping_id),
            "pms_template_code": _upper(r.pms_template_code) or None,
            "pms_template_title": _norm(r.pms_template_title) or None,
            "pms_template_version": _to_int(r.pms_template_version),
            "pms_step_code": _upper(r.pms_step_code) or None,
            "pms_step_title": _norm(r.pms_step_title) or None,
            "pms_step_weight_pct": _to_float(r.pms_step_weight_pct),
            "supervisor_pms_step_code": _upper(r.supervisor_pms_step_code) or None,
            "supervisor_pms_step_title": _norm(r.supervisor_pms_step_title) or None,
            "supervisor_pms_step_weight_pct": _to_float(r.supervisor_pms_step_weight_pct),
            "today_quantity": _to_float(r.today_quantity),
            "cumulative_quantity": _to_float(r.cumulative_quantity),
            "activity_status": _norm(r.activity_status) or None,
            "stop_reason": _norm(r.stop_reason) or None,
            "note": _norm(r.note) or None,
            "sort_order": int(r.sort_order if r.sort_order is not None else i),
        }
        if any(
            [
                row["activity_code"],
                row["activity_title"],
                row["external_ref"],
                row["claimed_progress_pct"] is not None,
                row["verified_progress_pct"] is not None,
                row["block"],
                row["location"],
                row["floor"],
                row["unit"],
                row["personnel_count"] is not None,
                row["pms_mapping_id"],
                row["pms_step_code"],
                row["supervisor_pms_step_code"],
                row["today_quantity"] is not None,
                row["cumulative_quantity"] is not None,
                row["activity_status"],
                row["stop_reason"],
                row["note"],
            ]
        ):
            out.append(row)
    return out


def _validate_unique_activity_codes(rows: list[dict[str, Any]] | None) -> list[dict[str, Any]] | None:
    seen: dict[str, int] = {}
    for index, row in enumerate(rows or []):
        code = _upper(row.get("activity_code"))
        if not code:
            continue
        if code in seen:
            raise HTTPException(
                status_code=400,
                detail=(
                    f"کد فعالیت اجرایی تکراری است: {code}. "
                    "برای هر گزارش فقط یک ردیف از هر کد فعالیت مجاز است؛ مقدار همان ردیف قبلی را ویرایش کنید."
                ),
            )
        seen[code] = index
    return rows


def _activity_catalog_id_from_ref(value: Any) -> int:
    text = _norm(value)
    prefix = "site_log_activity_catalog:"
    if not text.startswith(prefix):
        return 0
    try:
        return int(text[len(prefix):] or 0)
    except (TypeError, ValueError):
        return 0


def _block_alias_sets(db: Session, project_code: str) -> list[set[str]]:
    rows = (
        db.query(Block)
        .filter(Block.project_code == _upper(project_code), Block.is_active == True)
        .all()
    )
    return [
        {alias for alias in [_upper(row.code), _upper(row.name_e), _upper(row.name_p)] if alias}
        for row in rows
    ]


def _activity_block_matches_catalog_location(row_block: Any, catalog_location: Any, block_aliases: list[set[str]]) -> bool:
    selected = _upper(row_block)
    catalog = _upper(catalog_location)
    if not catalog:
        return True
    if not selected:
        return False
    if selected == catalog:
        return True
    return any(selected in aliases and catalog in aliases for aliases in block_aliases)


def _validate_activity_scope(db: Session, project_code: str, rows: list[dict[str, Any]] | None) -> list[dict[str, Any]] | None:
    if rows is None:
        return None
    project_value = _upper(project_code)
    codes = sorted({_upper(row.get("activity_code")) for row in rows if _upper(row.get("activity_code"))})
    ref_ids = sorted({_activity_catalog_id_from_ref(row.get("external_ref")) for row in rows if _activity_catalog_id_from_ref(row.get("external_ref")) > 0})
    catalog_query = db.query(SiteLogActivityCatalog).filter(
        SiteLogActivityCatalog.project_code == project_value,
        SiteLogActivityCatalog.is_active == True,
    )
    if codes or ref_ids:
        catalog_query = catalog_query.filter(
            or_(
                SiteLogActivityCatalog.activity_code.in_(codes) if codes else False,
                SiteLogActivityCatalog.id.in_(ref_ids) if ref_ids else False,
            )
        )
    else:
        catalog_query = catalog_query.filter(False)
    catalog_rows = catalog_query.all()
    by_code = {_upper(item.activity_code): item for item in catalog_rows if _upper(item.activity_code)}
    by_id = {int(item.id or 0): item for item in catalog_rows if int(item.id or 0) > 0}
    block_aliases = _block_alias_sets(db, project_value)
    for index, row in enumerate(rows or []):
        if not _norm(row.get("block")):
            raise HTTPException(
                status_code=400,
                detail=f"فعالیت‌ها، ردیف {index + 1}: قبل از انتخاب کد فعالیت، بلوک را انتخاب کنید.",
            )
        if not _norm(row.get("floor")):
            raise HTTPException(
                status_code=400,
                detail=f"فعالیت‌ها، ردیف {index + 1}: قبل از انتخاب کد فعالیت، طبقه را انتخاب کنید.",
            )
        catalog_id = _activity_catalog_id_from_ref(row.get("external_ref"))
        item = by_id.get(catalog_id) if catalog_id > 0 else None
        if item is None:
            item = by_code.get(_upper(row.get("activity_code")))
        if item is None:
            continue
        item_code = _upper(item.activity_code)
        row_code = _upper(row.get("activity_code"))
        if row_code and item_code and row_code != item_code:
            raise HTTPException(
                status_code=400,
                detail=f"فعالیت‌ها، ردیف {index + 1}: کد فعالیت با انتخاب کاتالوگ همخوانی ندارد.",
            )
        if _norm(item.floor) and _upper(item.floor) != _upper(row.get("floor")):
            raise HTTPException(
                status_code=400,
                detail=f"فعالیت‌ها، ردیف {index + 1}: طبقه انتخاب‌شده با طبقه کاتالوگ فعالیت {item_code} همخوانی ندارد.",
            )
        if not _activity_block_matches_catalog_location(row.get("block"), item.default_location, block_aliases):
            raise HTTPException(
                status_code=400,
                detail=f"فعالیت‌ها، ردیف {index + 1}: بلوک انتخاب‌شده با محل/بلوک کاتالوگ فعالیت {item_code} همخوانی ندارد.",
            )
    return rows


def _activity_pms_step_codes(row: dict[str, Any]) -> set[str]:
    return {
        code
        for code in (
            _upper(row.get("pms_step_code")),
            _upper(row.get("supervisor_pms_step_code")),
        )
        if code
    }


def _activity_pms_mapping_supports_steps(mapping: SiteLogActivityPmsMapping, step_codes: set[str]) -> bool:
    if not step_codes:
        return True
    active_codes = _activity_pms_mapping_active_step_codes(mapping)
    return bool(active_codes.intersection(step_codes))


def _activity_pms_mapping_active_step_codes(mapping: SiteLogActivityPmsMapping) -> set[str]:
    active_codes = {
        code
        for code in (_upper(step.step_code) for step in mapping.steps or [] if bool(step.is_active))
        if code
    }
    return active_codes


def _clear_activity_pms_step_if_unsupported(
    row: dict[str, Any],
    active_codes: set[str],
    *,
    code_field: str,
    title_field: str,
    weight_field: str,
) -> None:
    step_code = _upper(row.get(code_field))
    if step_code and step_code not in active_codes:
        row[code_field] = None
        row[title_field] = None
        row[weight_field] = None


def _refresh_activity_pms_mapping_refs(
    db: Session,
    rows: list[dict[str, Any]],
    *,
    project_code: str | None,
) -> None:
    project_value = _upper(project_code)
    activity_codes = sorted({_upper(row.get("activity_code")) for row in rows if _upper(row.get("activity_code"))})
    catalog_ids = sorted(
        {
            catalog_id
            for row in rows
            for catalog_id in (_activity_catalog_id_from_ref(row.get("external_ref")),)
            if catalog_id > 0
        }
    )
    if not activity_codes and not catalog_ids:
        return

    query = db.query(SiteLogActivityCatalog).options(
        joinedload(SiteLogActivityCatalog.pms_mapping).joinedload(SiteLogActivityPmsMapping.template),
        joinedload(SiteLogActivityCatalog.pms_mapping).selectinload(SiteLogActivityPmsMapping.steps),
    )
    if project_value:
        query = query.filter(SiteLogActivityCatalog.project_code == project_value)
    filters = []
    if activity_codes:
        filters.append(SiteLogActivityCatalog.activity_code.in_(activity_codes))
    if catalog_ids:
        filters.append(SiteLogActivityCatalog.id.in_(catalog_ids))
    catalog_rows = query.filter(SiteLogActivityCatalog.is_active == True).filter(or_(*filters)).all()  # noqa: E712
    by_id = {int(item.id or 0): item for item in catalog_rows}
    by_code = {_upper(item.activity_code): item for item in catalog_rows if _upper(item.activity_code)}

    for row in rows:
        mapping_id = int(row.get("pms_mapping_id") or 0)
        step_codes = _activity_pms_step_codes(row)
        if mapping_id <= 0 and not step_codes:
            continue
        catalog_id = _activity_catalog_id_from_ref(row.get("external_ref"))
        catalog = by_id.get(catalog_id) if catalog_id > 0 else None
        if catalog is None:
            catalog = by_code.get(_upper(row.get("activity_code")))
        mapping = getattr(catalog, "pms_mapping", None) if catalog is not None else None
        if mapping is None:
            continue
        if not _activity_pms_mapping_supports_steps(mapping, step_codes):
            continue
        current_mapping_id = int(mapping.id or 0)
        if current_mapping_id > 0 and current_mapping_id != mapping_id:
            row["pms_mapping_id"] = current_mapping_id
            active_codes = _activity_pms_mapping_active_step_codes(mapping)
            _clear_activity_pms_step_if_unsupported(
                row,
                active_codes,
                code_field="pms_step_code",
                title_field="pms_step_title",
                weight_field="pms_step_weight_pct",
            )
            _clear_activity_pms_step_if_unsupported(
                row,
                active_codes,
                code_field="supervisor_pms_step_code",
                title_field="supervisor_pms_step_title",
                weight_field="supervisor_pms_step_weight_pct",
            )


def _apply_activity_pms_snapshots(
    db: Session,
    rows: list[dict[str, Any]] | None,
    *,
    project_code: str | None = None,
) -> list[dict[str, Any]] | None:
    if rows is None:
        return None
    _refresh_activity_pms_mapping_refs(db, rows, project_code=project_code)
    mapping_ids = sorted({int(row.get("pms_mapping_id") or 0) for row in rows if int(row.get("pms_mapping_id") or 0) > 0})
    mappings: dict[int, SiteLogActivityPmsMapping] = {}
    if mapping_ids:
        loaded = (
            db.query(SiteLogActivityPmsMapping)
            .options(
                joinedload(SiteLogActivityPmsMapping.template),
                selectinload(SiteLogActivityPmsMapping.steps),
            )
            .filter(SiteLogActivityPmsMapping.id.in_(mapping_ids))
            .all()
        )
        mappings = {int(row.id or 0): row for row in loaded}

    def apply_step_snapshot(
        row: dict[str, Any],
        mapping: SiteLogActivityPmsMapping,
        *,
        code_field: str,
        title_field: str,
        weight_field: str,
        label: str,
    ) -> None:
        step_code = _upper(row.get(code_field))
        if not step_code:
            row[code_field] = None
            row[title_field] = None
            row[weight_field] = None
            return
        step = next((item for item in mapping.steps or [] if bool(item.is_active) and _upper(item.step_code) == step_code), None)
        if not step:
            raise HTTPException(status_code=400, detail=f"{label} is not valid for the selected activity: {step_code}")
        row[code_field] = _upper(step.step_code)
        row[title_field] = _norm(step.step_title) or None
        row[weight_field] = float(step.weight_pct or 0)

    for row in rows:
        mapping_id = int(row.get("pms_mapping_id") or 0)
        if mapping_id <= 0:
            row["pms_mapping_id"] = None
            row["pms_template_code"] = None
            row["pms_template_title"] = None
            row["pms_template_version"] = None
            row["pms_step_code"] = None
            row["pms_step_title"] = None
            row["pms_step_weight_pct"] = None
            row["supervisor_pms_step_code"] = None
            row["supervisor_pms_step_title"] = None
            row["supervisor_pms_step_weight_pct"] = None
            continue
        mapping = mappings.get(mapping_id)
        if not mapping:
            raise HTTPException(status_code=404, detail=f"PMS mapping not found: {mapping_id}")
        row["pms_template_code"] = _upper(mapping.template_code)
        row["pms_template_title"] = _norm(mapping.template_title) or None
        row["pms_template_version"] = int(mapping.snapshot_version or 1)
        apply_step_snapshot(
            row,
            mapping,
            code_field="pms_step_code",
            title_field="pms_step_title",
            weight_field="pms_step_weight_pct",
            label="PMS step",
        )
        apply_step_snapshot(
            row,
            mapping,
            code_field="supervisor_pms_step_code",
            title_field="supervisor_pms_step_title",
            weight_field="supervisor_pms_step_weight_pct",
            label="Supervisor PMS step",
        )
    return rows


def _sanitize_material(rows: list[MaterialIn] | None) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for i, r in enumerate(rows or []):
        row = {
            "id": _to_int(r.id),
            "material_code": _upper(r.material_code) or None,
            "title": _norm(r.title) or None,
            "consumption_block": _norm(r.consumption_block) or None,
            "consumption_location": _norm(r.consumption_location) or None,
            "consumption_floor": _norm(r.consumption_floor) or None,
            "unit": _norm(r.unit) or None,
            "incoming_quantity": _to_float(r.incoming_quantity),
            "consumed_quantity": _to_float(r.consumed_quantity),
            "cumulative_quantity": _to_float(r.cumulative_quantity),
            "note": _norm(r.note) or None,
            "sort_order": int(r.sort_order if r.sort_order is not None else i),
        }
        if any(
            [
                row["material_code"],
                row["title"],
                row["consumption_block"],
                row["consumption_location"],
                row["consumption_floor"],
                row["unit"],
                row["incoming_quantity"] is not None,
                row["consumed_quantity"] is not None,
                row["cumulative_quantity"] is not None,
                row["note"],
            ]
        ):
            out.append(row)
    return out


def _sanitize_issue(rows: list[IssueIn] | None) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for i, r in enumerate(rows or []):
        review_status = _normalize_issue_review_status(r.review_status)
        review_note = _norm(r.review_note) or None
        if review_status == "REJECTED" and not review_note:
            raise HTTPException(status_code=400, detail="Review note is required when an issue is rejected.")
        row = {
            "id": _to_int(r.id),
            "issue_type": _upper(r.issue_type) or None,
            "description": _norm(r.description) or None,
            "responsible_party": _norm(r.responsible_party) or None,
            "due_date": _to_day_start(r.due_date),
            "status": _norm(r.status) or None,
            "note": _norm(r.note) or None,
            "sort_order": int(r.sort_order if r.sort_order is not None else i),
        }
        if review_status is not None:
            row["review_status"] = review_status
        if review_note is not None:
            row["review_note"] = review_note
        if any(
            [
                row["issue_type"],
                row["description"],
                row["responsible_party"],
                row["due_date"] is not None,
                row["status"],
                row["note"],
                row.get("review_status"),
                row.get("review_note"),
            ]
        ):
            out.append(row)
    return out


def _validate_issue_rows(
    db: Session,
    rows: list[dict[str, Any]] | None,
    *,
    existing_rows: list[SiteLogIssueRow] | None = None,
) -> list[dict[str, Any]] | None:
    if rows is None:
        return None
    valid_codes = {
        _upper(code)
        for (code,) in db.query(SiteLogIssueTypeCatalog.code)
        .filter(SiteLogIssueTypeCatalog.is_active == True)
        .all()
    }
    existing_by_id = {int(item.id or 0): _upper(item.issue_type) for item in existing_rows or [] if int(item.id or 0) > 0}
    existing_by_sort = {int(item.sort_order or 0): _upper(item.issue_type) for item in existing_rows or []}
    for row in rows:
        code = _upper(row.get("issue_type"))
        if not code:
            row["issue_type"] = None
            continue
        if code in valid_codes:
            row["issue_type"] = code
            continue
        row_id = _to_int(row.get("id"))
        sort_order = int(_to_int(row.get("sort_order")) or 0)
        unchanged_legacy = (row_id and existing_by_id.get(row_id) == code) or existing_by_sort.get(sort_order) == code
        if unchanged_legacy:
            row["issue_type"] = code
            continue
        raise HTTPException(status_code=400, detail=f"Invalid issue_type: {code}")
    return rows


def _sanitize_attachment_rows(db: Session, rows: list[AttachmentRowIn] | None) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    valid_attachment_ids = {
        int(row.id or 0): True
        for row in db.query(SiteLogAttachment.id).all()
    }
    for i, r in enumerate(rows or []):
        linked_attachment_id = _to_int(r.linked_attachment_id)
        if linked_attachment_id and linked_attachment_id not in valid_attachment_ids:
            raise HTTPException(status_code=404, detail=f"Linked attachment not found: {linked_attachment_id}")
        row = {
            "id": _to_int(r.id),
            "attachment_type": _norm(r.attachment_type) or None,
            "title": _norm(r.title) or None,
            "reference_no": _norm(r.reference_no) or None,
            "note": _norm(r.note) or None,
            "linked_attachment_id": linked_attachment_id,
            "sort_order": int(r.sort_order if r.sort_order is not None else i),
        }
        if any([row["attachment_type"], row["title"], row["reference_no"], row["note"], row["linked_attachment_id"]]):
            out.append(row)
    return out


def _ensure_attachment_links_for_log(
    db: Session,
    log_id: int | None,
    attachment_rows: list[dict[str, Any]] | None,
) -> None:
    if not attachment_rows:
        return
    if not log_id:
        if any(item.get("linked_attachment_id") for item in attachment_rows):
            raise HTTPException(status_code=400, detail="Linked attachments are available only after the site log is saved.")
        return
    for item in attachment_rows:
        linked_attachment_id = _to_int(item.get("linked_attachment_id"))
        if not linked_attachment_id:
            continue
        linked_log_id = _to_int(db.query(SiteLogAttachment.site_log_id).filter(SiteLogAttachment.id == linked_attachment_id).scalar())
        if linked_log_id != int(log_id):
            raise HTTPException(status_code=400, detail="Linked attachment must belong to the same site log.")


def _apply_qc_snapshot_to_row(
    row: SiteLog,
    *,
    db: Session,
    project_code: str | None,
    organization_id: int | None,
    log_date: date | datetime | None,
    qc_open_punch_count: int | None,
    qc_summary_note: str | None,
) -> None:
    snapshot = _build_qc_snapshot(
        db,
        project_code=project_code,
        organization_id=organization_id,
        log_date=log_date,
    )
    row.qc_test_count = int(snapshot.get("qc_test_count") or 0)
    row.qc_inspection_count = int(snapshot.get("qc_inspection_count") or 0)
    row.qc_open_ncr_count = int(snapshot.get("qc_open_ncr_count") or 0)
    row.qc_snapshot_at = datetime.utcnow()
    row.qc_open_punch_count = _to_int(qc_open_punch_count)
    row.qc_summary_note = _norm(qc_summary_note) or None


def _replace_rows(
    row: SiteLog,
    manpower: list[dict[str, Any]] | None,
    equipment: list[dict[str, Any]] | None,
    activity: list[dict[str, Any]] | None,
    material: list[dict[str, Any]] | None = None,
    issue: list[dict[str, Any]] | None = None,
    attachment_rows: list[dict[str, Any]] | None = None,
) -> None:
    def sync_collection(attr_name: str, model: Any, payload_rows: list[dict[str, Any]] | None) -> None:
        if payload_rows is None:
            return
        collection = getattr(row, attr_name)
        existing_rows = list(collection or [])
        by_id = {int(item.id or 0): item for item in existing_rows if int(item.id or 0) > 0}
        by_sort_order = {int(item.sort_order or 0): item for item in existing_rows}
        used_ids: set[int] = set()
        next_rows = []
        for payload in payload_rows:
            values = dict(payload)
            payload_id = _to_int(values.pop("id", None))
            target = by_id.get(int(payload_id or 0)) if payload_id else None
            if target is None:
                sort_order = int(_to_int(values.get("sort_order")) or 0)
                candidate = by_sort_order.get(sort_order)
                candidate_id = int(candidate.id or 0) if candidate is not None else 0
                if candidate is not None and candidate_id not in used_ids:
                    target = candidate
            if target is None:
                target = model()
            for field_name, field_value in values.items():
                setattr(target, field_name, field_value)
            target_id = int(target.id or 0)
            if target_id > 0:
                used_ids.add(target_id)
            next_rows.append(target)
        collection[:] = next_rows

    sync_collection("manpower_rows", SiteLogManpowerRow, manpower)
    sync_collection("equipment_rows", SiteLogEquipmentRow, equipment)
    sync_collection("activity_rows", SiteLogActivityRow, activity)
    sync_collection("material_rows", SiteLogMaterialRow, material)
    sync_collection("issue_rows", SiteLogIssueRow, issue)
    sync_collection("attachment_rows", SiteLogAttachmentRow, attachment_rows)


def _verify_update_rows(
    row: SiteLog,
    manpower: list[dict[str, Any]],
    equipment: list[dict[str, Any]],
    activity: list[dict[str, Any]],
    issue: list[dict[str, Any]],
    *,
    user_id: int | None = None,
) -> None:
    if manpower:
        current = {int(x.sort_order or 0): x for x in row.manpower_rows}
        for p in manpower:
            key = int(p.get("sort_order") or 0)
            target = current.get(key) or SiteLogManpowerRow(sort_order=key)
            if target not in row.manpower_rows:
                row.manpower_rows.append(target)
            if p.get("verified_count") is not None:
                target.verified_count = p.get("verified_count")
            if p.get("verified_hours") is not None:
                target.verified_hours = p.get("verified_hours")
            if p.get("note") is not None:
                target.note = p.get("note")
    if equipment:
        current = {int(x.sort_order or 0): x for x in row.equipment_rows}
        for p in equipment:
            key = int(p.get("sort_order") or 0)
            target = current.get(key) or SiteLogEquipmentRow(sort_order=key)
            if target not in row.equipment_rows:
                row.equipment_rows.append(target)
            if p.get("verified_count") is not None:
                target.verified_count = p.get("verified_count")
            if p.get("verified_status") is not None:
                target.verified_status = p.get("verified_status")
            if p.get("verified_hours") is not None:
                target.verified_hours = p.get("verified_hours")
            if p.get("note") is not None:
                target.note = p.get("note")
    if activity:
        current = {int(x.sort_order or 0): x for x in row.activity_rows}
        for p in activity:
            key = int(p.get("sort_order") or 0)
            target = current.get(key) or SiteLogActivityRow(sort_order=key, source_system="MANUAL")
            if target not in row.activity_rows:
                row.activity_rows.append(target)
            if "pms_mapping_id" in p:
                target.pms_mapping_id = p.get("pms_mapping_id")
                target.pms_template_code = p.get("pms_template_code")
                target.pms_template_title = p.get("pms_template_title")
                target.pms_template_version = p.get("pms_template_version")
                target.pms_step_code = p.get("pms_step_code")
                target.pms_step_title = p.get("pms_step_title")
                target.pms_step_weight_pct = p.get("pms_step_weight_pct")
            if "supervisor_pms_step_code" in p:
                target.supervisor_pms_step_code = p.get("supervisor_pms_step_code")
                target.supervisor_pms_step_title = p.get("supervisor_pms_step_title")
                target.supervisor_pms_step_weight_pct = p.get("supervisor_pms_step_weight_pct")
            if p.get("verified_progress_pct") is not None:
                target.verified_progress_pct = p.get("verified_progress_pct")
            if p.get("note") is not None:
                target.note = p.get("note")
    if issue:
        current = {int(x.sort_order or 0): x for x in row.issue_rows}
        for p in issue:
            key = int(p.get("sort_order") or 0)
            target = current.get(key)
            if target is None:
                raise HTTPException(status_code=400, detail=f"Issue row not found for review: {key}")
            review_status = _normalize_issue_review_status(p.get("review_status"))
            review_note = _norm(p.get("review_note")) or None
            if review_status == "REJECTED" and not review_note:
                raise HTTPException(status_code=400, detail="Review note is required when an issue is rejected.")
            if review_status is not None:
                target.review_status = review_status
                target.reviewed_by_user_id = user_id
                target.reviewed_at = datetime.utcnow()
            if review_note is not None:
                target.review_note = review_note
                if not target.reviewed_at:
                    target.reviewed_at = datetime.utcnow()
                if user_id and not target.reviewed_by_user_id:
                    target.reviewed_by_user_id = user_id


def _apply_consultant_review_payload(db: Session, row: SiteLog, payload: VerifyIn, user: User) -> None:
    activity = _sanitize_activity(payload.activity_rows)
    activity = _apply_activity_pms_snapshots(db, activity, project_code=row.project_code) if activity else activity
    _verify_update_rows(
        row,
        _sanitize_manpower(payload.manpower_rows),
        _sanitize_equipment(payload.equipment_rows),
        activity,
        _sanitize_issue(payload.issue_rows),
        user_id=getattr(user, "id", None),
    )


def _site_log_floor_catalog(db: Session) -> list[dict[str, str]]:
    level_rows = db.query(Level).order_by(Level.sort_order.asc(), Level.code.asc()).all()
    floors: list[dict[str, str]] = []
    for level in level_rows:
        value = _upper(level.code)
        if not value:
            continue
        label_parts = [value, _norm(level.name_p) or _norm(level.name_e)]
        label = " - ".join(part for part in label_parts if part) or value
        floors.append({"value": value, "label": label})
    return floors


@router.get("/catalog")
def catalog(db: Session = Depends(get_db), user: User = Depends(require_permission("site_logs:read"))):
    projects = apply_scope_query_filters(db.query(Project), db, user, project_column=Project.code, discipline_column=None).order_by(Project.code.asc()).all()
    disciplines = apply_scope_query_filters(db.query(Discipline), db, user, project_column=None, discipline_column=Discipline.code).order_by(Discipline.code.asc()).all()
    blocks = (
        apply_scope_query_filters(
            db.query(Block).filter(Block.is_active == True),
            db,
            user,
            project_column=Block.project_code,
            discipline_column=None,
        )
        .order_by(Block.project_code.asc(), Block.sort_order.asc(), Block.code.asc())
        .all()
    )
    orgs = (
        apply_organization_query_filters(
            db.query(Organization)
            .options(joinedload(Organization.contracts).joinedload(OrganizationContract.block))
            .filter(Organization.is_active == True),
            db,
            user,
            organization_column=Organization.id,
        )
        .order_by(Organization.name.asc())
        .all()
    )
    statuses = db.query(SiteLogWorkflowStatus).filter(SiteLogWorkflowStatus.is_active == True).order_by(SiteLogWorkflowStatus.sort_order.asc(), SiteLogWorkflowStatus.code.asc()).all()
    role_catalog = db.query(SiteLogRoleCatalog).filter(SiteLogRoleCatalog.is_active == True).order_by(SiteLogRoleCatalog.sort_order.asc(), SiteLogRoleCatalog.code.asc()).all()
    work_section_catalog = db.query(SiteLogWorkSectionCatalog).filter(SiteLogWorkSectionCatalog.is_active == True).order_by(SiteLogWorkSectionCatalog.sort_order.asc(), SiteLogWorkSectionCatalog.code.asc()).all()
    location_catalog = (
        apply_scope_query_filters(
            db.query(SiteLogLocationCatalog).filter(SiteLogLocationCatalog.is_active == True),
            db,
            user,
            project_column=SiteLogLocationCatalog.project_code,
            discipline_column=None,
        )
        .order_by(SiteLogLocationCatalog.project_code.asc(), SiteLogLocationCatalog.sort_order.asc(), SiteLogLocationCatalog.code.asc())
        .all()
    )
    floor_catalog = _site_log_floor_catalog(db)
    equipment_catalog = db.query(SiteLogEquipmentCatalog).filter(SiteLogEquipmentCatalog.is_active == True).order_by(SiteLogEquipmentCatalog.sort_order.asc(), SiteLogEquipmentCatalog.code.asc()).all()
    try:
        unit_catalog = (
            db.query(SiteLogUnitCatalog)
            .filter(SiteLogUnitCatalog.is_active == True)
            .order_by(SiteLogUnitCatalog.sort_order.asc(), SiteLogUnitCatalog.code.asc())
            .all()
            if inspect(db.get_bind()).has_table("site_log_unit_catalog")
            else []
        )
    except Exception:
        unit_catalog = []
    material_has_meta = _material_catalog_has_excel_columns(db)
    material_catalog_rows = _material_catalog_query(db).filter(SiteLogMaterialCatalog.is_active == True).order_by(SiteLogMaterialCatalog.sort_order.asc(), SiteLogMaterialCatalog.code.asc()).all()
    equipment_status_catalog = db.query(SiteLogEquipmentStatusCatalog).filter(SiteLogEquipmentStatusCatalog.is_active == True).order_by(SiteLogEquipmentStatusCatalog.sort_order.asc(), SiteLogEquipmentStatusCatalog.code.asc()).all()
    attachment_type_catalog = db.query(SiteLogAttachmentTypeCatalog).filter(SiteLogAttachmentTypeCatalog.is_active == True).order_by(SiteLogAttachmentTypeCatalog.sort_order.asc(), SiteLogAttachmentTypeCatalog.code.asc()).all()
    issue_type_catalog = db.query(SiteLogIssueTypeCatalog).filter(SiteLogIssueTypeCatalog.is_active == True).order_by(SiteLogIssueTypeCatalog.sort_order.asc(), SiteLogIssueTypeCatalog.code.asc()).all()
    shift_catalog = db.query(SiteLogShiftCatalog).filter(SiteLogShiftCatalog.is_active == True).order_by(SiteLogShiftCatalog.sort_order.asc(), SiteLogShiftCatalog.code.asc()).all()
    weather_catalog = db.query(SiteLogWeatherCatalog).filter(SiteLogWeatherCatalog.is_active == True).order_by(SiteLogWeatherCatalog.sort_order.asc(), SiteLogWeatherCatalog.code.asc()).all()
    material_query = (
        db.query(SiteLogMaterialRow.material_code, SiteLogMaterialRow.title, SiteLogMaterialRow.unit)
        .join(SiteLog, SiteLog.id == SiteLogMaterialRow.site_log_id)
        .filter(or_(SiteLogMaterialRow.material_code.isnot(None), SiteLogMaterialRow.title.isnot(None)))
    )
    material_query = apply_scope_query_filters(material_query, db, user, project_column=SiteLog.project_code, discipline_column=None)
    material_query = apply_organization_query_filters(material_query, db, user, organization_column=SiteLog.organization_id)
    material_rows = material_query.order_by(SiteLogMaterialRow.title.asc(), SiteLogMaterialRow.material_code.asc()).limit(500).all()
    material_catalog: list[dict[str, str | None]] = [
        {
            "code": x.code,
            "label": x.label,
            "category": _norm(getattr(x, "category", None)) or None if material_has_meta else None,
            "main_group": _norm(getattr(x, "main_group", None)) or None if material_has_meta else None,
            "subgroup": _norm(getattr(x, "subgroup", None)) or None if material_has_meta else None,
            "unit": _norm(getattr(x, "unit", None)) or None if material_has_meta else None,
        }
        for x in material_catalog_rows
    ]
    seen_materials: set[tuple[str, str]] = {
        (_upper(x.code), _norm(x.label)) for x in material_catalog_rows
    }
    for material_code, title, unit in material_rows:
        code = _upper(material_code)
        label = _norm(title)
        if not code and not label:
            continue
        key = (code, label)
        if key in seen_materials:
            continue
        seen_materials.add(key)
        material_catalog.append({"code": code, "label": label or code, "unit": _norm(unit) or None})
    floor_label_by_code = {item["value"]: item["label"] for item in floor_catalog}
    return {
        "ok": True,
        "log_types": [{"code": "DAILY", "label": "Daily Report"}, {"code": "WEEKLY", "label": "Weekly Report"}, {"code": "SAFETY_INCIDENT", "label": "Safety Incident"}],
        "work_statuses": [
            {"code": "ACTIVE", "label": WORK_STATUS_LABELS["ACTIVE"], "sort_order": 10},
            {"code": "HOLIDAY", "label": WORK_STATUS_LABELS["HOLIDAY"], "sort_order": 20},
            {"code": "INACTIVE", "label": WORK_STATUS_LABELS["INACTIVE"], "sort_order": 30},
        ],
        "workflow_statuses": [{"code": x.code, "label": x.label, "sort_order": x.sort_order} for x in statuses],
        "section_codes": sorted(list(SECTIONS)),
        "projects": [{"code": x.code, "name": x.name_e or x.name_p or x.code} for x in projects],
        "disciplines": [{"code": x.code, "name": x.name_e or x.name_p or x.code} for x in disciplines],
        "blocks": [
            {
                "id": x.id,
                "project_code": x.project_code,
                "code": x.code,
                "name": x.name_e or x.name_p or x.code,
                "label": x.name_e or x.name_p or x.code,
                "name_e": x.name_e,
                "name_p": x.name_p,
                "sort_order": x.sort_order,
            }
            for x in blocks
        ],
        "organizations": [
            {
                "id": x.id,
                "name": x.name,
                "org_type": x.org_type,
                "contracts": [
                    {
                        "id": c.id,
                        "organization_id": c.organization_id,
                        "contract_number": c.contract_number,
                        "subject": c.subject,
                        "block_id": c.block_id,
                        "block_name": (c.block.name_e or c.block.name_p or c.block.code) if c.block else None,
                    }
                    for c in x.contracts
                ],
            }
            for x in orgs
        ],
        "role_catalog": [{"code": x.code, "label": x.label} for x in role_catalog],
        "work_section_catalog": [{"code": x.code, "label": x.label} for x in work_section_catalog],
        "location_catalog": [
            {
                "id": x.id,
                "project_code": x.project_code,
                "code": x.code,
                "label": x.label,
                "floor_code": _upper(getattr(x, "floor_code", None)) or None,
                "floor_label": floor_label_by_code.get(_upper(getattr(x, "floor_code", None))) or None,
            }
            for x in location_catalog
        ],
        "floor_catalog": floor_catalog,
        "equipment_catalog": [{"code": x.code, "label": x.label} for x in equipment_catalog],
        "unit_catalog": [{"code": x.code, "label": x.label} for x in unit_catalog],
        "material_catalog": material_catalog,
        "equipment_status_catalog": [{"code": x.code, "label": x.label} for x in equipment_status_catalog],
        "attachment_type_catalog": [{"code": x.code, "label": x.label} for x in attachment_type_catalog],
        "issue_type_catalog": [{"code": x.code, "label": x.label} for x in issue_type_catalog],
        "shift_catalog": [{"code": x.code, "label": x.label} for x in shift_catalog],
        "weather_catalog": [{"code": x.code, "label": x.label} for x in weather_catalog],
    }


@router.get("/activity-options")
def activity_options(
    project_code: str = Query(..., min_length=1),
    organization_id: Optional[int] = Query(default=None, ge=1),
    organization_contract_id: Optional[int] = Query(default=None, ge=1),
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("site_logs:read")),
):
    project_value = _upper(project_code)
    _check_project_exists(db, project_value)
    enforce_scope_access(db, user, project_code=project_value)
    _check_optional_org(db, organization_id)
    if organization_id:
        enforce_organization_access(db, user, organization_id=organization_id)
    contract = _check_optional_org_contract(db, organization_contract_id, organization_id)
    items = _load_activity_option_rows(
        db,
        project_code=project_value,
        organization_id=organization_id or getattr(contract, "organization_id", None),
        organization_contract_id=organization_contract_id,
    )
    return {
        "ok": True,
        "project_code": project_value,
        "organization_id": organization_id or getattr(contract, "organization_id", None),
        "organization_contract_id": organization_contract_id,
        "data": items,
    }


@router.get("/qc-snapshot")
def qc_snapshot(
    project_code: str = Query(..., min_length=1),
    organization_id: Optional[int] = Query(default=None, ge=1),
    log_date: datetime | date = Query(...),
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("site_logs:read")),
):
    project_value = _upper(project_code)
    _check_project_exists(db, project_value)
    enforce_scope_access(db, user, project_code=project_value)
    _check_optional_org(db, organization_id)
    if organization_id:
        enforce_organization_access(db, user, organization_id=organization_id)
    snapshot = _build_qc_snapshot(
        db,
        project_code=project_value,
        organization_id=organization_id,
        log_date=log_date,
    )
    snapshot["ok"] = True
    snapshot["project_code"] = project_value
    snapshot["organization_id"] = organization_id
    snapshot["log_date"] = _to_iso(_to_day_start(log_date))
    return snapshot


def _cumulative_snapshot_key(*values: Any) -> str:
    return "|".join(_upper(value) for value in values)


def _site_log_previous_cumulative_query(
    q: Any,
    *,
    log_date: datetime | date,
    exclude_log_id: int | None = None,
) -> Any:
    day_start = _to_day_start(log_date)
    if not day_start:
        raise HTTPException(status_code=400, detail="log_date is invalid")
    if exclude_log_id:
        return q.filter(
            or_(
                SiteLog.log_date < day_start,
                and_(SiteLog.log_date == day_start, SiteLog.id < int(exclude_log_id)),
            )
        )
    return q.filter(SiteLog.log_date < day_start)


@router.get("/cumulative-snapshot")
def cumulative_snapshot(
    project_code: str = Query(..., min_length=1),
    organization_id: Optional[int] = Query(default=None, ge=1),
    organization_contract_id: Optional[int] = Query(default=None, ge=1),
    log_date: datetime | date = Query(...),
    exclude_log_id: Optional[int] = Query(default=None, ge=1),
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("site_logs:read")),
):
    project_value = _upper(project_code)
    _check_project_exists(db, project_value)
    enforce_scope_access(db, user, project_code=project_value)
    selected_contract = _check_optional_org_contract(db, organization_contract_id, organization_id)
    effective_organization_id = organization_id or getattr(selected_contract, "organization_id", None)
    _check_optional_org(db, effective_organization_id)
    if effective_organization_id:
        enforce_organization_access(db, user, organization_id=int(effective_organization_id))

    activity_q = (
        db.query(SiteLogActivityRow, SiteLog)
        .join(SiteLog, SiteLog.id == SiteLogActivityRow.site_log_id)
        .filter(SiteLog.project_code == project_value)
    )
    material_q = (
        db.query(SiteLogMaterialRow, SiteLog)
        .join(SiteLog, SiteLog.id == SiteLogMaterialRow.site_log_id)
        .filter(SiteLog.project_code == project_value)
    )
    activity_q = apply_scope_query_filters(activity_q, db, user, project_column=SiteLog.project_code, discipline_column=None)
    material_q = apply_scope_query_filters(material_q, db, user, project_column=SiteLog.project_code, discipline_column=None)
    activity_q = apply_organization_query_filters(activity_q, db, user, organization_column=SiteLog.organization_id)
    material_q = apply_organization_query_filters(material_q, db, user, organization_column=SiteLog.organization_id)
    if effective_organization_id:
        activity_q = activity_q.filter(SiteLog.organization_id == int(effective_organization_id))
        material_q = material_q.filter(SiteLog.organization_id == int(effective_organization_id))
    if organization_contract_id:
        activity_q = activity_q.filter(SiteLog.organization_contract_id == int(organization_contract_id))
        material_q = material_q.filter(SiteLog.organization_contract_id == int(organization_contract_id))

    activity_q = _site_log_previous_cumulative_query(activity_q, log_date=log_date, exclude_log_id=exclude_log_id)
    material_q = _site_log_previous_cumulative_query(material_q, log_date=log_date, exclude_log_id=exclude_log_id)

    activity: dict[str, dict[str, Any]] = {}
    for row, log in activity_q.order_by(SiteLog.log_date.asc(), SiteLog.id.asc(), SiteLogActivityRow.sort_order.asc(), SiteLogActivityRow.id.asc()).all():
        key = _cumulative_snapshot_key(row.activity_code, row.block, row.floor)
        if not key.replace("|", ""):
            continue
        previous = float(activity.get(key, {}).get("previous_cumulative_quantity") or 0)
        today = float(row.today_quantity or 0)
        cumulative = float(row.cumulative_quantity) if row.cumulative_quantity is not None else previous + today
        activity[key] = {
            "previous_cumulative_quantity": round(cumulative, 6),
            "last_log_id": log.id,
            "last_log_no": log.log_no,
            "last_log_date": _to_iso(log.log_date),
        }

    material: dict[str, dict[str, Any]] = {}
    for row, log in material_q.order_by(SiteLog.log_date.asc(), SiteLog.id.asc(), SiteLogMaterialRow.sort_order.asc(), SiteLogMaterialRow.id.asc()).all():
        key = _cumulative_snapshot_key(row.material_code, row.consumption_block, row.consumption_location, row.consumption_floor, row.unit)
        if not key.replace("|", ""):
            continue
        previous = float(material.get(key, {}).get("previous_cumulative_quantity") or 0)
        consumed = float(row.consumed_quantity or 0)
        cumulative = float(row.cumulative_quantity) if row.cumulative_quantity is not None else previous + consumed
        material[key] = {
            "previous_cumulative_quantity": round(cumulative, 6),
            "last_log_id": log.id,
            "last_log_no": log.log_no,
            "last_log_date": _to_iso(log.log_date),
        }

    return {
        "ok": True,
        "project_code": project_value,
        "organization_id": effective_organization_id,
        "organization_contract_id": organization_contract_id,
        "log_date": _to_iso(_to_day_start(log_date)),
        "activity": activity,
        "material": material,
    }


@router.get("/list")
def list_logs(
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=500),
    module_key: Optional[str] = Query(default=None),
    tab_key: Optional[str] = Query(default=None),
    search: Optional[str] = Query(default=None),
    project_code: Optional[str] = Query(default=None),
    discipline_code: Optional[str] = Query(default=None),
    organization_id: Optional[int] = Query(default=None, ge=1),
    organization_contract_id: Optional[int] = Query(default=None, ge=1),
    log_type: Optional[str] = Query(default=None),
    status_code: Optional[str] = Query(default=None),
    work_status: Optional[str] = Query(default=None),
    log_date_from: Optional[str] = Query(default=None),
    log_date_to: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("site_logs:read")),
):
    q = db.query(SiteLog).options(
        load_only(
            SiteLog.id,
            SiteLog.log_no,
            SiteLog.log_type,
            SiteLog.project_code,
            SiteLog.discipline_code,
            SiteLog.organization_id,
            SiteLog.organization_contract_id,
            SiteLog.log_date,
            SiteLog.work_status,
            SiteLog.shift,
            SiteLog.contract_number,
            SiteLog.contract_subject,
            SiteLog.contract_block,
            SiteLog.qc_test_count,
            SiteLog.qc_inspection_count,
            SiteLog.qc_open_ncr_count,
            SiteLog.qc_open_punch_count,
            SiteLog.qc_summary_note,
            SiteLog.qc_snapshot_at,
            SiteLog.weather,
            SiteLog.summary,
            SiteLog.current_work_summary,
            SiteLog.next_plan_summary,
            SiteLog.status_code,
            SiteLog.created_by_id,
            SiteLog.submitted_by_id,
            SiteLog.submitted_at,
            SiteLog.verified_by_id,
            SiteLog.verified_at,
            SiteLog.created_at,
            SiteLog.updated_at,
        ),
        joinedload(SiteLog.organization).load_only(Organization.id, Organization.name),
        joinedload(SiteLog.created_by).load_only(DbUser.id, DbUser.full_name),
        joinedload(SiteLog.submitted_by).load_only(DbUser.id, DbUser.full_name),
        joinedload(SiteLog.verified_by).load_only(DbUser.id, DbUser.full_name),
    )
    q = apply_scope_query_filters(q, db, user, project_column=SiteLog.project_code, discipline_column=None)
    q = apply_organization_query_filters(q, db, user, organization_column=SiteLog.organization_id)
    selected_contract = _check_optional_org_contract(db, organization_contract_id, organization_id)
    if organization_id:
        _check_optional_org(db, organization_id)
        enforce_organization_access(db, user, organization_id=organization_id)
        q = q.filter(SiteLog.organization_id == organization_id)
    if selected_contract and getattr(selected_contract, "organization_id", None):
        enforce_organization_access(db, user, organization_id=int(selected_contract.organization_id))
    if organization_contract_id:
        q = q.filter(SiteLog.organization_contract_id == organization_contract_id)
    if project_code:
        q = q.filter(SiteLog.project_code == _upper(project_code))
    if discipline_code:
        q = q.filter(SiteLog.discipline_code == _upper(discipline_code))
    if log_type:
        q = q.filter(SiteLog.log_type == _normalize_log_type(log_type))
    if status_code:
        q = q.filter(SiteLog.status_code == _normalize_status(status_code))
    if work_status:
        q = q.filter(SiteLog.work_status == _normalize_work_status(work_status))
    if log_date_from:
        q = q.filter(SiteLog.log_date >= _parse_query_day(log_date_from, "log_date_from"))
    if log_date_to:
        d = _parse_query_day(log_date_to, "log_date_to")
        if d:
            q = q.filter(SiteLog.log_date <= d.replace(hour=23, minute=59, second=59))
    if _norm(module_key).lower() == "consultant" and _norm(tab_key).lower() == "inspection" and not status_code:
        q = q.filter(SiteLog.status_code == "SUBMITTED")
    if _norm(search):
        pattern = f"%{_norm(search)}%"
        q = q.filter(
            or_(
                SiteLog.log_no.ilike(pattern),
                SiteLog.summary.ilike(pattern),
                SiteLog.current_work_summary.ilike(pattern),
                SiteLog.next_plan_summary.ilike(pattern),
                SiteLog.contract_number.ilike(pattern),
                SiteLog.contract_subject.ilike(pattern),
                SiteLog.contract_block.ilike(pattern),
                SiteLog.qc_summary_note.ilike(pattern),
                SiteLog.weather.ilike(pattern),
                SiteLog.organization.has(Organization.name.ilike(pattern)),
            )
        )
    total = q.enable_eagerloads(False).order_by(None).count()
    rows = q.order_by(SiteLog.log_date.desc(), SiteLog.id.desc()).offset(skip).limit(limit).all()
    counts_by_id = site_log_list_counts(db, [int(row.id or 0) for row in rows])
    labels = _site_log_choice_labels(db)
    return {
        "ok": True,
        "total": total,
        "count": len(rows),
        "data": [
            serialize_site_log_list_row(x, counts_by_id.get(int(x.id or 0), {}), catalog_labels=labels)
            for x in rows
        ],
    }


@router.post("/create")
def create_log(payload: SiteLogCreateIn, db: Session = Depends(get_db), user: User = Depends(require_permission("site_logs:create"))):
    _require_contractor_flow(user)
    pcode = _upper(payload.project_code)
    dcode = _upper(payload.discipline_code)
    ltype = _normalize_log_type(payload.log_type)
    work_status = _normalize_work_status(payload.work_status)
    status = _normalize_status(payload.status_code, "DRAFT")
    if not _is_admin(user) and status != "DRAFT":
        raise HTTPException(status_code=400, detail="Contractor users can only create DRAFT site logs.")
    ldate = _to_day_start(payload.log_date)
    if not ldate:
        raise HTTPException(status_code=400, detail="log_date is required")
    _check_project_exists(db, pcode)
    _check_optional_discipline(db, dcode)
    enforce_scope_access(db, user, project_code=pcode)
    selected_contract = _check_optional_org_contract(db, payload.organization_contract_id, payload.organization_id)
    organization_id = payload.organization_id or getattr(selected_contract, "organization_id", None)
    _check_optional_org(db, organization_id)
    if organization_id:
        enforce_organization_access(db, user, organization_id=organization_id)
    organization_contract_id, contract_number, contract_subject, contract_block = _resolve_contract_snapshot(
        db,
        organization_id=organization_id,
        organization_contract_id=payload.organization_contract_id,
        contract_number=payload.contract_number,
        contract_subject=payload.contract_subject,
        contract_block=payload.contract_block,
    )
    manpower = _sanitize_manpower(payload.manpower_rows)
    equipment = _sanitize_equipment(payload.equipment_rows)
    activity = _sanitize_activity(payload.activity_rows)
    activity = _apply_activity_pms_snapshots(db, activity, project_code=pcode) or []
    activity = _validate_unique_activity_codes(activity) or []
    activity = _validate_activity_scope(db, pcode, activity) or []
    material = _sanitize_material(payload.material_rows)
    issue = _sanitize_issue(payload.issue_rows)
    issue = _validate_issue_rows(db, issue) or []
    attachment_rows = _sanitize_attachment_rows(db, payload.attachment_rows)
    shift_code = _validate_active_choice_code(db, SiteLogShiftCatalog, payload.shift, "shift")
    weather_code = _validate_active_choice_code(db, SiteLogWeatherCatalog, payload.weather, "weather")
    if not _is_admin(user) and _has_verified_payload(manpower, equipment, activity, issue):
        raise HTTPException(status_code=403, detail="Contractor users cannot write verified values.")
    row = SiteLog(
        log_no=_next_log_no(db, project_code=pcode, log_type=ltype, log_date=ldate),
        log_type=ltype,
        project_code=pcode,
        discipline_code=dcode or None,
        organization_id=organization_id,
        organization_contract_id=organization_contract_id,
        log_date=ldate,
        work_status=work_status,
        shift=shift_code,
        contract_number=contract_number,
        contract_subject=contract_subject,
        contract_block=contract_block,
        weather=weather_code,
        summary=_compose_summary_text(payload.current_work_summary, payload.next_plan_summary, payload.summary),
        current_work_summary=_norm(payload.current_work_summary) or None,
        next_plan_summary=_norm(payload.next_plan_summary) or None,
        status_code=status,
        created_by_id=getattr(user, "id", None),
        created_at=datetime.utcnow(),
        updated_at=datetime.utcnow(),
    )
    db.add(row)
    db.flush()
    _ensure_attachment_links_for_log(db, int(row.id), attachment_rows)
    _replace_rows(row, manpower, equipment, activity, material, issue, attachment_rows)
    _apply_qc_snapshot_to_row(
        row,
        db=db,
        project_code=pcode,
        organization_id=organization_id,
        log_date=ldate,
        qc_open_punch_count=payload.qc_open_punch_count,
        qc_summary_note=payload.qc_summary_note,
    )
    _record_status(db, site_log_id=int(row.id), from_status=None, to_status=status, user_id=getattr(user, "id", None))
    db.commit()
    return {"ok": True, "data": _serialize(_load_log_or_404(db, int(row.id)), include_rows=True, catalog_labels=_site_log_choice_labels(db))}

@router.get("/reports/volume")
def report_volume(
    project_code: Optional[str] = Query(default=None),
    discipline_code: Optional[str] = Query(default=None),
    log_type: Optional[str] = Query(default=None),
    log_date_from: Optional[datetime] = Query(default=None),
    log_date_to: Optional[datetime] = Query(default=None),
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("site_logs:report_read")),
):
    return build_site_log_volume_report(
        db,
        user,
        project_code=project_code,
        discipline_code=discipline_code,
        log_type=log_type,
        log_date_from=log_date_from,
        log_date_to=log_date_to,
    )


@router.get("/reports/variance")
def report_variance(
    project_code: Optional[str] = Query(default=None),
    discipline_code: Optional[str] = Query(default=None),
    log_type: Optional[str] = Query(default=None),
    log_date_from: Optional[datetime] = Query(default=None),
    log_date_to: Optional[datetime] = Query(default=None),
    limit: int = Query(default=1000, ge=1, le=5000),
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("site_logs:report_read")),
):
    return build_site_log_variance_report(
        db,
        user,
        project_code=project_code,
        discipline_code=discipline_code,
        log_type=log_type,
        log_date_from=log_date_from,
        log_date_to=log_date_to,
        limit=limit,
    )


@router.get("/reports/progress")
def report_progress(
    project_code: Optional[str] = Query(default=None),
    discipline_code: Optional[str] = Query(default=None),
    log_type: Optional[str] = Query(default=None),
    log_date_from: Optional[datetime] = Query(default=None),
    log_date_to: Optional[datetime] = Query(default=None),
    limit: int = Query(default=1000, ge=1, le=5000),
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("site_logs:report_read")),
):
    return build_site_log_progress_report(
        db,
        user,
        project_code=project_code,
        discipline_code=discipline_code,
        log_type=log_type,
        log_date_from=log_date_from,
        log_date_to=log_date_to,
        limit=limit,
    )


@router.get("/reports/table")
def report_table(
    project_code: Optional[str] = Query(default=None),
    discipline_code: Optional[str] = Query(default=None),
    log_type: Optional[str] = Query(default=None),
    status_code: Optional[str] = Query(default=None),
    organization_id: Optional[int] = Query(default=None, ge=1),
    organization_contract_id: Optional[int] = Query(default=None, ge=1),
    log_date_from: Optional[date] = Query(default=None),
    log_date_to: Optional[date] = Query(default=None),
    search: Optional[str] = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=5000),
    sort_by: str = Query(default="log_date"),
    sort_dir: str = Query(default="desc"),
    report_section: str = Query(default="general"),
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("site_logs:report_read")),
):
    return build_site_log_table_payload(
        db,
        user,
        project_code=project_code,
        discipline_code=discipline_code,
        log_type=log_type,
        status_code=status_code,
        organization_id=organization_id,
        organization_contract_id=organization_contract_id,
        log_date_from=log_date_from,
        log_date_to=log_date_to,
        search=search,
        page=page,
        page_size=page_size,
        sort_by=sort_by,
        sort_dir=sort_dir,
        report_section=report_section,
        catalog_labels=_site_log_choice_labels(
            db,
            include_material_meta=_norm(report_section).lower() in {"material", "site_material"},
        ),
    )


@router.get("/reports/table.csv")
def report_table_csv(
    project_code: Optional[str] = Query(default=None),
    discipline_code: Optional[str] = Query(default=None),
    log_type: Optional[str] = Query(default=None),
    status_code: Optional[str] = Query(default=None),
    organization_id: Optional[int] = Query(default=None, ge=1),
    organization_contract_id: Optional[int] = Query(default=None, ge=1),
    log_date_from: Optional[date] = Query(default=None),
    log_date_to: Optional[date] = Query(default=None),
    search: Optional[str] = Query(default=None),
    sort_by: str = Query(default="log_date"),
    sort_dir: str = Query(default="desc"),
    report_section: str = Query(default="general"),
    csv_format: str = Query(default="standard", alias="format"),
    db: Session = Depends(get_db),
    principal: User | PowerBiReportAccess = Depends(_site_log_csv_report_reader),
):
    try:
        normalized_csv_format = normalize_site_log_report_csv_format(csv_format)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    user = principal if isinstance(principal, User) else None
    bi_access = principal if isinstance(principal, PowerBiReportAccess) else None
    payload = build_site_log_table_payload(
        db,
        user,
        bi_access=bi_access,
        project_code=project_code,
        discipline_code=discipline_code,
        log_type=log_type,
        status_code=status_code,
        organization_id=organization_id,
        organization_contract_id=organization_contract_id,
        log_date_from=log_date_from,
        log_date_to=log_date_to,
        search=search,
        page=1,
        page_size=500,
        sort_by=sort_by,
        sort_dir=sort_dir,
        report_section=report_section,
        include_all_rows=True,
        catalog_labels=_site_log_choice_labels(
            db,
            include_material_meta=_norm(report_section).lower() in {"material", "site_material"},
        ),
    )
    filename = site_log_report_csv_filename(payload.get("report_section"))
    return StreamingResponse(
        BytesIO(site_log_report_csv_bytes(payload, csv_format=normalized_csv_format)),
        media_type="text/csv; charset=utf-8",
        headers=site_log_report_csv_headers(filename),
    )


@router.get("/{log_id}/pdf")
def download_log_pdf(log_id: int, db: Session = Depends(get_db), user: User = Depends(require_permission("site_logs:read"))):
    row = _load_log_or_404(db, log_id)
    _enforce_log_scope(db, user, row)
    payload = _serialize(row, include_rows=True, catalog_labels=_site_log_choice_labels(db))
    pdf_bytes = _build_site_log_pdf(payload)
    base_name = safe_name(_site_log_pdf_text(payload.get("log_no"), f"site-log-{log_id}")) or f"site-log-{log_id}"
    file_name = f"{base_name}.pdf"
    return StreamingResponse(
        BytesIO(pdf_bytes),
        media_type="application/pdf",
        headers={
            "Content-Disposition": f"attachment; filename=\"{file_name}\"; filename*=UTF-8''{quote(file_name)}",
            "Cache-Control": "no-store",
        },
    )


@router.get("/{log_id}")
def get_log(log_id: int, db: Session = Depends(get_db), user: User = Depends(require_permission("site_logs:read"))):
    row = _load_log_or_404(db, log_id)
    _enforce_log_scope(db, user, row)
    return {"ok": True, "data": _serialize(row, include_rows=True, catalog_labels=_site_log_choice_labels(db))}


@router.put("/{log_id}")
def update_log(log_id: int, payload: SiteLogUpdateIn, db: Session = Depends(get_db), user: User = Depends(require_permission("site_logs:update"))):
    _require_contractor_flow(user)
    row = _load_log_or_404(db, log_id)
    _enforce_log_scope(db, user, row)
    _enforce_editable_draft(row, user)
    fields = set(payload.model_fields_set or set())
    if "project_code" in fields and payload.project_code is not None:
        _check_project_exists(db, payload.project_code)
        enforce_scope_access(db, user, project_code=_upper(payload.project_code))
        row.project_code = _upper(payload.project_code)
    if "discipline_code" in fields:
        _check_optional_discipline(db, payload.discipline_code)
        row.discipline_code = _upper(payload.discipline_code) or None
    if "organization_id" in fields:
        _check_optional_org(db, payload.organization_id)
        if payload.organization_id:
            enforce_organization_access(db, user, organization_id=payload.organization_id)
        row.organization_id = payload.organization_id
    if "organization_contract_id" in fields:
        if payload.organization_contract_id:
            _check_optional_org_contract(db, payload.organization_contract_id, row.organization_id)
        row.organization_contract_id = payload.organization_contract_id
    if "log_type" in fields and payload.log_type is not None:
        row.log_type = _normalize_log_type(payload.log_type)
    if "log_date" in fields and payload.log_date is not None:
        ldate = _to_day_start(payload.log_date)
        if not ldate:
            raise HTTPException(status_code=400, detail="log_date is invalid")
        row.log_date = ldate
    if "work_status" in fields:
        row.work_status = _normalize_work_status(payload.work_status)
    if "shift" in fields:
        row.shift = _validate_active_choice_code(
            db,
            SiteLogShiftCatalog,
            payload.shift,
            "shift",
            previous_value=row.shift,
            allow_unchanged_legacy=True,
        )
    if "weather" in fields:
        row.weather = _validate_active_choice_code(
            db,
            SiteLogWeatherCatalog,
            payload.weather,
            "weather",
            previous_value=row.weather,
            allow_unchanged_legacy=True,
        )
    if "summary" in fields:
        row.summary = _norm(payload.summary) or None
    if "current_work_summary" in fields:
        row.current_work_summary = _norm(payload.current_work_summary) or None
    if "next_plan_summary" in fields:
        row.next_plan_summary = _norm(payload.next_plan_summary) or None
    if {"summary", "current_work_summary", "next_plan_summary"} & fields:
        legacy_summary = payload.summary if "summary" in fields else None
        row.summary = _compose_summary_text(row.current_work_summary, row.next_plan_summary, legacy_summary)
    manpower = _sanitize_manpower(payload.manpower_rows) if payload.manpower_rows is not None else None
    equipment = _sanitize_equipment(payload.equipment_rows) if payload.equipment_rows is not None else None
    activity = _sanitize_activity(payload.activity_rows) if payload.activity_rows is not None else None
    activity = _apply_activity_pms_snapshots(db, activity, project_code=row.project_code)
    activity = _validate_unique_activity_codes(activity)
    activity = _validate_activity_scope(db, row.project_code, activity)
    material = _sanitize_material(payload.material_rows) if payload.material_rows is not None else None
    issue = _sanitize_issue(payload.issue_rows) if payload.issue_rows is not None else None
    issue = _validate_issue_rows(db, issue, existing_rows=list(row.issue_rows or []))
    attachment_rows = _sanitize_attachment_rows(db, payload.attachment_rows) if payload.attachment_rows is not None else None
    if not _is_admin(user) and _has_forbidden_contractor_verified_payload(row, manpower or [], equipment or [], activity or [], issue or []):
        raise HTTPException(status_code=403, detail="Contractor users cannot write verified values.")
    organization_contract_id, contract_number, contract_subject, contract_block = _resolve_contract_snapshot(
        db,
        organization_id=row.organization_id,
        organization_contract_id=row.organization_contract_id,
        contract_number=payload.contract_number if "contract_number" in fields else row.contract_number,
        contract_subject=payload.contract_subject if "contract_subject" in fields else row.contract_subject,
        contract_block=payload.contract_block if "contract_block" in fields else row.contract_block,
    )
    row.organization_contract_id = organization_contract_id
    row.contract_number = contract_number
    row.contract_subject = contract_subject
    row.contract_block = contract_block
    if attachment_rows is not None:
        _ensure_attachment_links_for_log(db, log_id, attachment_rows)
    _replace_rows(row, manpower, equipment, activity, material, issue, attachment_rows)
    if {"project_code", "organization_id", "organization_contract_id", "log_date", "qc_open_punch_count", "qc_summary_note"} & fields:
        _apply_qc_snapshot_to_row(
            row,
            db=db,
            project_code=row.project_code,
            organization_id=row.organization_id,
            log_date=row.log_date,
            qc_open_punch_count=payload.qc_open_punch_count if "qc_open_punch_count" in fields else row.qc_open_punch_count,
            qc_summary_note=payload.qc_summary_note if "qc_summary_note" in fields else row.qc_summary_note,
        )
    elif "qc_summary_note" in fields:
        row.qc_summary_note = _norm(payload.qc_summary_note) or None
    elif "qc_open_punch_count" in fields:
        row.qc_open_punch_count = _to_int(payload.qc_open_punch_count)
    row.updated_at = datetime.utcnow()
    db.commit()
    return {"ok": True, "data": _serialize(_load_log_or_404(db, log_id), include_rows=True, catalog_labels=_site_log_choice_labels(db))}


@router.post("/{log_id}/submit")
def submit_log(log_id: int, payload: SubmitIn, db: Session = Depends(get_db), user: User = Depends(require_permission("site_logs:submit"))):
    _require_contractor_flow(user)
    row = _load_log_or_404(db, log_id)
    _enforce_log_scope(db, user, row)
    _enforce_editable_draft(row, user)
    if not row.project_code or not row.log_date:
        raise HTTPException(status_code=400, detail="project_code and log_date are required.")
    if _normalize_work_status(row.work_status) == "ACTIVE" and not _has_rows(row):
        raise HTTPException(status_code=400, detail="برای گزارش فعال، حداقل یک ردیف باید ثبت شود.")
    prev = row.status_code
    row.status_code = "SUBMITTED"
    row.submitted_by_id = getattr(user, "id", None)
    row.submitted_at = datetime.utcnow()
    row.updated_at = datetime.utcnow()
    _record_status(db, site_log_id=log_id, from_status=prev, to_status="SUBMITTED", user_id=getattr(user, "id", None), note=payload.note)
    db.commit()
    return {"ok": True, "data": _serialize(_load_log_or_404(db, log_id), include_rows=True, catalog_labels=_site_log_choice_labels(db))}


@router.post("/{log_id}/verify")
def verify_log(log_id: int, payload: VerifyIn, db: Session = Depends(get_db), user: User = Depends(require_permission("site_logs:verify"))):
    _require_consultant_flow(user)
    row = _load_log_or_404(db, log_id)
    _enforce_log_scope(db, user, row)
    if _upper(row.status_code) != "SUBMITTED":
        raise HTTPException(status_code=409, detail="Only SUBMITTED site logs can be verified.")
    _apply_consultant_review_payload(db, row, payload, user)
    if _normalize_work_status(row.work_status) == "ACTIVE" and not _has_verified_values(row):
        raise HTTPException(status_code=400, detail="At least one verified value is required.")
    prev = row.status_code
    row.status_code = "VERIFIED"
    row.verified_by_id = getattr(user, "id", None)
    row.verified_at = datetime.utcnow()
    row.updated_at = datetime.utcnow()
    user_id = getattr(user, "id", None)
    verify_note = _finalize_review_note_comment(db, row, payload.note, "verify", user_id)
    _record_status(db, site_log_id=log_id, from_status=prev, to_status="VERIFIED", user_id=user_id, note=verify_note)
    db.commit()
    return {"ok": True, "data": _serialize(_load_log_or_404(db, log_id), include_rows=True, catalog_labels=_site_log_choice_labels(db))}


@router.post("/{log_id}/review-draft")
def save_review_draft(log_id: int, payload: VerifyIn, db: Session = Depends(get_db), user: User = Depends(require_permission("site_logs:verify"))):
    _require_consultant_flow(user)
    row = _load_log_or_404(db, log_id)
    _enforce_log_scope(db, user, row)
    if _upper(row.status_code) != "SUBMITTED":
        raise HTTPException(status_code=409, detail="Only SUBMITTED site logs can have a review draft.")
    _apply_consultant_review_payload(db, row, payload, user)
    _save_review_draft_note(db, row, payload.note, getattr(user, "id", None))
    row.updated_at = datetime.utcnow()
    db.commit()
    return {"ok": True, "data": _serialize(_load_log_or_404(db, log_id), include_rows=True, catalog_labels=_site_log_choice_labels(db))}


@router.post("/{log_id}/return")
def return_log(log_id: int, payload: ReturnIn, db: Session = Depends(get_db), user: User = Depends(require_permission("site_logs:verify"))):
    _require_consultant_flow(user)
    row = _load_log_or_404(db, log_id)
    _enforce_log_scope(db, user, row)
    if _upper(row.status_code) != "SUBMITTED":
        raise HTTPException(status_code=409, detail="فقط گزارش ارسال‌شده قابل برگشت است.")
    note = _norm(payload.note) or _latest_review_draft_note(row)
    if not note:
        raise HTTPException(status_code=400, detail="یادداشت برگشت الزامی است.")
    prev = row.status_code
    row.status_code = "RETURNED"
    row.verified_by_id = None
    row.verified_at = None
    row.updated_at = datetime.utcnow()
    user_id = getattr(user, "id", None)
    note = _finalize_review_note_comment(db, row, note, "return", user_id) or note
    _record_status(db, site_log_id=log_id, from_status=prev, to_status="RETURNED", user_id=user_id, note=note)
    db.commit()
    return {"ok": True, "data": _serialize(_load_log_or_404(db, log_id), include_rows=True, catalog_labels=_site_log_choice_labels(db))}


@router.get("/{log_id}/timeline")
def timeline(log_id: int, db: Session = Depends(get_db), user: User = Depends(require_permission("site_logs:read"))):
    row = _load_log_or_404(db, log_id)
    _enforce_log_scope(db, user, row)
    logs = db.query(SiteLogStatusLog).options(joinedload(SiteLogStatusLog.changed_by)).filter(SiteLogStatusLog.site_log_id == log_id).order_by(SiteLogStatusLog.changed_at.desc(), SiteLogStatusLog.id.desc()).all()
    return {"ok": True, "data": [_serialize_status(x) for x in logs]}


@router.get("/{log_id}/comments")
def list_comments(log_id: int, db: Session = Depends(get_db), user: User = Depends(require_permission("site_logs:read"))):
    row = _load_log_or_404(db, log_id)
    _enforce_log_scope(db, user, row)
    rows = db.query(SiteLogComment).options(joinedload(SiteLogComment.created_by)).filter(SiteLogComment.site_log_id == log_id).order_by(SiteLogComment.created_at.desc(), SiteLogComment.id.desc()).all()
    return {"ok": True, "data": [_serialize_comment(x) for x in rows]}


@router.post("/{log_id}/comments")
def create_comment(log_id: int, payload: CommentIn, db: Session = Depends(get_db), user: User = Depends(require_permission("site_logs:comment_create"))):
    row = _load_log_or_404(db, log_id)
    _enforce_log_scope(db, user, row)
    _enforce_not_verified_for_write(row, user)
    x = SiteLogComment(site_log_id=log_id, comment_text=_norm(payload.comment_text), comment_type=_norm(payload.comment_type) or "comment", created_by_id=getattr(user, "id", None), created_at=datetime.utcnow())
    db.add(x)
    db.commit()
    x = db.query(SiteLogComment).options(joinedload(SiteLogComment.created_by)).filter(SiteLogComment.id == x.id).first()
    return {"ok": True, "data": _serialize_comment(x)}

@router.get("/{log_id}/attachments")
def list_attachments(
    log_id: int,
    section_code: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("site_logs:read")),
):
    row = _load_log_or_404(db, log_id)
    _enforce_log_scope(db, user, row)
    q = db.query(SiteLogAttachment).options(joinedload(SiteLogAttachment.uploaded_by)).filter(SiteLogAttachment.site_log_id == log_id)
    if section_code:
        q = q.filter(SiteLogAttachment.section_code == _normalize_section(section_code))
    rows = q.order_by(SiteLogAttachment.uploaded_at.desc(), SiteLogAttachment.id.desc()).all()
    data = [_serialize_attachment(x) for x in rows]
    grouped: dict[str, list[dict[str, Any]]] = {s: [] for s in sorted(list(SECTIONS))}
    for x in data:
        grouped.setdefault(_upper(x.get("section_code")), []).append(x)
    return {"ok": True, "data": data, "grouped": grouped}


@router.post("/{log_id}/attachments")
def upload_attachment(
    log_id: int,
    file: UploadFile = File(...),
    file_kind: str = Form("attachment"),
    section_code: str = Form("GENERAL"),
    row_id: Optional[int] = Form(None),
    note: Optional[str] = Form(None),
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("site_logs:attachment_upload")),
):
    row = _load_log_or_404(db, log_id)
    _enforce_log_scope(db, user, row)
    _enforce_not_verified_for_write(row, user)
    if not file or not file.filename:
        raise HTTPException(status_code=400, detail="file is required")
    fk = _normalize_file_kind(file_kind)
    sec = _normalize_section(section_code)
    now = datetime.utcnow()
    original = safe_name(file.filename)
    unique = safe_name(f"{now.strftime('%Y%m%d%H%M%S%f')}_{original}")
    storage_manager = StorageManager(db)

    if storage_manager._is_webdav_primary_mode():
        # WebDAV mode: use the explicit Site Log base path when configured,
        # otherwise keep the legacy correspondence-storage fallback.
        integrations = get_storage_integrations(db)
        runtime = resolve_nextcloud_runtime(integrations)
        root_path = str(runtime.get("root_path") or "")

        # Site logs can use an explicit storage root; otherwise they fall back to correspondence storage.
        site_log_base = storage_manager.get_site_log_webdav_base()

        # Build path structure (same as _storage_dir but for WebDAV)
        section = {
            "GENERAL": "General",
            "MANPOWER": "Manpower",
            "EQUIPMENT": "Equipment",
            "ACTIVITY": "Activity",
            "MATERIAL": "Materials",
            "ISSUE": "Issues",
            "REPORT_ATTACHMENT": "ReportAttachments",
        }.get(sec.upper(), "General")
        kind = {"pdf": "PDF", "native": "Native", "attachment": "Attachment"}.get(fk, "Attachment")
        slug = safe_name(row.log_no or f"SLOG-{row.id}")

        # Build complete absolute path
        absolute_path = f"{site_log_base}/site_logs/{slug}/{section}/{kind}/{unique}"

        # Relativize to root
        relative_path = StorageManager.relativize_webdav_path(absolute_path, root_path)

        saved = storage_manager.save_upload_to_webdav(
            file=file,
            remote_relative_path=relative_path,
            file_kind=fk,
        )
        stored_path = saved.stored_path
    else:
        # Mount/local mode: use existing logic
        folder = _storage_dir(db, row, sec, fk)
        saved = storage_manager.save_upload_secure(
            file=file,
            destination_folder=str(folder),
            new_name=unique,
            file_kind=fk,
        )
        stored_path = str(Path(saved.stored_path))
    x = SiteLogAttachment(
        site_log_id=log_id,
        section_code=sec,
        row_id=row_id if row_id and row_id > 0 else None,
        file_name=original,
        stored_path=stored_path,
        file_kind=fk,
        note=_norm(note) or None,
        mime_type=saved.declared_mime or _norm(file.content_type) or None,
        detected_mime=saved.detected_mime,
        validation_status=saved.validation_status,
        sha256=saved.sha256,
        size_bytes=saved.size_bytes,
        uploaded_by_id=getattr(user, "id", None),
        uploaded_at=datetime.utcnow(),
    )
    db.add(x)
    db.commit()
    x = db.query(SiteLogAttachment).options(joinedload(SiteLogAttachment.uploaded_by)).filter(SiteLogAttachment.id == x.id).first()
    return {"ok": True, "data": _serialize_attachment(x)}


@router.get("/attachments/{attachment_id}/download")
def download_attachment(attachment_id: int, db: Session = Depends(get_db), user: User = Depends(require_permission("site_logs:read"))):
    row = _load_attachment_or_404(db, attachment_id)
    log = _load_log_or_404(db, row.site_log_id)
    _enforce_log_scope(db, user, log)
    return _serve_attachment_file(db, row, "attachment")


@router.get("/attachments/{attachment_id}/preview")
def preview_attachment(attachment_id: int, db: Session = Depends(get_db), user: User = Depends(require_permission("site_logs:read"))):
    row = _load_attachment_or_404(db, attachment_id)
    log = _load_log_or_404(db, row.site_log_id)
    _enforce_log_scope(db, user, log)
    media_type = _attachment_preview_media_type(row)
    if not media_type:
        raise HTTPException(
            status_code=415,
            detail="پیش‌نمایش فقط برای فایل‌های PDF و تصویری پشتیبانی می‌شود. برای این فایل از دانلود استفاده کنید.",
        )
    return _serve_attachment_file(db, row, "inline", media_type)


@router.delete("/{log_id}/attachments")
def delete_attachment(
    log_id: int,
    attachment_id: int = Query(..., ge=1),
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("site_logs:attachment_delete")),
):
    log = _load_log_or_404(db, log_id)
    _enforce_log_scope(db, user, log)
    _enforce_not_verified_for_write(log, user)
    row = _load_attachment_or_404(db, attachment_id)
    if int(row.site_log_id or 0) != int(log_id):
        raise HTTPException(status_code=400, detail="Attachment does not belong to this site log.")
    db.delete(row)
    db.commit()
    _delete_stored_attachment_file(db, str(row.stored_path or ""))
    return {"ok": True}
