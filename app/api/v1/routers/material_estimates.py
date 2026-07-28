from __future__ import annotations

from datetime import datetime, time as dt_time
from html import escape as html_escape
from pathlib import Path
from typing import Any, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile, status as http_status
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials
from pydantic import BaseModel, Field
from sqlalchemy import func, inspect, or_
from sqlalchemy.orm import Session, joinedload

from app.api.dependencies import (
    User,
    apply_scope_query_filters,
    enforce_organization_access,
    enforce_scope_access,
    get_db,
    get_current_user,
    has_permission_for_user,
    require_permission,
)
from app.api.v1.routers import material_requests as mr
from app.core.organizations import OrganizationType
from app.db.models import (
    MaterialEstimate,
    MaterialEstimateAttachment,
    MaterialEstimateComment,
    MaterialEstimateItem,
    MaterialEstimateSequence,
    MaterialEstimateStatusLog,
    MaterialRequest,
    MaterialRequestItem,
    Organization,
    Project,
    SiteLogMaterialCatalog,
)
from app.services.access_control import resolve_effective_access
from app.services.folder_service import safe_name
from app.services.nextcloud_adapter import NextcloudAdapter
from app.services.power_bi_tokens import (
    POWER_BI_MATERIAL_REQUESTS_SCOPE,
    PowerBiReportAccess,
    is_power_bi_token_value,
    resolve_power_bi_report_access,
)
from app.services.report_csv import dict_rows_csv_response
from app.services.storage import StorageManager
from app.services.storage_policy import get_storage_integrations
from app.services.storage_sync import resolve_nextcloud_runtime


router = APIRouter(prefix="/material-estimates", tags=["Material Estimates"])
POWER_BI_MATERIAL_ESTIMATES_SUMMARY_TABLE_KEY = "material_estimates_summary"

STATUSES = {"DRAFT", "SUBMITTED", "RETURNED", "APPROVED"}
STATUS_LABELS = {
    "DRAFT": "پیش نویس",
    "SUBMITTED": "ارسال شده",
    "RETURNED": "برگشت شده",
    "APPROVED": "تایید شده",
}
FILE_KINDS = {"pdf", "native", "attachment"}


def _material_estimates_summary_csv_report_reader(
    request: Request,
    db: Session = Depends(get_db),
) -> User | PowerBiReportAccess:
    token = mr._extract_bearer_token(request)
    if not token:
        raise HTTPException(
            status_code=http_status.HTTP_401_UNAUTHORIZED,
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
        if not has_permission_for_user(db, user, POWER_BI_MATERIAL_REQUESTS_SCOPE):
            raise HTTPException(
                status_code=http_status.HTTP_403_FORBIDDEN,
                detail=f"Access denied. Missing permission: {POWER_BI_MATERIAL_REQUESTS_SCOPE}",
            )
        return user
    except HTTPException as exc:
        jwt_error = exc

    if is_power_bi_token_value(token):
        _, access = resolve_power_bi_report_access(
            db,
            token_value=token,
            client_ip=mr._request_client_ip(request),
            required_scope=POWER_BI_MATERIAL_REQUESTS_SCOPE,
        )
        allowed = {str(item or "").strip().lower() for item in access.allowed_report_sections or []}
        if allowed and not ({POWER_BI_MATERIAL_ESTIMATES_SUMMARY_TABLE_KEY, mr.POWER_BI_MATERIAL_REQUESTS_TABLE_KEY} & allowed):
            raise HTTPException(
                status_code=http_status.HTTP_403_FORBIDDEN,
                detail="Power BI token is not allowed for this report table.",
            )
        return access

    raise jwt_error or HTTPException(
        status_code=http_status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )


class MaterialEstimateItemIn(BaseModel):
    id: Optional[int] = Field(default=None, ge=1)
    material_code: Optional[str] = Field(default=None, max_length=64)
    category: Optional[str] = Field(default=None, max_length=128)
    main_group: Optional[str] = Field(default=None, max_length=255)
    technical_specs: Optional[str] = None
    unit: Optional[str] = Field(default=None, max_length=64)
    estimated_quantity: Optional[float] = Field(default=None, ge=0)
    approved_quantity: Optional[float] = Field(default=None, ge=0)
    need_by_date: Optional[datetime] = None
    usage_block: Optional[str] = Field(default=None, max_length=255)
    usage_location: Optional[str] = Field(default=None, max_length=255)
    work_package: Optional[str] = Field(default=None, max_length=128)
    review_note: Optional[str] = None
    sort_order: int = 0


class MaterialEstimateCreateIn(BaseModel):
    estimate_date: Optional[datetime] = None
    priority: str = Field(default="NORMAL", max_length=32)
    project_code: str = Field(..., min_length=1, max_length=50)
    organization_id: Optional[int] = Field(default=None, ge=1)
    organization_contract_id: Optional[int] = Field(default=None, ge=1)
    approver_org_id: Optional[int] = Field(default=None, ge=1)
    contractor_note: Optional[str] = None
    items: list[MaterialEstimateItemIn] = Field(default_factory=list)


class MaterialEstimateUpdateIn(BaseModel):
    estimate_date: Optional[datetime] = None
    priority: Optional[str] = Field(default=None, max_length=32)
    project_code: Optional[str] = Field(default=None, min_length=1, max_length=50)
    organization_id: Optional[int] = Field(default=None, ge=1)
    organization_contract_id: Optional[int] = Field(default=None, ge=1)
    approver_org_id: Optional[int] = Field(default=None, ge=1)
    contractor_note: Optional[str] = None
    items: Optional[list[MaterialEstimateItemIn]] = None


class MaterialEstimateApproveItemIn(BaseModel):
    id: Optional[int] = Field(default=None, ge=1)
    sort_order: Optional[int] = None
    approved_quantity: Optional[float] = Field(default=None, ge=0)
    review_note: Optional[str] = None


class MaterialEstimateApproveIn(BaseModel):
    reviewer_note: Optional[str] = None
    note: Optional[str] = None
    items: list[MaterialEstimateApproveItemIn] = Field(default_factory=list)


class TransitionNoteIn(BaseModel):
    note: Optional[str] = None


class MaterialEstimateCommentIn(BaseModel):
    comment_text: str = Field(..., min_length=1)
    comment_type: str = Field(default="comment", max_length=32)


def _norm(value: Any) -> str:
    return str(value or "").strip()


def _upper(value: Any) -> str:
    return _norm(value).upper()


def _to_iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _to_day_start(value: datetime | None) -> datetime:
    day = value or datetime.utcnow()
    return day.replace(hour=0, minute=0, second=0, microsecond=0, tzinfo=None)


def _is_admin(user: User) -> bool:
    return bool(resolve_effective_access(user).is_system_admin)


def _category(user: User) -> str:
    return str(resolve_effective_access(user).permission_category or "").strip().lower()


def _require_contractor_flow(user: User) -> None:
    if _is_admin(user):
        return
    if _category(user) != OrganizationType.CONTRACTOR.value:
        raise HTTPException(status_code=403, detail="Only contractor users can create or submit material estimates.")


def _require_consultant_flow(user: User) -> None:
    if _is_admin(user):
        return
    if _category(user) != OrganizationType.CONSULTANT.value:
        raise HTTPException(status_code=403, detail="Only consultant users can approve material estimates.")


def _table_exists(db: Session, table_name: str) -> bool:
    try:
        return bool(inspect(db.get_bind()).has_table(table_name))
    except Exception:
        return False


def _normalize_status(value: str | None) -> str:
    status = _upper(value)
    if status and status not in STATUSES:
        raise HTTPException(status_code=400, detail=f"Invalid status_code: {value}")
    return status


def _next_estimate_no(db: Session, *, project_code: str, estimate_date: datetime) -> str:
    pcode = _upper(project_code)
    day = _to_day_start(estimate_date)
    seq = (
        db.query(MaterialEstimateSequence)
        .filter(
            MaterialEstimateSequence.project_code == pcode,
            MaterialEstimateSequence.estimate_date == day,
        )
        .with_for_update()
        .first()
    )
    if seq:
        value = int(seq.next_value or 1)
        seq.next_value = value + 1
        seq.updated_at = datetime.utcnow()
    else:
        value = 1
        db.add(
            MaterialEstimateSequence(
                project_code=pcode,
                estimate_date=day,
                next_value=2,
                updated_at=datetime.utcnow(),
            )
        )
    return f"{pcode}-ME-{day.strftime('%Y%m%d')}-{value:04d}"


def _record_status(
    db: Session,
    *,
    estimate_id: int,
    from_status: str | None,
    to_status: str,
    user_id: int | None,
    note: str | None = None,
) -> None:
    db.add(
        MaterialEstimateStatusLog(
            estimate_id=int(estimate_id),
            from_status=_upper(from_status) or None,
            to_status=_upper(to_status),
            changed_by_id=user_id,
            changed_at=datetime.utcnow(),
            note=_norm(note) or None,
        )
    )


def _has_item_content(item: MaterialEstimateItemIn) -> bool:
    return any(
        _norm(value)
        for value in (
            item.material_code,
            item.category,
            item.main_group,
            item.technical_specs,
            item.unit,
            item.usage_block,
            item.usage_location,
            item.work_package,
            item.review_note,
        )
    ) or item.estimated_quantity is not None or item.approved_quantity is not None or item.need_by_date is not None


def _same_catalog_text(left: Any, right: Any) -> bool:
    return _norm(left).casefold() == _norm(right).casefold()


def _active_material_catalog_query(db: Session):
    return db.query(SiteLogMaterialCatalog).filter(SiteLogMaterialCatalog.is_active.is_(True))


def _catalog_material_for_item(db: Session, item: MaterialEstimateItemIn) -> SiteLogMaterialCatalog:
    raw_code = _norm(item.material_code)
    if not raw_code:
        raise HTTPException(status_code=400, detail="material_code must be selected from the material catalog.")
    code_key = raw_code.upper()
    material = (
        _active_material_catalog_query(db)
        .filter(func.upper(SiteLogMaterialCatalog.code) == code_key)
        .first()
    )
    if material is None:
        label_matches = (
            _active_material_catalog_query(db)
            .filter(func.upper(SiteLogMaterialCatalog.label) == code_key)
            .limit(2)
            .all()
        )
        if len(label_matches) == 1:
            material = label_matches[0]
    if material is None:
        raise HTTPException(status_code=400, detail=f"Material '{raw_code}' is not in the active material catalog.")
    if _norm(item.category) and not _same_catalog_text(material.category, item.category):
        raise HTTPException(status_code=400, detail=f"Material '{material.code}' does not match the selected category.")
    if _norm(item.main_group) and not _same_catalog_text(material.main_group, item.main_group):
        raise HTTPException(status_code=400, detail=f"Material '{material.code}' does not match the selected main group.")
    return material


def _replace_items(db: Session, row: MaterialEstimate, items: list[MaterialEstimateItemIn] | None) -> None:
    if items is None:
        return
    row.items[:] = []
    for index, item in enumerate(items):
        if not _has_item_content(item):
            continue
        material = _catalog_material_for_item(db, item)
        row.items.append(
            MaterialEstimateItem(
                material_code=_norm(material.code) or None,
                category=_norm(material.category) or _norm(item.category) or None,
                main_group=_norm(material.main_group) or _norm(item.main_group) or None,
                technical_specs=_norm(item.technical_specs) or _norm(material.label) or None,
                unit=_norm(item.unit) or _norm(material.unit) or None,
                estimated_quantity=item.estimated_quantity,
                approved_quantity=item.approved_quantity,
                need_by_date=item.need_by_date,
                usage_block=_norm(item.usage_block) or None,
                usage_location=_norm(item.usage_location) or None,
                work_package=_norm(item.work_package) or None,
                review_note=_norm(item.review_note) or None,
                sort_order=int(item.sort_order if item.sort_order is not None else index),
            )
        )


def _load_estimate_or_404(db: Session, estimate_id: int) -> MaterialEstimate:
    row = (
        db.query(MaterialEstimate)
        .options(
            joinedload(MaterialEstimate.project),
            joinedload(MaterialEstimate.organization),
            joinedload(MaterialEstimate.organization_contract),
            joinedload(MaterialEstimate.approver_org),
            joinedload(MaterialEstimate.created_by),
            joinedload(MaterialEstimate.submitted_by),
            joinedload(MaterialEstimate.approved_by),
            joinedload(MaterialEstimate.items),
            joinedload(MaterialEstimate.attachments).joinedload(MaterialEstimateAttachment.uploaded_by),
        )
        .filter(MaterialEstimate.id == int(estimate_id))
        .first()
    )
    if not row:
        raise HTTPException(status_code=404, detail="Material estimate not found")
    return row


def _load_attachment_or_404(db: Session, attachment_id: int) -> MaterialEstimateAttachment:
    row = (
        db.query(MaterialEstimateAttachment)
        .options(joinedload(MaterialEstimateAttachment.uploaded_by))
        .filter(MaterialEstimateAttachment.id == int(attachment_id))
        .first()
    )
    if not row:
        raise HTTPException(status_code=404, detail="Attachment not found")
    return row


def _enforce_estimate_scope(db: Session, user: User, row: MaterialEstimate) -> None:
    enforce_scope_access(db, user, project_code=row.project_code, discipline_code=None)
    if _is_admin(user):
        return
    category = _category(user)
    if category == OrganizationType.CONTRACTOR.value:
        enforce_organization_access(db, user, organization_id=row.organization_id)
        return
    if category == OrganizationType.CONSULTANT.value:
        user_org_id = int(getattr(user, "organization_id", 0) or 0)
        if row.approver_org_id and user_org_id and int(row.approver_org_id or 0) != user_org_id:
            raise HTTPException(status_code=403, detail="Consultant organization access denied.")
        return
    raise HTTPException(status_code=403, detail="Material estimate access denied.")


def _enforce_editable(row: MaterialEstimate) -> None:
    if _upper(row.status_code) not in {"DRAFT", "RETURNED"}:
        raise HTTPException(status_code=409, detail="Only DRAFT or RETURNED material estimates can be edited.")


def _check_submit_ready(db: Session, row: MaterialEstimate) -> None:
    if not row.items:
        raise HTTPException(status_code=400, detail="At least one material estimate item is required before submit.")
    mr._resolve_approver_org_id(
        db,
        contractor_org_id=row.organization_id,
        project_code=row.project_code,
        organization_contract_id=row.organization_contract_id,
        requested_approver_org_id=row.approver_org_id,
        required=True,
    )
    for item in row.items:
        if item.estimated_quantity is None:
            raise HTTPException(status_code=400, detail="estimated_quantity is required for all material estimate items.")


def _apply_common_fields(
    db: Session,
    row: MaterialEstimate,
    payload: MaterialEstimateCreateIn | MaterialEstimateUpdateIn,
    user: User,
) -> None:
    fields = set(getattr(payload, "model_fields_set", set()) or [])
    is_create = isinstance(payload, MaterialEstimateCreateIn)
    if is_create or "priority" in fields:
        row.priority = mr._normalize_priority(payload.priority)
    if is_create or "estimate_date" in fields:
        row.estimate_date = payload.estimate_date or row.estimate_date or datetime.utcnow()
    if is_create or "project_code" in fields:
        row.project_code = mr._check_project_exists(db, payload.project_code or row.project_code)

    if is_create:
        organization_id = int(payload.organization_id or getattr(user, "organization_id", 0) or 0)
    elif "organization_id" in fields:
        organization_id = int(payload.organization_id or 0)
    else:
        organization_id = int(row.organization_id or 0)
    if organization_id <= 0:
        raise HTTPException(status_code=400, detail="organization_id is required.")
    mr._check_optional_org(db, organization_id, field_name="organization_id")
    if not _is_admin(user) and _category(user) == OrganizationType.CONTRACTOR.value:
        enforce_organization_access(db, user, organization_id=organization_id)
    row.organization_id = organization_id

    if is_create or "organization_contract_id" in fields:
        row.organization_contract_id = payload.organization_contract_id
    row.organization_contract_id, row.contract_number, row.contract_subject, row.contract_block = mr._resolve_contract_snapshot(
        db,
        organization_id=row.organization_id,
        organization_contract_id=row.organization_contract_id,
        current_number=row.contract_number,
        current_subject=row.contract_subject,
        current_block=row.contract_block,
    )

    if is_create or "approver_org_id" in fields or {"project_code", "organization_id", "organization_contract_id"} & fields:
        row.approver_org_id = mr._resolve_approver_org_id(
            db,
            contractor_org_id=row.organization_id,
            project_code=row.project_code,
            organization_contract_id=row.organization_contract_id,
            requested_approver_org_id=payload.approver_org_id if (is_create or "approver_org_id" in fields) else row.approver_org_id,
            required=False,
        )
    if is_create or "contractor_note" in fields:
        row.contractor_note = _norm(payload.contractor_note) or None
    if is_create or "items" in fields:
        _replace_items(db, row, getattr(payload, "items", None))
    row.updated_at = datetime.utcnow()


def _serialize_item(row: MaterialEstimateItem) -> dict[str, Any]:
    return {
        "id": row.id,
        "material_code": row.material_code,
        "category": row.category,
        "main_group": row.main_group,
        "technical_specs": row.technical_specs,
        "unit": row.unit,
        "estimated_quantity": row.estimated_quantity,
        "approved_quantity": row.approved_quantity,
        "need_by_date": _to_iso(row.need_by_date),
        "usage_block": row.usage_block,
        "usage_location": row.usage_location,
        "work_package": row.work_package,
        "review_note": row.review_note,
        "sort_order": row.sort_order,
    }


def _serialize_item_summary(row: MaterialEstimateItem) -> dict[str, Any]:
    return {
        "id": row.id,
        "material_code": row.material_code,
        "title": row.technical_specs or row.material_code,
        "unit": row.unit,
        "estimated_quantity": row.estimated_quantity,
        "approved_quantity": row.approved_quantity,
        "location": " / ".join(part for part in [row.usage_block, row.usage_location, row.work_package] if _norm(part)),
    }


def _serialize(row: MaterialEstimate, include_rows: bool = False) -> dict[str, Any]:
    status = _upper(row.status_code)
    sorted_items = sorted(row.items or [], key=lambda x: (x.sort_order or 0, x.id or 0))
    payload = {
        "id": row.id,
        "estimate_no": row.estimate_no,
        "status_code": status,
        "status_label": STATUS_LABELS.get(status, status),
        "priority": row.priority,
        "estimate_date": _to_iso(row.estimate_date),
        "project_code": row.project_code,
        "organization_id": row.organization_id,
        "organization_name": row.organization.name if row.organization else None,
        "organization_contract_id": row.organization_contract_id,
        "contract_number": row.contract_number,
        "contract_subject": row.contract_subject,
        "contract_block": row.contract_block,
        "approver_org_id": row.approver_org_id,
        "approver_org_name": row.approver_org.name if row.approver_org else None,
        "contractor_note": row.contractor_note,
        "reviewer_note": row.reviewer_note,
        "created_by_id": row.created_by_id,
        "created_by_name": row.created_by.full_name if row.created_by else None,
        "created_at": _to_iso(row.created_at),
        "updated_at": _to_iso(row.updated_at),
        "submitted_by_id": row.submitted_by_id,
        "submitted_by_name": row.submitted_by.full_name if row.submitted_by else None,
        "submitted_at": _to_iso(row.submitted_at),
        "approved_by_id": row.approved_by_id,
        "approved_by_name": row.approved_by.full_name if row.approved_by else None,
        "approved_at": _to_iso(row.approved_at),
        "item_count": len(sorted_items),
        "item_summary_rows": [_serialize_item_summary(item) for item in sorted_items[:4]],
        "attachment_count": len(row.attachments or []),
    }
    if include_rows:
        payload["items"] = [_serialize_item(item) for item in sorted_items]
    return payload


def _estimate_material_titles(db: Session, items: list[MaterialEstimateItem]) -> dict[str, str]:
    codes = sorted({_upper(item.material_code) for item in items if _upper(item.material_code)})
    if not codes:
        return {}
    rows = (
        db.query(SiteLogMaterialCatalog)
        .filter(func.upper(SiteLogMaterialCatalog.code).in_(codes))
        .all()
    )
    return {
        _upper(row.code): _norm(row.label) or _norm(row.code)
        for row in rows
        if _upper(row.code)
    }


def _print_quantity(value: Any) -> str:
    if value is None:
        return ""
    try:
        number = float(value)
    except Exception:
        return str(value)
    if number.is_integer():
        return str(int(number))
    return f"{number:.6f}".rstrip("0").rstrip(".")


def _render_estimate_print_html(db: Session, row: MaterialEstimate) -> str:
    payload = _serialize(row, include_rows=True)
    items = sorted(row.items or [], key=lambda item: (item.sort_order or 0, item.id or 0))
    material_titles = _estimate_material_titles(db, items)
    item_rows = "\n".join(
        f"""
        <tr>
          <td class="num">{index + 1}</td>
          <td class="code">{html_escape(str(item.material_code or ""))}</td>
          <td class="desc">{html_escape(material_titles.get(_upper(item.material_code), item.technical_specs or item.material_code or ""))}</td>
          <td class="desc">{html_escape(str(item.technical_specs or ""))}</td>
          <td class="unit">{html_escape(str(item.unit or ""))}</td>
          <td class="num">{html_escape(_print_quantity(item.estimated_quantity))}</td>
          <td class="num">{html_escape(_print_quantity(item.approved_quantity))}</td>
          <td class="date">{html_escape(mr._format_jalali_date(item.need_by_date))}</td>
          <td class="loc">{html_escape(" / ".join(part for part in [str(item.usage_block or "").strip(), str(item.usage_location or "").strip(), str(item.work_package or "").strip()] if part))}</td>
          <td>{html_escape(str(item.review_note or ""))}</td>
        </tr>
        """
        for index, item in enumerate(items)
    ) or '<tr><td colspan="10">ردیفی ثبت نشده است.</td></tr>'
    title = "فرم برآورد کلی مصالح پیمانکار"
    estimate_no = str(payload.get("estimate_no") or "")
    estimate_date_text = mr._format_jalali_date(payload.get("estimate_date"))
    status_text = str(payload.get("status_label") or "")
    project_code = str(payload.get("project_code") or "")
    return f"""<!doctype html>
<html lang="fa" dir="rtl">
<head>
  <meta charset="utf-8">
  <title>{html_escape(title)}</title>
  <style>
    body {{ margin:0; background:#e9eef5; color:#172033; font-family:Tahoma,Vazirmatn,Arial,sans-serif; font-size:11px; line-height:1.65; }}
    .screen-toolbar {{ position:sticky; top:0; z-index:20; display:flex; gap:8px; justify-content:flex-start; align-items:center; width:210mm; max-width:calc(100% - 28px); margin:0 auto; padding:10px 0 0; direction:rtl; }}
    .screen-toolbar button {{ border:1px solid #BFD7FF; border-radius:8px; background:#fff; color:#123B7A; padding:8px 12px; font:700 12px Tahoma,Arial,sans-serif; cursor:pointer; box-shadow:0 4px 12px rgba(16,24,40,.08); }}
    .screen-toolbar button.primary {{ background:#1D66F2; border-color:#1D66F2; color:white; }}
    .print-running-header,.print-running-footer {{ display:none; }}
    .page {{ width:210mm; min-height:297mm; margin:14px auto; background:white; padding:10mm; box-shadow:0 12px 30px rgba(16,24,40,.15); }}
    .frame {{ border:1.5px solid #163B6D; min-height:276mm; padding:6mm; display:flex; flex-direction:column; }}
    .header {{ display:grid; grid-template-columns:34mm 1fr 45mm; border:1px solid #D0D5DD; min-height:24mm; }}
    .logo,.meta {{ padding:6px; border-left:1px solid #D0D5DD; }}
    .logo {{ display:flex; align-items:center; justify-content:center; color:#667085; }}
    .title {{ text-align:center; padding:6px 8px; }}
    h1 {{ margin:0; font-size:17px; color:#163B6D; }}
    .sub {{ direction:ltr; color:#667085; margin-top:3px; }}
    .meta {{ border-left:none; }}
    .meta-row {{ display:grid; grid-template-columns:20mm 1fr; gap:4px; margin:2px 0; }}
    .label {{ color:#344054; font-weight:700; white-space:nowrap; }}
    .value {{ border-bottom:1px dotted #98A2B3; min-height:18px; padding:0 3px; }}
    .section {{ margin-top:7px; border:1px solid #D0D5DD; border-radius:8px; overflow:hidden; break-inside:avoid; page-break-inside:avoid; }}
    .items-section {{ break-inside:auto; page-break-inside:auto; }}
    .section-title {{ background:#163B6D; color:white; padding:4px 8px; font-weight:800; }}
    .grid {{ display:grid; grid-template-columns:repeat(4,1fr); }}
    .field {{ padding:5px 7px; min-height:28px; border-left:1px solid #D0D5DD; border-bottom:1px solid #D0D5DD; }}
    table {{ width:100%; border-collapse:collapse; table-layout:fixed; }}
    th,td {{ border:1px solid #D0D5DD; padding:4px 5px; text-align:center; vertical-align:middle; overflow-wrap:anywhere; }}
    th {{ background:#F2F4F7; font-weight:800; font-size:9.5px; }}
    td.desc {{ text-align:right; }}
    .items-table th,.items-table td {{ padding:3px 4px; font-size:9.2px; line-height:1.45; vertical-align:top; }}
    .items-table td.desc {{ text-align:right; word-break:normal; overflow-wrap:anywhere; }}
    .items-table .code,.items-table .num,.items-table .unit,.items-table .date {{ white-space:nowrap; }}
    .items-table .loc {{ word-break:normal; overflow-wrap:anywhere; }}
    .items-table .print-table-context th {{ background:#EAF2FF; color:#163B6D; font-size:8.8px; text-align:right; padding:3px 6px; }}
    .items-table .col-row {{ width:4%; }}
    .items-table .col-code {{ width:9%; }}
    .items-table .col-name {{ width:19%; }}
    .items-table .col-spec {{ width:24%; }}
    .items-table .col-unit {{ width:6%; }}
    .items-table .col-estimated {{ width:9%; }}
    .items-table .col-approved {{ width:9%; }}
    .items-table .col-date {{ width:8%; }}
    .items-table .col-location {{ width:8%; }}
    .items-table .col-review {{ width:14%; }}
    .decision {{ display:grid; grid-template-columns:1fr 1fr; gap:6px; padding:7px; background:#F8FAFC; }}
    .card {{ border:1px solid #D0D5DD; border-radius:8px; background:white; padding:6px; min-height:22mm; }}
    .signatures {{ display:grid; grid-template-columns:repeat(3,1fr); gap:6px; padding:5px 7px; }}
    .sig {{ border:1px solid #D0D5DD; border-radius:8px; min-height:16mm; padding:4px 6px; }}
    .sig-title {{ font-weight:800; color:#163B6D; margin-bottom:2px; }}
    .sig-date {{ color:#475467; font-size:9.2px; min-height:12px; }}
    .sig-line {{ border-top:1px dotted #98A2B3; margin-top:4px; padding-top:2px; font-size:9px; color:#667085; }}
    .inventory-note {{ margin-top:7px; border:1px solid #D0D5DD; border-right:3px solid #163B6D; border-radius:7px; padding:5px 8px; color:#344054; background:#F8FAFC; font-size:9.2px; line-height:1.55; break-inside:avoid; page-break-inside:avoid; }}
    .inventory-note b {{ color:#163B6D; }}
    .signature-section {{ margin-top:auto; }}
    @page {{ size:A4; margin:10mm 8mm 13mm; }}
    @media print {{
      body {{ background:white; print-color-adjust:exact; -webkit-print-color-adjust:exact; }}
      .screen-toolbar {{ display:none; }}
      .print-running-header,.print-running-footer {{ position:fixed; left:8mm; right:8mm; z-index:50; display:flex; align-items:center; justify-content:space-between; gap:6mm; background:white; color:#344054; font-size:8px; line-height:1.25; }}
      .print-running-header {{ top:3mm; border-bottom:1px solid #D0D5DD; padding-bottom:1.5mm; }}
      .print-running-footer {{ bottom:3mm; border-top:1px solid #D0D5DD; padding-top:1.5mm; }}
      .print-page-number::after {{ content:counter(page); }}
      .page {{ margin:0; padding:8mm 0 8mm; box-shadow:none; width:auto; min-height:auto; }}
      .frame {{ min-height:calc(297mm - 41mm); padding:5mm; }}
      .section {{ break-inside:avoid; page-break-inside:avoid; }}
      .items-section {{ overflow:visible; break-inside:auto; page-break-inside:auto; border-radius:0; }}
      .items-section table {{ break-inside:auto; page-break-inside:auto; }}
      thead {{ display:table-header-group; }}
      tfoot {{ display:table-footer-group; }}
      tr {{ break-inside:avoid; page-break-inside:avoid; }}
      .signature-section {{ break-inside:avoid; page-break-inside:avoid; }}
    }}
  </style>
</head>
<body>
<div class="screen-toolbar">
  <button type="button" class="primary" onclick="window.print()">چاپ</button>
  <button type="button" onclick="window.print()" title="برای ذخیره PDF، در پنجره چاپ گزینه Save as PDF را انتخاب کنید.">دانلود PDF</button>
</div>
<div class="print-running-header">
  <span>{html_escape(title)}</span>
  <strong>{html_escape(estimate_no)}</strong>
  <span>پروژه: {html_escape(project_code)} | تاریخ: {html_escape(estimate_date_text)} | وضعیت: {html_escape(status_text)}</span>
</div>
<div class="print-running-footer">
  <span>برآورد کلی مصالح - {html_escape(estimate_no)}</span>
  <span>صفحه <span class="print-page-number"></span></span>
</div>
<main class="page"><div class="frame">
  <header class="header">
    <div class="logo">لوگوی پروژه</div>
    <div class="title"><h1>{html_escape(title)}</h1><div class="sub">Contractor Material Estimate</div></div>
    <div class="meta">
      <div class="meta-row"><span class="label">شماره فرم</span><span class="value">{html_escape(estimate_no)}</span></div>
      <div class="meta-row"><span class="label">تاریخ</span><span class="value">{html_escape(estimate_date_text)}</span></div>
      <div class="meta-row"><span class="label">وضعیت</span><span class="value">{html_escape(status_text)}</span></div>
    </div>
  </header>
  <section class="section"><div class="section-title">اطلاعات اصلی برآورد</div><div class="grid">
    <div class="field"><span class="label">نوع فرم</span><div>برآورد کلی مصالح</div></div>
    <div class="field"><span class="label">پروژه</span><div>{html_escape(str(payload.get("project_code") or ""))}</div></div>
    <div class="field"><span class="label">پیمانکار</span><div>{html_escape(str(payload.get("organization_name") or ""))}</div></div>
    <div class="field"><span class="label">شماره قرارداد</span><div>{html_escape(str(payload.get("contract_number") or ""))}</div></div>
    <div class="field"><span class="label">مشاور تاییدکننده</span><div>{html_escape(str(payload.get("approver_org_name") or ""))}</div></div>
    <div class="field"><span class="label">اولویت</span><div>{html_escape(mr.PRIORITY_LABELS.get(_upper(payload.get("priority")), str(payload.get("priority") or "")))}</div></div>
    <div class="field"><span class="label">تاریخ ارسال</span><div>{html_escape(mr._format_jalali_date(payload.get("submitted_at")))}</div></div>
    <div class="field"><span class="label">تاریخ تایید</span><div>{html_escape(mr._format_jalali_date(payload.get("approved_at")))}</div></div>
  </div></section>
  <section class="section items-section"><div class="section-title">فهرست مصالح برآوردی</div>
    <table class="items-table">
      <colgroup>
        <col class="col-row"><col class="col-code"><col class="col-name"><col class="col-spec"><col class="col-unit">
        <col class="col-estimated"><col class="col-approved"><col class="col-date"><col class="col-location"><col class="col-review">
      </colgroup>
      <thead><tr class="print-table-context"><th colspan="10">برآورد: {html_escape(estimate_no)} | پروژه: {html_escape(project_code)} | پیمانکار: {html_escape(str(payload.get("organization_name") or ""))}</th></tr><tr><th>ردیف</th><th>کد مصالح</th><th>نام مصالح</th><th>مشخصات</th><th>واحد</th><th>مقدار برآوردی</th><th>مقدار تاییدی</th><th>تاریخ نیاز</th><th>بلوک / محل / طبقه</th><th>نظر مشاور</th></tr></thead><tbody>{item_rows}</tbody></table>
  </section>
  <section class="section"><div class="section-title">نتیجه بررسی و توضیحات</div><div class="decision">
    <div class="card"><b>توضیحات پیمانکار</b><br>{html_escape(str(payload.get("contractor_note") or ""))}</div>
    <div class="card"><b>توضیحات مشاور</b><br>{html_escape(str(payload.get("reviewer_note") or ""))}</div>
  </div></section>
  <div class="inventory-note"><b>یادآوری کنترل موجودی:</b> قبل از تبدیل برآورد فوق به فرآیند تامین یا خرید، موجودی انبار و اقلام قابل تخصیص پروژه باید بررسی شود و فقط در صورت نبود موجودی قابل تخصیص، اقدام تامین/خرید انجام شود.</div>
  <section class="section signature-section"><div class="section-title">گردش امضا و تایید</div><div class="signatures">
    <div class="sig"><div class="sig-title">پیمانکار</div><div class="sig-date">تاریخ:</div><div class="sig-line">مهر / امضا</div></div>
    <div class="sig"><div class="sig-title">مشاور</div><div class="sig-date">تاریخ:</div><div class="sig-line">مهر / امضا</div></div>
    <div class="sig"><div class="sig-title">کارفرما</div><div class="sig-date">تاریخ:</div><div class="sig-line">مهر / امضا</div></div>
  </div></section>
</div></main>
</body></html>"""


def _extract_html_part(source: str, start_marker: str, end_marker: str, *, include_markers: bool = False) -> str:
    start = source.find(start_marker)
    if start < 0:
        return ""
    end = source.find(end_marker, start + len(start_marker))
    if end < 0:
        return ""
    if include_markers:
        return source[start : end + len(end_marker)]
    return source[start + len(start_marker) : end]


def _render_estimate_batch_print_html(db: Session, rows: list[MaterialEstimate]) -> str:
    if not rows:
        raise HTTPException(status_code=400, detail="At least one material estimate id is required.")
    if len(rows) == 1:
        return _render_estimate_print_html(db, rows[0])
    rendered = [_render_estimate_print_html(db, row) for row in rows]
    base_style = _extract_html_part(rendered[0], "<style>", "</style>")
    pages = []
    for html in rendered:
        page = _extract_html_part(html, '<main class="page">', "</main>", include_markers=True)
        if page:
            pages.append(page.replace('<main class="page">', '<main class="page batch-page">', 1))
    if not pages:
        raise HTTPException(status_code=500, detail="Could not build material estimate print preview.")
    title = "چاپ گروهی برآورد کلی مصالح"
    estimate_numbers = [str(row.estimate_no or "") for row in rows if str(row.estimate_no or "").strip()]
    number_text = "، ".join(estimate_numbers[:8])
    if len(estimate_numbers) > 8:
        number_text = f"{number_text} و {len(estimate_numbers) - 8} مورد دیگر"
    return f"""<!doctype html>
<html lang="fa" dir="rtl">
<head>
  <meta charset="utf-8">
  <title>{html_escape(title)}</title>
  <style>
{base_style}
    .batch-page {{ break-after:page; page-break-after:always; }}
    .batch-page:last-child {{ break-after:auto; page-break-after:auto; }}
  </style>
</head>
<body>
<div class="screen-toolbar">
  <button type="button" class="primary" onclick="window.print()">چاپ</button>
  <button type="button" onclick="window.print()" title="برای ذخیره PDF، در پنجره چاپ گزینه Save as PDF را انتخاب کنید.">دانلود PDF</button>
</div>
<div class="print-running-header">
  <span>{html_escape(title)}</span>
  <strong>{len(rows)} برآورد</strong>
  <span>{html_escape(number_text)}</span>
</div>
<div class="print-running-footer">
  <span>{html_escape(title)}</span>
  <span>صفحه <span class="print-page-number"></span></span>
</div>
{''.join(pages)}
</body></html>"""


def _quantity(value: Any) -> float:
    try:
        return float(value or 0)
    except Exception:
        return 0.0


def _round_quantity(value: Any) -> float:
    return round(_quantity(value), 6)


def _estimate_item_location(row: MaterialEstimateItem) -> str:
    return " / ".join(part for part in [row.usage_block, row.usage_location, row.work_package] if _norm(part))


def _apply_report_scope(
    query,
    db: Session,
    principal: User | PowerBiReportAccess,
    *,
    module_key: str,
    project_code: str | None,
):
    if isinstance(principal, PowerBiReportAccess):
        requested_project = _upper(project_code)
        allowed_projects = [str(item or "").strip().upper() for item in principal.allowed_project_codes or []]
        if allowed_projects:
            if requested_project and requested_project not in allowed_projects:
                return query.filter(MaterialEstimate.project_code == "__POWERBI_DENIED_PROJECT__")
            return query.filter(MaterialEstimate.project_code.in_(allowed_projects))
        if requested_project:
            return query.filter(MaterialEstimate.project_code == requested_project)
        return query

    user = principal
    module = _norm(module_key).lower() or "contractor"
    query = apply_scope_query_filters(query, db, user, project_column=MaterialEstimate.project_code)
    if not _is_admin(user):
        category = _category(user)
        user_org_id = int(getattr(user, "organization_id", 0) or 0)
        if module == "contractor":
            if category != OrganizationType.CONTRACTOR.value:
                raise HTTPException(status_code=403, detail="Contractor module access denied.")
            query = query.filter(MaterialEstimate.organization_id == user_org_id)
        elif module == "consultant":
            if category != OrganizationType.CONSULTANT.value:
                raise HTTPException(status_code=403, detail="Consultant module access denied.")
            query = query.filter(MaterialEstimate.approver_org_id == user_org_id)
        else:
            raise HTTPException(status_code=400, detail="Invalid module_key.")
    return query


def _apply_estimate_report_filters(
    query,
    *,
    status_code: str | None,
    project_code: str | None,
    organization_contract_id: int | None,
    q: str | None,
    date_from: datetime | None,
    date_to: datetime | None,
):
    status = _normalize_status(status_code) if status_code is not None else "APPROVED"
    if status:
        query = query.filter(MaterialEstimate.status_code == status)
    if project_code:
        query = query.filter(MaterialEstimate.project_code == _upper(project_code))
    if organization_contract_id:
        query = query.filter(MaterialEstimate.organization_contract_id == int(organization_contract_id))
    if date_from:
        query = query.filter(MaterialEstimate.estimate_date >= date_from)
    if date_to:
        query = query.filter(MaterialEstimate.estimate_date <= date_to)
    search = _norm(q)
    if search:
        pattern = f"%{search}%"
        query = query.filter(
            or_(
                MaterialEstimate.estimate_no.ilike(pattern),
                MaterialEstimate.contractor_note.ilike(pattern),
                MaterialEstimate.reviewer_note.ilike(pattern),
                MaterialEstimateItem.material_code.ilike(pattern),
                MaterialEstimateItem.category.ilike(pattern),
                MaterialEstimateItem.main_group.ilike(pattern),
                MaterialEstimateItem.technical_specs.ilike(pattern),
                MaterialEstimateItem.unit.ilike(pattern),
                MaterialEstimateItem.usage_block.ilike(pattern),
                MaterialEstimateItem.usage_location.ilike(pattern),
                MaterialEstimateItem.work_package.ilike(pattern),
            )
        )
    return query


def _request_totals_for_estimate_groups(db: Session, group_keys: set[tuple[str, str, int, int]]) -> dict[tuple[str, str, int, int], dict[str, float]]:
    if not group_keys:
        return {}
    codes = sorted({key[0] for key in group_keys if key[0]})
    projects = sorted({key[1] for key in group_keys if key[1]})
    org_ids = sorted({key[2] for key in group_keys if key[2] > 0})
    if not codes or not projects or not org_ids:
        return {}
    request_rows = (
        db.query(MaterialRequestItem, MaterialRequest)
        .join(MaterialRequest, MaterialRequest.id == MaterialRequestItem.request_id)
        .filter(
            MaterialRequest.status_code.in_(["SUBMITTED", "RESPONDED"]),
            func.upper(MaterialRequestItem.material_code).in_(codes),
            MaterialRequest.project_code.in_(projects),
            MaterialRequest.organization_id.in_(org_ids),
        )
        .all()
    )
    totals: dict[tuple[str, str, int, int], dict[str, float]] = {}
    for item, request in request_rows:
        key = (
            _upper(item.material_code),
            _upper(request.project_code),
            int(request.organization_id or 0),
            int(request.organization_contract_id or 0),
        )
        if key not in group_keys:
            continue
        bucket = totals.setdefault(key, {"requested": 0.0, "approved": 0.0})
        bucket["requested"] += _quantity(item.requested_quantity)
        bucket["approved"] += _quantity(item.approved_quantity)
    return totals


def _material_estimate_summary_rows(
    db: Session,
    principal: User | PowerBiReportAccess,
    *,
    module_key: str = "contractor",
    status_code: str | None = "APPROVED",
    project_code: str | None = None,
    organization_id: int | None = None,
    organization_contract_id: int | None = None,
    q: str | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    skip: int = 0,
    limit: int = 100,
) -> tuple[list[dict[str, Any]], int]:
    if not _table_exists(db, "material_estimates") or not _table_exists(db, "material_estimate_items"):
        return [], 0
    query = db.query(MaterialEstimateItem).join(MaterialEstimate, MaterialEstimate.id == MaterialEstimateItem.estimate_id)
    query = _apply_report_scope(query, db, principal, module_key=module_key, project_code=project_code)
    query = _apply_estimate_report_filters(
        query,
        status_code=status_code,
        project_code=project_code,
        organization_contract_id=organization_contract_id,
        q=q,
        date_from=date_from,
        date_to=date_to,
    )
    if organization_id:
        query = query.filter(MaterialEstimate.organization_id == int(organization_id))
    items = (
        query.options(
            joinedload(MaterialEstimateItem.estimate).joinedload(MaterialEstimate.organization),
            joinedload(MaterialEstimateItem.estimate).joinedload(MaterialEstimate.approver_org),
        )
        .order_by(
            func.upper(func.coalesce(MaterialEstimateItem.material_code, "")).asc(),
            MaterialEstimate.project_code.asc(),
            MaterialEstimate.organization_id.asc(),
            MaterialEstimate.organization_contract_id.asc(),
            MaterialEstimate.estimate_date.desc(),
            MaterialEstimate.estimate_no.desc(),
            MaterialEstimateItem.sort_order.asc(),
            MaterialEstimateItem.id.asc(),
        )
        .all()
    )

    material_codes = sorted({_upper(item.material_code) for item in items if _upper(item.material_code)})
    material_catalog_by_code: dict[str, SiteLogMaterialCatalog] = {}
    if material_codes:
        material_catalog_by_code = {
            _upper(row.code): row
            for row in db.query(SiteLogMaterialCatalog)
            .filter(func.upper(SiteLogMaterialCatalog.code).in_(material_codes))
            .all()
        }

    groups: dict[tuple[str, str, int, int, str], dict[str, Any]] = {}
    for item in items:
        estimate = item.estimate
        if not estimate:
            continue
        code = _upper(item.material_code)
        material_catalog = material_catalog_by_code.get(code)
        unit = _norm(item.unit)
        contract_id = int(estimate.organization_contract_id or 0)
        key = (code, _upper(estimate.project_code), int(estimate.organization_id or 0), contract_id, unit)
        estimated_value = _quantity(item.estimated_quantity)
        approved_value = item.approved_quantity
        if approved_value is None and _upper(estimate.status_code) == "APPROVED":
            approved_value = item.estimated_quantity
        approved_number = _quantity(approved_value)
        group = groups.setdefault(
            key,
            {
                "material_code": item.material_code,
                "material_title": (material_catalog.label if material_catalog and _norm(material_catalog.label) else None)
                or item.technical_specs
                or item.material_code,
                "category": item.category,
                "main_group": item.main_group,
                "technical_specs": item.technical_specs,
                "unit": item.unit,
                "project_code": estimate.project_code,
                "organization_id": estimate.organization_id,
                "organization_name": estimate.organization.name if estimate.organization else None,
                "organization_contract_id": estimate.organization_contract_id,
                "contract_number": estimate.contract_number,
                "contract_subject": estimate.contract_subject,
                "approver_org_id": estimate.approver_org_id,
                "approver_org_name": estimate.approver_org.name if estimate.approver_org else None,
                "estimated_quantity_total": 0.0,
                "approved_quantity_total": 0.0,
                "item_count": 0,
                "_technical_specs_values": [],
                "_source_map": {},
            },
        )
        specs = _norm(item.technical_specs)
        if specs and specs not in group["_technical_specs_values"]:
            group["_technical_specs_values"].append(specs)
        group["estimated_quantity_total"] += estimated_value
        group["approved_quantity_total"] += approved_number
        group["item_count"] += 1
        source_map = group["_source_map"]
        source = source_map.setdefault(
            int(estimate.id or 0),
            {
                "estimate_id": estimate.id,
                "estimate_no": estimate.estimate_no,
                "estimate_date": _to_iso(estimate.estimate_date),
                "status_code": _upper(estimate.status_code),
                "status_label": STATUS_LABELS.get(_upper(estimate.status_code), _upper(estimate.status_code)),
                "estimated_quantity": 0.0,
                "approved_quantity": 0.0,
                "item_count": 0,
                "locations": [],
            },
        )
        source["estimated_quantity"] += estimated_value
        source["approved_quantity"] += approved_number
        source["item_count"] += 1
        location = _estimate_item_location(item)
        if location and location not in source["locations"]:
            source["locations"].append(location)

    request_totals = _request_totals_for_estimate_groups(
        db,
        {(key[0], key[1], key[2], key[3]) for key in groups.keys()},
    )
    rows: list[dict[str, Any]] = []
    for key, group in groups.items():
        scope_key = (key[0], key[1], key[2], key[3])
        request_total = request_totals.get(scope_key, {})
        requested_quantity = _round_quantity(request_total.get("requested", 0))
        request_approved_quantity = _round_quantity(request_total.get("approved", 0))
        approved_quantity = _round_quantity(group["approved_quantity_total"])
        remaining_quantity = _round_quantity(approved_quantity - request_approved_quantity)
        technical_specs_values = group.pop("_technical_specs_values", [])
        group["technical_specs"] = "، ".join(technical_specs_values) if technical_specs_values else group.get("technical_specs")
        sources = []
        for source in sorted(group.pop("_source_map").values(), key=lambda row: (str(row.get("estimate_date") or ""), str(row.get("estimate_no") or "")), reverse=True):
            sources.append(
                {
                    **source,
                    "estimated_quantity": _round_quantity(source.get("estimated_quantity")),
                    "approved_quantity": _round_quantity(source.get("approved_quantity")),
                    "location": " / ".join(source.get("locations") or []),
                }
            )
        rows.append(
            {
                **group,
                "estimated_quantity_total": _round_quantity(group["estimated_quantity_total"]),
                "approved_quantity_total": approved_quantity,
                "requested_quantity_total": request_approved_quantity,
                "requested_quantity_raw_total": requested_quantity,
                "request_approved_quantity_total": request_approved_quantity,
                "remaining_quantity": remaining_quantity,
                "estimate_count": len(sources),
                "source_estimate_numbers": "، ".join(str(source.get("estimate_no") or "") for source in sources if source.get("estimate_no")),
                "source_estimates": sources,
            }
        )
    rows.sort(
        key=lambda row: (
            _upper(row.get("project_code")),
            _norm(row.get("organization_name")),
            _norm(row.get("contract_number")),
            _upper(row.get("material_code")),
        )
    )
    total = len(rows)
    return rows[max(0, skip) : max(0, skip) + max(1, limit)], total


def _serialize_status(row: MaterialEstimateStatusLog) -> dict[str, Any]:
    return {
        "id": row.id,
        "from_status": row.from_status,
        "to_status": row.to_status,
        "changed_by_id": row.changed_by_id,
        "changed_by_name": row.changed_by.full_name if row.changed_by else None,
        "changed_at": _to_iso(row.changed_at),
        "note": row.note,
    }


def _serialize_comment(row: MaterialEstimateComment) -> dict[str, Any]:
    return {
        "id": row.id,
        "comment_text": row.comment_text,
        "comment_type": row.comment_type,
        "created_by_id": row.created_by_id,
        "created_by_name": row.created_by.full_name if row.created_by else None,
        "created_at": _to_iso(row.created_at),
    }


def _serialize_attachment(row: MaterialEstimateAttachment) -> dict[str, Any]:
    return {
        "id": row.id,
        "estimate_id": row.estimate_id,
        "file_name": row.file_name,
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
        "download_url": f"/api/v1/material-estimates/attachments/{row.id}/download",
        "preview_url": f"/api/v1/material-estimates/attachments/{row.id}/preview",
    }


def _normalize_file_kind(value: str | None) -> str:
    kind = _norm(value or "attachment").lower()
    if kind not in FILE_KINDS:
        raise HTTPException(status_code=400, detail=f"Invalid file_kind: {value}")
    return kind


def _storage_dir(db: Session, row: MaterialEstimate, file_kind: str) -> Path:
    storage_manager = StorageManager(db)
    base = storage_manager.get_site_log_base_path()
    kind = {"pdf": "PDF", "native": "Native", "attachment": "Attachment"}.get(file_kind, "Attachment")
    slug = safe_name(row.estimate_no or f"ME-{row.id}")
    path = base / "material_estimates" / slug / kind
    if not storage_manager._is_webdav_primary_mode():
        path.mkdir(parents=True, exist_ok=True)
    return path


def _serve_attachment_file(db: Session, row: MaterialEstimateAttachment, disposition: str, media_type: str | None = None):
    storage_manager = StorageManager(db)
    stored_path = str(row.stored_path or "")
    if storage_manager._is_webdav_primary_mode():
        integrations = get_storage_integrations(db)
        runtime = resolve_nextcloud_runtime(integrations)
        adapter = NextcloudAdapter(
            base_url=str(runtime.get("base_url") or ""),
            username=str(runtime.get("username") or ""),
            app_password=str(runtime.get("app_password") or ""),
            verify_ssl=bool(runtime.get("verify_ssl", True)),
            timeout=int(runtime.get("timeout") or 30),
        )
        content = adapter.download(stored_path)
        filename = safe_name(row.file_name or "attachment")
        headers = {"Content-Disposition": f'{disposition}; filename="{filename}"'}
        return StreamingResponse(iter([content]), media_type=media_type or row.detected_mime or row.mime_type or "application/octet-stream", headers=headers)

    path = Path(stored_path)
    if not path.exists():
        raise HTTPException(status_code=404, detail="Attachment file not found")
    return FileResponse(path, filename=row.file_name, media_type=media_type or row.detected_mime or row.mime_type, content_disposition_type=disposition)


@router.get("/catalog")
def catalog(
    module_key: str = Query(default="contractor"),
    project_code: Optional[str] = Query(default=None),
    organization_id: Optional[int] = Query(default=None, ge=1),
    organization_contract_id: Optional[int] = Query(default=None, ge=1),
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("material_requests:read")),
):
    body = mr.catalog(
        module_key=module_key,
        project_code=project_code,
        organization_id=organization_id,
        organization_contract_id=organization_contract_id,
        db=db,
        user=user,
    )
    body["estimate_statuses"] = [{"code": code, "label": STATUS_LABELS[code]} for code in ["DRAFT", "SUBMITTED", "RETURNED", "APPROVED"]]
    return body


@router.get("/list")
def list_estimates(
    module_key: str = Query(default="contractor"),
    status_code: Optional[str] = Query(default=None),
    project_code: Optional[str] = Query(default=None),
    organization_contract_id: Optional[int] = Query(default=None, ge=1),
    q: Optional[str] = Query(default=None),
    date_from: Optional[datetime] = Query(default=None),
    date_to: Optional[datetime] = Query(default=None),
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("material_requests:read")),
):
    if not _table_exists(db, "material_estimates"):
        return {"ok": True, "data": [], "total": 0}
    module = _norm(module_key).lower() or "contractor"
    query = db.query(MaterialEstimate)
    query = apply_scope_query_filters(query, db, user, project_column=MaterialEstimate.project_code)
    if not _is_admin(user):
        category = _category(user)
        user_org_id = int(getattr(user, "organization_id", 0) or 0)
        if module == "contractor":
            if category != OrganizationType.CONTRACTOR.value:
                raise HTTPException(status_code=403, detail="Contractor module access denied.")
            query = query.filter(MaterialEstimate.organization_id == user_org_id)
        elif module == "consultant":
            if category != OrganizationType.CONSULTANT.value:
                raise HTTPException(status_code=403, detail="Consultant module access denied.")
            query = query.filter(MaterialEstimate.approver_org_id == user_org_id)
        else:
            raise HTTPException(status_code=400, detail="Invalid module_key.")
    if status_code:
        query = query.filter(MaterialEstimate.status_code == _normalize_status(status_code))
    if project_code:
        query = query.filter(MaterialEstimate.project_code == _upper(project_code))
    if organization_contract_id:
        query = query.filter(MaterialEstimate.organization_contract_id == int(organization_contract_id))
    if date_from:
        query = query.filter(MaterialEstimate.estimate_date >= date_from)
    if date_to:
        query = query.filter(MaterialEstimate.estimate_date <= date_to)
    search = _norm(q)
    if search:
        pattern = f"%{search}%"
        query = query.filter(
            or_(
                MaterialEstimate.estimate_no.ilike(pattern),
                MaterialEstimate.contractor_note.ilike(pattern),
                MaterialEstimate.reviewer_note.ilike(pattern),
                MaterialEstimate.items.any(
                    or_(
                        MaterialEstimateItem.material_code.ilike(pattern),
                        MaterialEstimateItem.technical_specs.ilike(pattern),
                        MaterialEstimateItem.usage_block.ilike(pattern),
                        MaterialEstimateItem.usage_location.ilike(pattern),
                        MaterialEstimateItem.work_package.ilike(pattern),
                    )
                ),
            )
        )
    total = query.with_entities(func.count(MaterialEstimate.id)).scalar() or 0
    rows = (
        query.options(
            joinedload(MaterialEstimate.organization),
            joinedload(MaterialEstimate.approver_org),
            joinedload(MaterialEstimate.items),
            joinedload(MaterialEstimate.attachments),
        )
        .order_by(MaterialEstimate.updated_at.desc(), MaterialEstimate.id.desc())
        .offset(skip)
        .limit(limit)
        .all()
    )
    return {"ok": True, "data": [_serialize(row) for row in rows], "total": int(total)}


@router.get("/reports/summary")
def report_estimate_summary(
    module_key: str = Query(default="contractor"),
    status_code: Optional[str] = Query(default="APPROVED"),
    project_code: Optional[str] = Query(default=None),
    organization_id: Optional[int] = Query(default=None, ge=1),
    organization_contract_id: Optional[int] = Query(default=None, ge=1),
    q: Optional[str] = Query(default=None),
    date_from: Optional[datetime] = Query(default=None),
    date_to: Optional[datetime] = Query(default=None),
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("material_requests:read")),
):
    rows, total = _material_estimate_summary_rows(
        db,
        user,
        module_key=module_key,
        status_code=status_code,
        project_code=project_code,
        organization_id=organization_id,
        organization_contract_id=organization_contract_id,
        q=q,
        date_from=date_from,
        date_to=date_to,
        skip=skip,
        limit=limit,
    )
    return {"ok": True, "data": rows, "total": int(total)}


@router.get("/reports/summary.csv")
def report_estimate_summary_csv(
    module_key: str = Query(default="contractor"),
    status_code: Optional[str] = Query(default="APPROVED"),
    project_code: Optional[str] = Query(default=None),
    organization_id: Optional[int] = Query(default=None, ge=1),
    organization_contract_id: Optional[int] = Query(default=None, ge=1),
    q: Optional[str] = Query(default=None),
    search: Optional[str] = Query(default=None),
    date_from: Optional[datetime] = Query(default=None),
    date_to: Optional[datetime] = Query(default=None),
    limit: int = Query(default=5000, ge=1, le=5000),
    db: Session = Depends(get_db),
    principal: User | PowerBiReportAccess = Depends(_material_estimates_summary_csv_report_reader),
):
    rows, _ = _material_estimate_summary_rows(
        db,
        principal,
        module_key=module_key,
        status_code=status_code,
        project_code=project_code,
        organization_id=organization_id,
        organization_contract_id=organization_contract_id,
        q=search or q,
        date_from=date_from,
        date_to=date_to,
        skip=0,
        limit=limit,
    )
    filename = f"material_estimates_summary_{datetime.utcnow().strftime('%Y%m%d_%H%M%S')}.csv"
    columns = [
        "material_code",
        "material_title",
        "category",
        "main_group",
        "technical_specs",
        "unit",
        "estimated_quantity_total",
        "approved_quantity_total",
        "requested_quantity_total",
        "request_approved_quantity_total",
        "remaining_quantity",
        "estimate_count",
        "item_count",
        "source_estimate_numbers",
        "project_code",
        "organization_name",
        "contract_number",
        "approver_org_name",
    ]
    return dict_rows_csv_response(rows, filename=filename, columns=columns)


@router.get("/print-preview", response_class=HTMLResponse)
def print_batch_preview(
    ids: str = Query(..., min_length=1),
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("material_requests:read")),
):
    estimate_ids: list[int] = []
    seen: set[int] = set()
    for token in str(ids or "").replace(";", ",").split(","):
        value = token.strip()
        if not value:
            continue
        try:
            estimate_id = int(value)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="Invalid material estimate id list.") from exc
        if estimate_id <= 0 or estimate_id in seen:
            continue
        seen.add(estimate_id)
        estimate_ids.append(estimate_id)
    if not estimate_ids:
        raise HTTPException(status_code=400, detail="At least one material estimate id is required.")
    if len(estimate_ids) > 50:
        raise HTTPException(status_code=400, detail="At most 50 material estimates can be printed together.")
    rows: list[MaterialEstimate] = []
    for estimate_id in estimate_ids:
        row = _load_estimate_or_404(db, estimate_id)
        _enforce_estimate_scope(db, user, row)
        rows.append(row)
    return HTMLResponse(_render_estimate_batch_print_html(db, rows))


@router.post("/create")
def create_estimate(
    payload: MaterialEstimateCreateIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("material_requests:create")),
):
    _require_contractor_flow(user)
    estimate_date = payload.estimate_date or datetime.utcnow()
    project_code = mr._check_project_exists(db, payload.project_code)
    row = MaterialEstimate(
        estimate_no=_next_estimate_no(db, project_code=project_code, estimate_date=estimate_date),
        estimate_date=estimate_date,
        project_code=project_code,
        organization_id=int(payload.organization_id or getattr(user, "organization_id", 0) or 0),
        status_code="DRAFT",
        created_by_id=getattr(user, "id", None),
        created_at=datetime.utcnow(),
        updated_at=datetime.utcnow(),
    )
    _apply_common_fields(db, row, payload, user)
    db.add(row)
    db.flush()
    _record_status(db, estimate_id=row.id, from_status=None, to_status="DRAFT", user_id=getattr(user, "id", None), note="created")
    db.commit()
    return {"ok": True, "data": _serialize(_load_estimate_or_404(db, row.id), include_rows=True)}


@router.get("/{estimate_id:int}")
def get_estimate(
    estimate_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("material_requests:read")),
):
    row = _load_estimate_or_404(db, estimate_id)
    _enforce_estimate_scope(db, user, row)
    return {"ok": True, "data": _serialize(row, include_rows=True)}


@router.get("/{estimate_id:int}/print-preview", response_class=HTMLResponse)
def print_preview(
    estimate_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("material_requests:read")),
):
    row = _load_estimate_or_404(db, estimate_id)
    _enforce_estimate_scope(db, user, row)
    return HTMLResponse(_render_estimate_print_html(db, row))


@router.put("/{estimate_id:int}")
def update_estimate(
    estimate_id: int,
    payload: MaterialEstimateUpdateIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("material_requests:update")),
):
    _require_contractor_flow(user)
    row = _load_estimate_or_404(db, estimate_id)
    _enforce_estimate_scope(db, user, row)
    _enforce_editable(row)
    _apply_common_fields(db, row, payload, user)
    db.commit()
    return {"ok": True, "data": _serialize(_load_estimate_or_404(db, estimate_id), include_rows=True)}


@router.post("/{estimate_id:int}/submit")
def submit_estimate(
    estimate_id: int,
    payload: TransitionNoteIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("material_requests:submit")),
):
    _require_contractor_flow(user)
    row = _load_estimate_or_404(db, estimate_id)
    _enforce_estimate_scope(db, user, row)
    _enforce_editable(row)
    _check_submit_ready(db, row)
    prev = row.status_code
    row.status_code = "SUBMITTED"
    row.submitted_by_id = getattr(user, "id", None)
    row.submitted_at = datetime.utcnow()
    row.updated_at = datetime.utcnow()
    _record_status(db, estimate_id=estimate_id, from_status=prev, to_status="SUBMITTED", user_id=getattr(user, "id", None), note=payload.note)
    db.commit()
    return {"ok": True, "data": _serialize(_load_estimate_or_404(db, estimate_id), include_rows=True)}


@router.post("/{estimate_id:int}/return")
def return_estimate(
    estimate_id: int,
    payload: TransitionNoteIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("material_requests:review")),
):
    _require_consultant_flow(user)
    note = _norm(payload.note)
    if not note:
        raise HTTPException(status_code=400, detail="Return note is required.")
    row = _load_estimate_or_404(db, estimate_id)
    _enforce_estimate_scope(db, user, row)
    if _upper(row.status_code) != "SUBMITTED":
        raise HTTPException(status_code=409, detail="Only SUBMITTED material estimates can be returned.")
    prev = row.status_code
    row.status_code = "RETURNED"
    row.approved_by_id = None
    row.approved_at = None
    row.updated_at = datetime.utcnow()
    user_id = getattr(user, "id", None)
    db.add(MaterialEstimateComment(estimate_id=estimate_id, comment_text=note, comment_type="return", created_by_id=user_id, created_at=datetime.utcnow()))
    _record_status(db, estimate_id=estimate_id, from_status=prev, to_status="RETURNED", user_id=user_id, note=note)
    db.commit()
    return {"ok": True, "data": _serialize(_load_estimate_or_404(db, estimate_id), include_rows=True)}


@router.post("/{estimate_id:int}/approve")
def approve_estimate(
    estimate_id: int,
    payload: MaterialEstimateApproveIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("material_requests:review")),
):
    _require_consultant_flow(user)
    row = _load_estimate_or_404(db, estimate_id)
    _enforce_estimate_scope(db, user, row)
    if _upper(row.status_code) != "SUBMITTED":
        raise HTTPException(status_code=409, detail="Only SUBMITTED material estimates can be approved.")
    items_by_id = {int(item.id or 0): item for item in row.items or [] if int(item.id or 0) > 0}
    items_by_sort = {int(item.sort_order or 0): item for item in row.items or []}
    seen: set[int] = set()
    for review in payload.items:
        target = items_by_id.get(int(review.id or 0)) if review.id else None
        if target is None and review.sort_order is not None:
            target = items_by_sort.get(int(review.sort_order or 0))
        if target is None:
            raise HTTPException(status_code=400, detail="Review item does not match a material estimate row.")
        target.approved_quantity = review.approved_quantity if review.approved_quantity is not None else target.estimated_quantity
        target.review_note = _norm(review.review_note) or None
        seen.add(int(target.id or 0))
    for item in row.items or []:
        if int(item.id or 0) not in seen and item.approved_quantity is None:
            item.approved_quantity = item.estimated_quantity
    prev = row.status_code
    row.status_code = "APPROVED"
    row.reviewer_note = _norm(payload.reviewer_note) or _norm(payload.note) or row.reviewer_note
    row.approved_by_id = getattr(user, "id", None)
    row.approved_at = datetime.utcnow()
    row.updated_at = datetime.utcnow()
    _record_status(db, estimate_id=estimate_id, from_status=prev, to_status="APPROVED", user_id=getattr(user, "id", None), note=payload.note or payload.reviewer_note)
    db.commit()
    return {"ok": True, "data": _serialize(_load_estimate_or_404(db, estimate_id), include_rows=True)}


@router.get("/{estimate_id:int}/timeline")
def timeline(
    estimate_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("material_requests:read")),
):
    row = _load_estimate_or_404(db, estimate_id)
    _enforce_estimate_scope(db, user, row)
    rows = (
        db.query(MaterialEstimateStatusLog)
        .options(joinedload(MaterialEstimateStatusLog.changed_by))
        .filter(MaterialEstimateStatusLog.estimate_id == estimate_id)
        .order_by(MaterialEstimateStatusLog.changed_at.desc(), MaterialEstimateStatusLog.id.desc())
        .all()
    )
    return {"ok": True, "data": [_serialize_status(item) for item in rows]}


@router.get("/{estimate_id:int}/comments")
def list_comments(
    estimate_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("material_requests:read")),
):
    row = _load_estimate_or_404(db, estimate_id)
    _enforce_estimate_scope(db, user, row)
    rows = (
        db.query(MaterialEstimateComment)
        .options(joinedload(MaterialEstimateComment.created_by))
        .filter(MaterialEstimateComment.estimate_id == estimate_id)
        .order_by(MaterialEstimateComment.created_at.desc(), MaterialEstimateComment.id.desc())
        .all()
    )
    return {"ok": True, "data": [_serialize_comment(item) for item in rows]}


@router.post("/{estimate_id:int}/comments")
def create_comment(
    estimate_id: int,
    payload: MaterialEstimateCommentIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("material_requests:comment_create")),
):
    row = _load_estimate_or_404(db, estimate_id)
    _enforce_estimate_scope(db, user, row)
    item = MaterialEstimateComment(
        estimate_id=estimate_id,
        comment_text=_norm(payload.comment_text),
        comment_type=_norm(payload.comment_type) or "comment",
        created_by_id=getattr(user, "id", None),
        created_at=datetime.utcnow(),
    )
    db.add(item)
    db.commit()
    item = db.query(MaterialEstimateComment).options(joinedload(MaterialEstimateComment.created_by)).filter(MaterialEstimateComment.id == item.id).first()
    return {"ok": True, "data": _serialize_comment(item)}


@router.get("/{estimate_id:int}/attachments")
def list_attachments(
    estimate_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("material_requests:read")),
):
    row = _load_estimate_or_404(db, estimate_id)
    _enforce_estimate_scope(db, user, row)
    rows = (
        db.query(MaterialEstimateAttachment)
        .options(joinedload(MaterialEstimateAttachment.uploaded_by))
        .filter(MaterialEstimateAttachment.estimate_id == estimate_id)
        .order_by(MaterialEstimateAttachment.uploaded_at.desc(), MaterialEstimateAttachment.id.desc())
        .all()
    )
    return {"ok": True, "data": [_serialize_attachment(item) for item in rows]}


@router.post("/{estimate_id:int}/attachments")
def upload_attachment(
    estimate_id: int,
    file: UploadFile = File(...),
    file_kind: str = Form("attachment"),
    note: Optional[str] = Form(None),
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("material_requests:attachment_upload")),
):
    row = _load_estimate_or_404(db, estimate_id)
    _enforce_estimate_scope(db, user, row)
    if not file or not file.filename:
        raise HTTPException(status_code=400, detail="file is required")
    fk = _normalize_file_kind(file_kind)
    now = datetime.utcnow()
    original = safe_name(file.filename)
    unique = safe_name(f"{now.strftime('%Y%m%d%H%M%S%f')}_{original}")
    storage_manager = StorageManager(db)
    if storage_manager._is_webdav_primary_mode():
        integrations = get_storage_integrations(db)
        runtime = resolve_nextcloud_runtime(integrations)
        root_path = str(runtime.get("root_path") or "")
        base = storage_manager.get_site_log_webdav_base()
        kind = {"pdf": "PDF", "native": "Native", "attachment": "Attachment"}.get(fk, "Attachment")
        slug = safe_name(row.estimate_no or f"ME-{row.id}")
        absolute_path = f"{base}/material_estimates/{slug}/{kind}/{unique}"
        relative_path = StorageManager.relativize_webdav_path(absolute_path, root_path)
        saved = storage_manager.save_upload_to_webdav(file=file, remote_relative_path=relative_path, file_kind=fk)
        stored_path = saved.stored_path
    else:
        folder = _storage_dir(db, row, fk)
        saved = storage_manager.save_upload_secure(file=file, destination_folder=str(folder), new_name=unique, file_kind=fk)
        stored_path = str(Path(saved.stored_path))
    item = MaterialEstimateAttachment(
        estimate_id=estimate_id,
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
    db.add(item)
    db.commit()
    item = db.query(MaterialEstimateAttachment).options(joinedload(MaterialEstimateAttachment.uploaded_by)).filter(MaterialEstimateAttachment.id == item.id).first()
    return {"ok": True, "data": _serialize_attachment(item)}


@router.get("/attachments/{attachment_id:int}/download")
def download_attachment(
    attachment_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("material_requests:read")),
):
    item = _load_attachment_or_404(db, attachment_id)
    row = _load_estimate_or_404(db, item.estimate_id)
    _enforce_estimate_scope(db, user, row)
    return _serve_attachment_file(db, item, "attachment")


@router.get("/attachments/{attachment_id:int}/preview")
def preview_attachment(
    attachment_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("material_requests:read")),
):
    item = _load_attachment_or_404(db, attachment_id)
    row = _load_estimate_or_404(db, item.estimate_id)
    _enforce_estimate_scope(db, user, row)
    media_type = mr._attachment_preview_media_type(item)
    if not media_type:
        raise HTTPException(status_code=415, detail="Preview is supported only for PDF and image files.")
    return _serve_attachment_file(db, item, "inline", media_type)
