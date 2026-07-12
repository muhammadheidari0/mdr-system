from __future__ import annotations

import json
import os
from datetime import date, datetime, time as dt_time
from html import escape as html_escape
from pathlib import Path
from typing import Any, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile, status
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
    get_user_scope_filters,
    get_db,
    get_current_user,
    has_permission_for_user,
    require_permission,
)
from app.core.organizations import OrganizationType
from app.db.models import (
    Block,
    Discipline,
    Level,
    MaterialEstimate,
    MaterialEstimateItem,
    MaterialRequest,
    MaterialRequestAttachment,
    MaterialRequestComment,
    MaterialRequestItem,
    MaterialRequestSequence,
    MaterialRequestStatusLog,
    Organization,
    OrganizationApprovalRoute,
    OrganizationContract,
    Project,
    ReviewResult,
    SiteLog,
    SiteLogLocationCatalog,
    SiteLogMaterialCatalog,
    SiteLogMaterialRow,
)
from app.services.access_control import resolve_effective_access
from app.services.folder_service import safe_name
from app.services.nextcloud_adapter import NextcloudAdapter
from app.services.permit_qc.approval_route_service import approval_route_candidates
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


router = APIRouter(prefix="/material-requests", tags=["Material Requests"])
POWER_BI_MATERIAL_REQUESTS_TABLE_KEY = "material_requests"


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


def _power_bi_section_allowed(access: PowerBiReportAccess, section_key: str) -> None:
    allowed = {str(item or "").strip().lower() for item in access.allowed_report_sections or []}
    if allowed and str(section_key or "").strip().lower() not in allowed:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Power BI token is not allowed for this report table.")


def _material_requests_csv_report_reader(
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
        if not has_permission_for_user(db, user, POWER_BI_MATERIAL_REQUESTS_SCOPE):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Access denied. Missing permission: {POWER_BI_MATERIAL_REQUESTS_SCOPE}",
            )
        return user
    except HTTPException as exc:
        jwt_error = exc

    if is_power_bi_token_value(token):
        _, access = resolve_power_bi_report_access(
            db,
            token_value=token,
            client_ip=_request_client_ip(request),
            required_scope=POWER_BI_MATERIAL_REQUESTS_SCOPE,
        )
        _power_bi_section_allowed(access, POWER_BI_MATERIAL_REQUESTS_TABLE_KEY)
        return access

    raise jwt_error or HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )


REQUEST_KINDS = {"ISSUE_TO_CONTRACTOR", "CONTRACTOR_DELIVERY_TO_WAREHOUSE"}
STATUSES = {"DRAFT", "SUBMITTED", "RETURNED", "RESPONDED", "RECEIPT_SUBMITTED", "RECEIPT_RETURNED", "RECEIPT_CONFIRMED"}
PRIORITIES = {"LOW", "NORMAL", "HIGH", "URGENT"}
MATERIAL_REVIEW_RESULT_CODES = ("APPROVED", "APPROVED_AS_NOTED", "REJECTED")
REVIEW_RESULTS = set(MATERIAL_REVIEW_RESULT_CODES)
FILE_KINDS = {"pdf", "native", "attachment"}

REQUEST_KIND_LABELS = {
    "ISSUE_TO_CONTRACTOR": "خروج مصالح به پیمانکار",
    "CONTRACTOR_DELIVERY_TO_WAREHOUSE": "ورود مصالح پیمانکار به انبار کارفرما",
}
STATUS_LABELS = {
    "DRAFT": "پیش نویس",
    "SUBMITTED": "ارسال شده",
    "RETURNED": "برگشت شده",
    "RESPONDED": "پاسخ داده شده",
    "RECEIPT_SUBMITTED": "دریافت ارسال شده",
    "RECEIPT_RETURNED": "اصلاح دریافت",
    "RECEIPT_CONFIRMED": "دریافت نهایی تایید شد",
}
REVIEW_RESULT_LABELS = {
    "APPROVED": "تایید",
    "APPROVED_AS_NOTED": "تایید مشروط",
    "REJECTED": "رد / اصلاح شود",
}
PRIORITY_LABELS = {
    "LOW": "کم",
    "NORMAL": "عادی",
    "HIGH": "بالا",
    "URGENT": "فوری",
}


class MaterialRequestItemIn(BaseModel):
    id: Optional[int] = Field(default=None, ge=1)
    material_code: Optional[str] = Field(default=None, max_length=64)
    category: Optional[str] = Field(default=None, max_length=128)
    main_group: Optional[str] = Field(default=None, max_length=255)
    subgroup: Optional[str] = Field(default=None, max_length=255)
    standard_description: Optional[str] = None
    technical_specs: Optional[str] = None
    unit: Optional[str] = Field(default=None, max_length=64)
    requested_quantity: Optional[float] = Field(default=None, ge=0)
    approved_quantity: Optional[float] = Field(default=None, ge=0)
    need_by_date: Optional[datetime] = None
    usage_block: Optional[str] = Field(default=None, max_length=255)
    usage_location: Optional[str] = Field(default=None, max_length=255)
    work_package: Optional[str] = Field(default=None, max_length=128)
    review_result_code: Optional[str] = Field(default=None, max_length=32)
    review_note: Optional[str] = None
    sort_order: int = 0


class MaterialRequestCreateIn(BaseModel):
    request_kind: str = Field(default="ISSUE_TO_CONTRACTOR", max_length=64)
    request_date: Optional[datetime] = None
    priority: str = Field(default="NORMAL", max_length=32)
    project_code: str = Field(..., min_length=1, max_length=50)
    discipline_code: Optional[str] = Field(default=None, max_length=20)
    organization_id: Optional[int] = Field(default=None, ge=1)
    organization_contract_id: Optional[int] = Field(default=None, ge=1)
    approver_org_id: Optional[int] = Field(default=None, ge=1)
    recipient_org_id: Optional[int] = Field(default=None, ge=1)
    warehouse_name: Optional[str] = Field(default=None, max_length=255)
    site_block: Optional[str] = Field(default=None, max_length=255)
    category: Optional[str] = Field(default=None, max_length=128)
    main_group: Optional[str] = Field(default=None, max_length=255)
    subgroup: Optional[str] = Field(default=None, max_length=255)
    contractor_note: Optional[str] = None
    attachment_checks: list[str] = Field(default_factory=list)
    signatures: dict[str, Any] = Field(default_factory=dict)
    items: list[MaterialRequestItemIn] = Field(default_factory=list)


class MaterialRequestUpdateIn(BaseModel):
    request_kind: Optional[str] = Field(default=None, max_length=64)
    request_date: Optional[datetime] = None
    priority: Optional[str] = Field(default=None, max_length=32)
    project_code: Optional[str] = Field(default=None, min_length=1, max_length=50)
    discipline_code: Optional[str] = Field(default=None, max_length=20)
    organization_id: Optional[int] = Field(default=None, ge=1)
    organization_contract_id: Optional[int] = Field(default=None, ge=1)
    approver_org_id: Optional[int] = Field(default=None, ge=1)
    recipient_org_id: Optional[int] = Field(default=None, ge=1)
    warehouse_name: Optional[str] = Field(default=None, max_length=255)
    site_block: Optional[str] = Field(default=None, max_length=255)
    category: Optional[str] = Field(default=None, max_length=128)
    main_group: Optional[str] = Field(default=None, max_length=255)
    subgroup: Optional[str] = Field(default=None, max_length=255)
    contractor_note: Optional[str] = None
    attachment_checks: Optional[list[str]] = None
    signatures: Optional[dict[str, Any]] = None
    items: Optional[list[MaterialRequestItemIn]] = None


class TransitionNoteIn(BaseModel):
    note: Optional[str] = None


class MaterialRequestReviewItemIn(BaseModel):
    id: Optional[int] = Field(default=None, ge=1)
    sort_order: Optional[int] = None
    review_result_code: str = Field(..., min_length=1, max_length=32)
    approved_quantity: Optional[float] = Field(default=None, ge=0)
    review_note: Optional[str] = None


class MaterialRequestRespondIn(BaseModel):
    review_result_code: Optional[str] = Field(default=None, max_length=32)
    reviewer_note: Optional[str] = None
    note: Optional[str] = None
    items: list[MaterialRequestReviewItemIn] = Field(default_factory=list)


class MaterialRequestReceiptItemIn(BaseModel):
    id: Optional[int] = Field(default=None, ge=1)
    sort_order: Optional[int] = None
    received_quantity: Optional[float] = Field(default=None, ge=0)
    received_note: Optional[str] = None


class MaterialRequestReceiptIn(BaseModel):
    receipt_note: Optional[str] = None
    items: list[MaterialRequestReceiptItemIn] = Field(default_factory=list)


class MaterialRequestReceiptDecisionIn(BaseModel):
    note: Optional[str] = None


class MaterialRequestCommentIn(BaseModel):
    comment_text: str = Field(..., min_length=1)
    comment_type: str = Field(default="comment", max_length=32)


def _norm(value: Any) -> str:
    return str(value or "").strip()


def _upper(value: Any) -> str:
    return _norm(value).upper()


def _to_iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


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


def _json_list(value: str | None) -> list[str]:
    try:
        parsed = json.loads(str(value or "[]"))
    except Exception:
        return []
    if not isinstance(parsed, list):
        return []
    return [str(item).strip() for item in parsed if str(item or "").strip()]


def _json_dict(value: str | None) -> dict[str, Any]:
    try:
        parsed = json.loads(str(value or "{}"))
    except Exception:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _dump_list(values: list[str] | None) -> str:
    return json.dumps([_norm(item) for item in values or [] if _norm(item)], ensure_ascii=False)


def _dump_dict(value: dict[str, Any] | None) -> str:
    return json.dumps(value or {}, ensure_ascii=False)


def _category(user: User) -> str:
    return str(resolve_effective_access(user).permission_category or "").strip().lower()


def _is_admin(user: User) -> bool:
    return bool(resolve_effective_access(user).is_system_admin)


def _require_contractor_flow(user: User) -> None:
    if _is_admin(user):
        return
    if _category(user) != OrganizationType.CONTRACTOR.value:
        raise HTTPException(status_code=403, detail="Only contractor users can create or submit material requests.")


def _require_consultant_flow(user: User) -> None:
    if _is_admin(user):
        return
    if _category(user) != OrganizationType.CONSULTANT.value:
        raise HTTPException(status_code=403, detail="Only consultant users can review material requests.")


def _normalize_request_kind(value: str | None) -> str:
    kind = _upper(value or "ISSUE_TO_CONTRACTOR")
    if kind not in REQUEST_KINDS:
        raise HTTPException(status_code=400, detail=f"Invalid request_kind: {value}")
    return kind


def _normalize_priority(value: str | None) -> str:
    priority = _upper(value or "NORMAL")
    priority = {"MEDIUM": "NORMAL", "CRITICAL": "URGENT"}.get(priority, priority)
    if priority not in PRIORITIES:
        raise HTTPException(status_code=400, detail=f"Invalid priority: {value}")
    return priority


def _normalize_review_result(value: str | None, *, required: bool = False) -> str | None:
    code = _upper(value)
    if not code:
        if required:
            raise HTTPException(status_code=400, detail="review_result_code is required.")
        return None
    if code not in REVIEW_RESULTS:
        raise HTTPException(status_code=400, detail=f"Invalid review_result_code: {value}")
    return code


def _material_review_result_rows_by_code(db: Session) -> dict[str, ReviewResult]:
    rows = (
        db.query(ReviewResult)
        .filter(
            ReviewResult.code.in_(list(MATERIAL_REVIEW_RESULT_CODES)),
            ReviewResult.is_active.is_(True),
        )
        .all()
    )
    return {_upper(row.code): row for row in rows}


def _require_configured_review_results(db: Session, codes: list[str | None]) -> None:
    normalized_codes: set[str] = set()
    for code in codes:
        normalized = _normalize_review_result(code)
        if normalized:
            normalized_codes.add(normalized)
    if not normalized_codes:
        return
    configured = set(_material_review_result_rows_by_code(db))
    missing = sorted(normalized_codes - configured)
    if missing:
        raise HTTPException(
            status_code=400,
            detail=f"Review result(s) are not configured in review_results: {', '.join(missing)}",
        )


def _normalize_file_kind(value: str | None) -> str:
    kind = _norm(value or "attachment").lower()
    if kind not in FILE_KINDS:
        raise HTTPException(status_code=400, detail=f"Invalid file_kind: {value}")
    return kind


def _to_day_start(value: date | datetime | None) -> datetime:
    if value is None:
        value = datetime.utcnow()
    if isinstance(value, datetime):
        day = value
    else:
        day = datetime.combine(value, dt_time.min)
    return day.replace(hour=0, minute=0, second=0, microsecond=0, tzinfo=None)


def _check_project_exists(db: Session, project_code: str) -> str:
    code = _upper(project_code)
    if not db.query(Project.code).filter(Project.code == code).first():
        raise HTTPException(status_code=404, detail="Project not found")
    return code


def _table_columns(db: Session, table_name: str) -> set[str]:
    try:
        inspector = inspect(db.get_bind())
        if not inspector.has_table(table_name):
            return set()
        return {str(column.get("name") or "") for column in inspector.get_columns(table_name)}
    except Exception:
        return set()


def _material_request_floor_options(
    db: Session,
    user: User,
    *,
    project_code: str | None = None,
) -> list[dict[str, str]]:
    project_filter = _upper(project_code)
    seen: set[tuple[str, str]] = set()
    floors: list[dict[str, str]] = []

    project_query = apply_scope_query_filters(
        db.query(Project.code),
        db,
        user,
        project_column=Project.code,
    )
    if project_filter:
        project_query = project_query.filter(Project.code == project_filter)
    project_codes = [
        _upper(row[0])
        for row in project_query.order_by(Project.code.asc()).limit(1000).all()
        if _upper(row[0])
    ]

    official_levels = (
        db.query(Level)
        .order_by(Level.sort_order.asc(), Level.code.asc())
        .all()
    )
    for project_key in project_codes:
        for level in official_levels:
            level_code = _upper(level.code)
            if not level_code:
                continue
            label_parts = [level_code, _norm(level.name_p) or _norm(level.name_e)]
            label = " - ".join(part for part in label_parts if part) or level_code
            marker = (project_key, level_code.casefold())
            if marker in seen:
                continue
            seen.add(marker)
            floors.append({"project_code": project_key, "value": level_code, "label": label})

    return floors


def _check_optional_discipline(db: Session, discipline_code: str | None) -> str | None:
    code = _upper(discipline_code)
    if not code:
        return None
    if not db.query(Discipline.code).filter(Discipline.code == code).first():
        raise HTTPException(status_code=404, detail="Discipline not found")
    return code


def _check_optional_org(db: Session, org_id: int | None, *, field_name: str) -> int | None:
    value = int(org_id or 0) or None
    if not value:
        return None
    if not db.query(Organization.id).filter(Organization.id == value).first():
        raise HTTPException(status_code=404, detail=f"{field_name} not found")
    return value


def _contract_block_label(block: Any | None) -> str | None:
    if not block:
        return None
    code = _norm(getattr(block, "code", None))
    name = _norm(getattr(block, "name", None))
    if code and name:
        return f"{code} - {name}"
    return code or name or None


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


def _resolve_contract_snapshot(
    db: Session,
    *,
    organization_id: int,
    organization_contract_id: int | None,
    current_number: str | None = None,
    current_subject: str | None = None,
    current_block: str | None = None,
) -> tuple[int | None, str | None, str | None, str | None]:
    if not organization_contract_id:
        return None, _norm(current_number) or None, _norm(current_subject) or None, _norm(current_block) or None
    contract = _load_contract_or_404(db, int(organization_contract_id))
    if int(contract.organization_id or 0) != int(organization_id or 0):
        raise HTTPException(status_code=400, detail="Selected contract does not belong to the contractor organization.")
    return (
        int(contract.id),
        _norm(contract.contract_number) or None,
        _norm(contract.subject) or None,
        _contract_block_label(getattr(contract, "block", None)),
    )


def _site_log_approval_routes(
    db: Session,
    *,
    contractor_org_id: int | None,
    project_code: str | None,
    organization_contract_id: int | None,
) -> list[OrganizationApprovalRoute]:
    return [
        row
        for row in approval_route_candidates(
            db,
            contractor_org_id=contractor_org_id,
            project_code=project_code,
            organization_contract_id=organization_contract_id,
            permit_only=False,
        )
        if bool(row.applies_to_site_log) or bool(row.applies_to_permit_qc)
    ]


def _resolve_approver_org_id(
    db: Session,
    *,
    contractor_org_id: int | None,
    project_code: str | None,
    organization_contract_id: int | None,
    requested_approver_org_id: int | None,
    required: bool,
) -> int | None:
    requested = int(requested_approver_org_id or 0) or None
    routes = _site_log_approval_routes(
        db,
        contractor_org_id=contractor_org_id,
        project_code=project_code,
        organization_contract_id=organization_contract_id,
    )
    if requested:
        _check_optional_org(db, requested, field_name="approver_org_id")
        if routes and not any(int(route.approver_org_id or 0) == requested for route in routes):
            raise HTTPException(status_code=403, detail="Selected approver organization is not routed for this contractor.")
        if required and not routes:
            raise HTTPException(status_code=400, detail="No material request approval route is defined for this contractor/project/contract.")
        return requested
    if routes:
        return int(routes[0].approver_org_id or 0) or None
    if required:
        raise HTTPException(status_code=400, detail="No material request approval route is defined for this contractor/project/contract.")
    return None


def _next_request_no(db: Session, *, project_code: str, request_kind: str, request_date: datetime) -> str:
    pcode = _upper(project_code)
    kind = _normalize_request_kind(request_kind)
    day = _to_day_start(request_date)
    seq = (
        db.query(MaterialRequestSequence)
        .filter(
            MaterialRequestSequence.project_code == pcode,
            MaterialRequestSequence.request_kind == kind,
            MaterialRequestSequence.request_date == day,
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
            MaterialRequestSequence(
                project_code=pcode,
                request_kind=kind,
                request_date=day,
                next_value=2,
                updated_at=datetime.utcnow(),
            )
        )
    suffix = "OUT" if kind == "ISSUE_TO_CONTRACTOR" else "IN"
    return f"{pcode}-MR-{suffix}-{day.strftime('%Y%m%d')}-{value:04d}"


def _record_status(
    db: Session,
    *,
    request_id: int,
    from_status: str | None,
    to_status: str,
    user_id: int | None,
    note: str | None = None,
) -> None:
    db.add(
        MaterialRequestStatusLog(
            request_id=int(request_id),
            from_status=_upper(from_status) or None,
            to_status=_upper(to_status),
            changed_by_id=user_id,
            changed_at=datetime.utcnow(),
            note=_norm(note) or None,
        )
    )


def _has_item_content(item: MaterialRequestItemIn) -> bool:
    return any(
        _norm(value)
        for value in (
            item.material_code,
            item.category,
            item.main_group,
            item.standard_description,
            item.technical_specs,
            item.unit,
            item.usage_block,
            item.usage_location,
            item.work_package,
            item.review_note,
        )
    ) or item.requested_quantity is not None or item.approved_quantity is not None or item.need_by_date is not None


def _same_catalog_text(left: Any, right: Any) -> bool:
    return _norm(left).casefold() == _norm(right).casefold()


def _active_material_catalog_query(db: Session):
    return db.query(SiteLogMaterialCatalog).filter(SiteLogMaterialCatalog.is_active.is_(True))


def _catalog_material_for_item(db: Session, item: MaterialRequestItemIn) -> SiteLogMaterialCatalog:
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


def _replace_items(db: Session, row: MaterialRequest, items: list[MaterialRequestItemIn] | None) -> None:
    if items is None:
        return
    row.items[:] = []
    for index, item in enumerate(items):
        if not _has_item_content(item):
            continue
        material = _catalog_material_for_item(db, item)
        review_result = _normalize_review_result(item.review_result_code)
        row.items.append(
            MaterialRequestItem(
                material_code=_norm(material.code) or None,
                category=_norm(material.category) or _norm(item.category) or None,
                main_group=_norm(material.main_group) or _norm(item.main_group) or None,
                subgroup=None,
                standard_description=_norm(item.standard_description) or _norm(material.label) or None,
                technical_specs=_norm(item.technical_specs) or None,
                unit=_norm(item.unit) or _norm(material.unit) or None,
                requested_quantity=item.requested_quantity,
                approved_quantity=item.approved_quantity,
                need_by_date=item.need_by_date,
                usage_block=_norm(item.usage_block) or None,
                usage_location=_norm(item.usage_location) or None,
                work_package=_norm(item.work_package) or None,
                review_result_code=review_result,
                review_note=_norm(item.review_note) or None,
                sort_order=int(item.sort_order if item.sort_order is not None else index),
            )
        )


def _load_request_or_404(db: Session, request_id: int) -> MaterialRequest:
    row = (
        db.query(MaterialRequest)
        .options(
            joinedload(MaterialRequest.project),
            joinedload(MaterialRequest.discipline),
            joinedload(MaterialRequest.organization),
            joinedload(MaterialRequest.organization_contract),
            joinedload(MaterialRequest.approver_org),
            joinedload(MaterialRequest.recipient_org),
            joinedload(MaterialRequest.review_result),
            joinedload(MaterialRequest.created_by),
            joinedload(MaterialRequest.submitted_by),
            joinedload(MaterialRequest.responded_by),
            joinedload(MaterialRequest.receipt_submitted_by),
            joinedload(MaterialRequest.receipt_confirmed_by),
            joinedload(MaterialRequest.items).joinedload(MaterialRequestItem.review_result),
            joinedload(MaterialRequest.attachments).joinedload(MaterialRequestAttachment.uploaded_by),
        )
        .filter(MaterialRequest.id == int(request_id))
        .first()
    )
    if not row:
        raise HTTPException(status_code=404, detail="Material request not found")
    return row


def _load_attachment_or_404(db: Session, attachment_id: int) -> MaterialRequestAttachment:
    row = (
        db.query(MaterialRequestAttachment)
        .options(joinedload(MaterialRequestAttachment.uploaded_by))
        .filter(MaterialRequestAttachment.id == int(attachment_id))
        .first()
    )
    if not row:
        raise HTTPException(status_code=404, detail="Attachment not found")
    return row


def _enforce_request_scope(db: Session, user: User, row: MaterialRequest) -> None:
    enforce_scope_access(db, user, project_code=row.project_code, discipline_code=row.discipline_code)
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
    raise HTTPException(status_code=403, detail="Material request access denied.")


def _enforce_editable(row: MaterialRequest, user: User) -> None:
    del user
    status = _upper(row.status_code)
    if status == "RESPONDED":
        raise HTTPException(status_code=409, detail="Responded material requests are read-only.")
    if status not in {"DRAFT", "RETURNED"}:
        raise HTTPException(status_code=409, detail="Only DRAFT or RETURNED material requests can be edited.")


def _enforce_not_responded(row: MaterialRequest, user: User) -> None:
    del user
    if _upper(row.status_code) == "RESPONDED":
        raise HTTPException(status_code=409, detail="Responded material requests are read-only.")


def _receipt_info(row: MaterialRequestItem) -> dict[str, Any]:
    approved = row.approved_quantity
    received = row.received_quantity
    delta = None
    variance_type = None
    warning = None
    if received is not None and approved is not None:
        delta = float(received) - float(approved)
        if delta > 1e-9:
            variance_type = "OVER_APPROVED"
            warning = {
                "warning_type": "RECEIVED_OVER_APPROVED",
                "message": "مقدار دریافتی بیشتر از مقدار تاییدشده است.",
            }
        elif delta < -1e-9:
            variance_type = "UNDER_APPROVED"
        else:
            variance_type = "MATCHED"
    elif received is not None and approved is None:
        warning = {
            "warning_type": "NO_APPROVED_QUANTITY",
            "message": "برای این ردیف مقدار تاییدی ثبت نشده است.",
        }
    return {
        "received_quantity": received,
        "received_quantity_text": _format_material_quantity(received, row.unit),
        "received_note": row.received_note,
        "receipt_delta_quantity": delta,
        "receipt_delta_text": _format_material_quantity(delta, row.unit) if delta is not None else "-",
        "receipt_variance_type": variance_type,
        "receipt_warning": warning,
    }


def _serialize_item(row: MaterialRequestItem) -> dict[str, Any]:
    code = _upper(row.review_result_code)
    payload = {
        "id": row.id,
        "material_code": row.material_code,
        "category": row.category,
        "main_group": row.main_group,
        "subgroup": row.subgroup,
        "standard_description": row.standard_description,
        "technical_specs": row.technical_specs,
        "unit": row.unit,
        "requested_quantity": row.requested_quantity,
        "approved_quantity": row.approved_quantity,
        "need_by_date": _to_iso(row.need_by_date),
        "usage_block": row.usage_block,
        "usage_location": row.usage_location,
        "work_package": row.work_package,
        "review_result_code": code or None,
        "review_result_label": REVIEW_RESULT_LABELS.get(code, code) if code else None,
        "review_note": row.review_note,
        "sort_order": row.sort_order,
    }
    payload.update(_receipt_info(row))
    return payload


def _estimate_tables_available(db: Session) -> bool:
    try:
        inspector = inspect(db.get_bind())
        return inspector.has_table("material_estimates") and inspector.has_table("material_estimate_items")
    except Exception:
        return False


def _request_scope_contract_filter(query, model: Any, contract_id: int | None):
    if contract_id:
        return query.filter(model.organization_contract_id == int(contract_id))
    return query.filter(model.organization_contract_id.is_(None))


def _estimate_comparisons(db: Session | None, row: MaterialRequest) -> dict[int, dict[str, Any]]:
    if db is None or not _estimate_tables_available(db):
        return {}
    items = [item for item in row.items or [] if _norm(item.material_code)]
    if not items:
        return {}
    codes = sorted({_upper(item.material_code) for item in items if _upper(item.material_code)})
    if not codes:
        return {}

    estimate_query = (
        db.query(
            func.upper(MaterialEstimateItem.material_code).label("material_code"),
            func.sum(func.coalesce(MaterialEstimateItem.approved_quantity, MaterialEstimateItem.estimated_quantity, 0)).label("quantity"),
        )
        .join(MaterialEstimate, MaterialEstimate.id == MaterialEstimateItem.estimate_id)
        .filter(
            MaterialEstimate.status_code == "APPROVED",
            MaterialEstimate.project_code == row.project_code,
            MaterialEstimate.organization_id == row.organization_id,
            func.upper(MaterialEstimateItem.material_code).in_(codes),
        )
        .group_by(func.upper(MaterialEstimateItem.material_code))
    )
    estimate_query = _request_scope_contract_filter(estimate_query, MaterialEstimate, row.organization_contract_id)
    approved_by_code = {
        _upper(item.material_code): float(item.quantity or 0)
        for item in estimate_query.all()
    }

    requested_query = (
        db.query(
            func.upper(MaterialRequestItem.material_code).label("material_code"),
            func.sum(func.coalesce(MaterialRequestItem.requested_quantity, 0)).label("quantity"),
        )
        .join(MaterialRequest, MaterialRequest.id == MaterialRequestItem.request_id)
        .filter(
            MaterialRequest.id != int(row.id or 0),
            MaterialRequest.status_code.in_(["SUBMITTED", "RESPONDED", "RECEIPT_SUBMITTED", "RECEIPT_RETURNED", "RECEIPT_CONFIRMED"]),
            MaterialRequest.project_code == row.project_code,
            MaterialRequest.organization_id == row.organization_id,
            func.upper(MaterialRequestItem.material_code).in_(codes),
        )
        .group_by(func.upper(MaterialRequestItem.material_code))
    )
    requested_query = _request_scope_contract_filter(requested_query, MaterialRequest, row.organization_contract_id)
    requested_by_code = {
        _upper(item.material_code): float(item.quantity or 0)
        for item in requested_query.all()
    }

    comparisons: dict[int, dict[str, Any]] = {}
    for item in items:
        code = _upper(item.material_code)
        approved_quantity = approved_by_code.get(code)
        requested_before = float(requested_by_code.get(code) or 0)
        requested_quantity = float(item.requested_quantity or 0)
        remaining = None if approved_quantity is None else max(float(approved_quantity) - requested_before, 0)
        warning_type = None
        message = None
        if approved_quantity is None:
            warning_type = "NO_APPROVED_ESTIMATE"
            message = "برای این مصالح برآورد تاییدشده پیدا نشد؛ مشاور باید بررسی کند."
        elif requested_quantity > float(remaining or 0) + 1e-9:
            warning_type = "EXCEEDS_APPROVED_ESTIMATE"
            message = "مقدار درخواستی بیشتر از برآورد تاییدشده است؛ مشاور باید بررسی کند."
        comparisons[int(item.id or item.sort_order or 0)] = {
            "item_id": item.id,
            "material_code": item.material_code,
            "approved_estimate_quantity": approved_quantity,
            "requested_before_quantity": requested_before,
            "estimated_remaining_quantity": remaining,
            "requested_quantity": requested_quantity,
            "warning_type": warning_type,
            "message": message,
        }
    return comparisons


def _format_material_quantity(value: Any, unit: Any = None) -> str:
    if value is None or value == "":
        return "-"
    try:
        number = float(value)
    except Exception:
        text = _norm(value)
    else:
        text = f"{number:.2f}".rstrip("0").rstrip(".")
    unit_text = _norm(unit)
    return f"{text} {unit_text}".strip()


def _material_item_title(row: MaterialRequestItem) -> str:
    return (
        _norm(row.standard_description)
        or _norm(row.technical_specs)
        or _norm(row.material_code)
        or "مصالح"
    )


def _serialize_item_summary(row: MaterialRequestItem) -> dict[str, Any]:
    code = _upper(row.review_result_code)
    location = " / ".join(
        part
        for part in [
            _norm(row.usage_block),
            _norm(row.usage_location),
            _norm(row.work_package),
        ]
        if part
    )
    payload = {
        "id": row.id,
        "material_code": row.material_code,
        "title": _material_item_title(row),
        "technical_specs": row.technical_specs,
        "unit": row.unit,
        "requested_quantity": row.requested_quantity,
        "approved_quantity": row.approved_quantity,
        "requested_quantity_text": _format_material_quantity(row.requested_quantity, row.unit),
        "approved_quantity_text": _format_material_quantity(row.approved_quantity, row.unit),
        "location": location,
        "review_result_code": code or None,
        "review_result_label": REVIEW_RESULT_LABELS.get(code, code) if code else None,
        "review_note": row.review_note,
    }
    payload.update(_receipt_info(row))
    return payload


def _serialize_item_report(row: MaterialRequestItem) -> dict[str, Any]:
    request = row.request
    kind = _upper(request.request_kind) if request else ""
    status = _upper(request.status_code) if request else ""
    request_review = _upper(request.review_result_code) if request else ""
    item_review = _upper(row.review_result_code)
    location = " / ".join(
        part
        for part in [
            _norm(row.usage_block),
            _norm(row.usage_location),
            _norm(row.work_package),
        ]
        if part
    )
    payload = {
        "id": row.id,
        "item_id": row.id,
        "item_sort_order": row.sort_order,
        "request_id": request.id if request else None,
        "request_no": request.request_no if request else None,
        "request_kind": kind,
        "request_kind_label": REQUEST_KIND_LABELS.get(kind, kind),
        "status_code": status,
        "status_label": STATUS_LABELS.get(status, status),
        "review_result_code": request_review or None,
        "review_result_label": REVIEW_RESULT_LABELS.get(request_review, request_review) if request_review else None,
        "request_date": _to_iso(request.request_date) if request else None,
        "priority": request.priority if request else None,
        "project_code": request.project_code if request else None,
        "discipline_code": request.discipline_code if request else None,
        "organization_id": request.organization_id if request else None,
        "organization_name": request.organization.name if request and request.organization else None,
        "organization_contract_id": request.organization_contract_id if request else None,
        "contract_number": request.contract_number if request else None,
        "contract_subject": request.contract_subject if request else None,
        "approver_org_id": request.approver_org_id if request else None,
        "approver_org_name": request.approver_org.name if request and request.approver_org else None,
        "recipient_org_id": request.recipient_org_id if request else None,
        "recipient_org_name": request.recipient_org.name if request and request.recipient_org else None,
        "warehouse_name": request.warehouse_name if request else None,
        "site_block": request.site_block if request else None,
        "receipt_submitted_by_id": request.receipt_submitted_by_id if request else None,
        "receipt_submitted_by_name": request.receipt_submitted_by.full_name if request and request.receipt_submitted_by else None,
        "receipt_submitted_at": _to_iso(request.receipt_submitted_at) if request else None,
        "receipt_confirmed_by_id": request.receipt_confirmed_by_id if request else None,
        "receipt_confirmed_by_name": request.receipt_confirmed_by.full_name if request and request.receipt_confirmed_by else None,
        "receipt_confirmed_at": _to_iso(request.receipt_confirmed_at) if request else None,
        "receipt_note": request.receipt_note if request else None,
        "receipt_review_note": request.receipt_review_note if request else None,
        "material_code": row.material_code,
        "material_title": _material_item_title(row),
        "category": row.category,
        "main_group": row.main_group,
        "subgroup": row.subgroup,
        "standard_description": row.standard_description,
        "technical_specs": row.technical_specs,
        "unit": row.unit,
        "requested_quantity": row.requested_quantity,
        "approved_quantity": row.approved_quantity,
        "requested_quantity_text": _format_material_quantity(row.requested_quantity, row.unit),
        "approved_quantity_text": _format_material_quantity(row.approved_quantity, row.unit),
        "need_by_date": _to_iso(row.need_by_date),
        "usage_block": row.usage_block,
        "usage_location": row.usage_location,
        "work_package": row.work_package,
        "location": location,
        "item_review_result_code": item_review or None,
        "item_review_result_label": REVIEW_RESULT_LABELS.get(item_review, item_review) if item_review else None,
        "review_note": row.review_note,
        "attachment_count": len(request.attachments or []) if request else 0,
    }
    payload.update(_receipt_info(row))
    return payload


def _material_item_summary_text(rows: list[MaterialRequestItem]) -> str:
    parts: list[str] = []
    for item in sorted(rows or [], key=lambda x: (x.sort_order or 0, x.id or 0)):
        summary = _serialize_item_summary(item)
        name = _norm(summary.get("title"))
        code = _norm(summary.get("material_code"))
        requested = _norm(summary.get("requested_quantity_text"))
        approved = _norm(summary.get("approved_quantity_text"))
        review = _norm(summary.get("review_result_label"))
        pieces = [name]
        if code and code != name:
            pieces.append(f"کد {code}")
        if requested and requested != "-":
            pieces.append(f"درخواست {requested}")
        if approved and approved != "-":
            pieces.append(f"تایید {approved}")
        if review:
            pieces.append(review)
        parts.append(" | ".join(pieces))
    return " ؛ ".join(parts)


def _serialize(row: MaterialRequest, include_rows: bool = False, db: Session | None = None) -> dict[str, Any]:
    kind = _upper(row.request_kind)
    status = _upper(row.status_code)
    review_result = _upper(row.review_result_code)
    sorted_items = sorted(row.items or [], key=lambda x: (x.sort_order or 0, x.id or 0))
    estimate_comparisons = _estimate_comparisons(db, row) if include_rows else {}
    estimate_warnings = [
        comparison
        for comparison in estimate_comparisons.values()
        if _norm(comparison.get("warning_type"))
    ]
    payload = {
        "id": row.id,
        "request_no": row.request_no,
        "request_kind": kind,
        "request_kind_label": REQUEST_KIND_LABELS.get(kind, kind),
        "status_code": status,
        "status_label": STATUS_LABELS.get(status, status),
        "review_result_code": review_result or None,
        "review_result_label": REVIEW_RESULT_LABELS.get(review_result, review_result) if review_result else None,
        "priority": row.priority,
        "request_date": _to_iso(row.request_date),
        "project_code": row.project_code,
        "discipline_code": row.discipline_code,
        "organization_id": row.organization_id,
        "organization_name": row.organization.name if row.organization else None,
        "organization_contract_id": row.organization_contract_id,
        "contract_number": row.contract_number,
        "contract_subject": row.contract_subject,
        "contract_block": row.contract_block,
        "approver_org_id": row.approver_org_id,
        "approver_org_name": row.approver_org.name if row.approver_org else None,
        "recipient_org_id": row.recipient_org_id,
        "recipient_org_name": row.recipient_org.name if row.recipient_org else None,
        "warehouse_name": row.warehouse_name,
        "site_block": row.site_block,
        "category": row.category,
        "main_group": row.main_group,
        "subgroup": row.subgroup,
        "contractor_note": row.contractor_note,
        "reviewer_note": row.reviewer_note,
        "receipt_note": row.receipt_note,
        "receipt_review_note": row.receipt_review_note,
        "attachment_checks": _json_list(row.attachment_checks_json),
        "signatures": _json_dict(row.signatures_json),
        "created_by_id": row.created_by_id,
        "created_by_name": row.created_by.full_name if row.created_by else None,
        "created_at": _to_iso(row.created_at),
        "updated_at": _to_iso(row.updated_at),
        "submitted_by_id": row.submitted_by_id,
        "submitted_by_name": row.submitted_by.full_name if row.submitted_by else None,
        "submitted_at": _to_iso(row.submitted_at),
        "responded_by_id": row.responded_by_id,
        "responded_by_name": row.responded_by.full_name if row.responded_by else None,
        "responded_at": _to_iso(row.responded_at),
        "receipt_submitted_by_id": row.receipt_submitted_by_id,
        "receipt_submitted_by_name": row.receipt_submitted_by.full_name if row.receipt_submitted_by else None,
        "receipt_submitted_at": _to_iso(row.receipt_submitted_at),
        "receipt_confirmed_by_id": row.receipt_confirmed_by_id,
        "receipt_confirmed_by_name": row.receipt_confirmed_by.full_name if row.receipt_confirmed_by else None,
        "receipt_confirmed_at": _to_iso(row.receipt_confirmed_at),
        "item_count": len(sorted_items),
        "item_summary": _material_item_summary_text(sorted_items),
        "item_summary_rows": [_serialize_item_summary(item) for item in sorted_items[:4]],
        "attachment_count": len(row.attachments or []),
        "estimate_warnings": estimate_warnings,
    }
    if include_rows:
        serialized_items = []
        for item in sorted_items:
            serialized = _serialize_item(item)
            comparison = estimate_comparisons.get(int(item.id or item.sort_order or 0))
            if comparison:
                serialized["estimate_reference"] = {
                    key: comparison.get(key)
                    for key in (
                        "approved_estimate_quantity",
                        "requested_before_quantity",
                        "estimated_remaining_quantity",
                    )
                }
                if comparison.get("warning_type"):
                    serialized["estimate_warning"] = {
                        "warning_type": comparison.get("warning_type"),
                        "message": comparison.get("message"),
                    }
            serialized_items.append(serialized)
        payload["items"] = serialized_items
    return payload


def _serialize_status(row: MaterialRequestStatusLog) -> dict[str, Any]:
    return {
        "id": row.id,
        "from_status": row.from_status,
        "to_status": row.to_status,
        "changed_by_id": row.changed_by_id,
        "changed_by_name": row.changed_by.full_name if row.changed_by else None,
        "changed_at": _to_iso(row.changed_at),
        "note": row.note,
    }


def _serialize_comment(row: MaterialRequestComment) -> dict[str, Any]:
    return {
        "id": row.id,
        "comment_text": row.comment_text,
        "comment_type": row.comment_type,
        "created_by_id": row.created_by_id,
        "created_by_name": row.created_by.full_name if row.created_by else None,
        "created_at": _to_iso(row.created_at),
    }


def _serialize_attachment(row: MaterialRequestAttachment) -> dict[str, Any]:
    return {
        "id": row.id,
        "request_id": row.request_id,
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
        "download_url": f"/api/v1/material-requests/attachments/{row.id}/download",
        "preview_url": f"/api/v1/material-requests/attachments/{row.id}/preview",
    }


def _apply_common_fields(db: Session, row: MaterialRequest, payload: MaterialRequestCreateIn | MaterialRequestUpdateIn, user: User) -> None:
    fields = set(getattr(payload, "model_fields_set", set()) or [])
    is_create = isinstance(payload, MaterialRequestCreateIn)
    if is_create or "request_kind" in fields:
        row.request_kind = _normalize_request_kind(payload.request_kind)
    if is_create or "priority" in fields:
        row.priority = _normalize_priority(payload.priority)
    if is_create or "request_date" in fields:
        row.request_date = payload.request_date or row.request_date or datetime.utcnow()
    if is_create or "project_code" in fields:
        row.project_code = _check_project_exists(db, payload.project_code or row.project_code)
    if is_create or "discipline_code" in fields:
        row.discipline_code = _check_optional_discipline(db, payload.discipline_code)

    if is_create:
        organization_id = int(payload.organization_id or getattr(user, "organization_id", 0) or 0)
    elif "organization_id" in fields:
        organization_id = int(payload.organization_id or 0)
    else:
        organization_id = int(row.organization_id or 0)
    if organization_id <= 0:
        raise HTTPException(status_code=400, detail="organization_id is required.")
    _check_optional_org(db, organization_id, field_name="organization_id")
    if not _is_admin(user) and _category(user) == OrganizationType.CONTRACTOR.value:
        enforce_organization_access(db, user, organization_id=organization_id)
    row.organization_id = organization_id

    if is_create or "organization_contract_id" in fields:
        row.organization_contract_id = payload.organization_contract_id
    row.organization_contract_id, row.contract_number, row.contract_subject, row.contract_block = _resolve_contract_snapshot(
        db,
        organization_id=row.organization_id,
        organization_contract_id=row.organization_contract_id,
        current_number=row.contract_number,
        current_subject=row.contract_subject,
        current_block=row.contract_block,
    )

    if is_create or "approver_org_id" in fields or {"project_code", "organization_id", "organization_contract_id"} & fields:
        row.approver_org_id = _resolve_approver_org_id(
            db,
            contractor_org_id=row.organization_id,
            project_code=row.project_code,
            organization_contract_id=row.organization_contract_id,
            requested_approver_org_id=payload.approver_org_id if (is_create or "approver_org_id" in fields) else row.approver_org_id,
            required=False,
        )

    if is_create or "recipient_org_id" in fields:
        row.recipient_org_id = _check_optional_org(db, payload.recipient_org_id, field_name="recipient_org_id")
    for attr in ("warehouse_name", "site_block", "category", "main_group", "subgroup", "contractor_note"):
        if is_create or attr in fields:
            setattr(row, attr, _norm(getattr(payload, attr, None)) or None)
    if is_create or "attachment_checks" in fields:
        row.attachment_checks_json = _dump_list(getattr(payload, "attachment_checks", None))
    if is_create or "signatures" in fields:
        row.signatures_json = _dump_dict(getattr(payload, "signatures", None))
    if is_create or "items" in fields:
        _replace_items(db, row, getattr(payload, "items", None))
    row.updated_at = datetime.utcnow()


def _validate_submit_ready(db: Session, row: MaterialRequest) -> None:
    if not row.items:
        raise HTTPException(status_code=400, detail="At least one material item is required before submit.")
    _resolve_approver_org_id(
        db,
        contractor_org_id=row.organization_id,
        project_code=row.project_code,
        organization_contract_id=row.organization_contract_id,
        requested_approver_org_id=row.approver_org_id,
        required=True,
    )
    for item in row.items:
        if item.requested_quantity is None:
            raise HTTPException(status_code=400, detail="requested_quantity is required for all material items.")


def _review_result_from_items(items: list[MaterialRequestItem]) -> str:
    codes = [_upper(item.review_result_code) for item in items if _upper(item.review_result_code)]
    return _review_result_from_codes(codes)


def _review_result_from_codes(codes: list[str]) -> str:
    if codes and all(code == "REJECTED" for code in codes):
        return "REJECTED"
    if any(code == "APPROVED_AS_NOTED" for code in codes):
        return "APPROVED_AS_NOTED"
    if any(code == "REJECTED" for code in codes):
        return "APPROVED_AS_NOTED"
    return "APPROVED"


def _apply_review(db: Session, row: MaterialRequest, payload: MaterialRequestRespondIn) -> None:
    items_by_id = {int(item.id or 0): item for item in row.items or [] if int(item.id or 0) > 0}
    items_by_sort = {int(item.sort_order or 0): item for item in row.items or []}
    seen: set[int] = set()
    assignments: list[tuple[MaterialRequestItem, str, float | None, str | None]] = []
    review_codes: list[str] = []
    for review in payload.items:
        target = items_by_id.get(int(review.id or 0)) if review.id else None
        if target is None and review.sort_order is not None:
            target = items_by_sort.get(int(review.sort_order or 0))
        if target is None:
            raise HTTPException(status_code=400, detail="Review item does not match a material request row.")
        code = _normalize_review_result(review.review_result_code, required=True)
        if code != "REJECTED" and review.approved_quantity is None:
            raise HTTPException(status_code=400, detail="approved_quantity is required for non-rejected rows.")
        assignments.append((target, code, review.approved_quantity if code != "REJECTED" else None, _norm(review.review_note) or None))
        review_codes.append(code)
        seen.add(int(target.id or 0))
    missing = [item for item in row.items or [] if int(item.id or 0) not in seen]
    if missing:
        raise HTTPException(status_code=400, detail="All material request rows must have a review result.")
    final_review_code = _normalize_review_result(payload.review_result_code) or _review_result_from_codes(review_codes)
    _require_configured_review_results(db, [*review_codes, final_review_code])
    for target, code, approved_quantity, review_note in assignments:
        target.review_result_code = code
        target.approved_quantity = approved_quantity
        target.review_note = review_note
    row.review_result_code = final_review_code
    row.reviewer_note = _norm(payload.reviewer_note) or _norm(payload.note) or row.reviewer_note


def _receipt_eligible_items(row: MaterialRequest) -> list[MaterialRequestItem]:
    return [
        item
        for item in row.items or []
        if _upper(item.review_result_code) in {"APPROVED", "APPROVED_AS_NOTED"}
    ]


def _ensure_receipt_editable(row: MaterialRequest) -> None:
    if _upper(row.request_kind) != "ISSUE_TO_CONTRACTOR":
        raise HTTPException(status_code=409, detail="Receipt entry is available only for issue-to-contractor material requests.")
    if _upper(row.status_code) not in {"RESPONDED", "RECEIPT_RETURNED"}:
        raise HTTPException(status_code=409, detail="Only responded or receipt-returned material requests can receive warehouse quantities.")
    if _upper(row.review_result_code) == "REJECTED":
        raise HTTPException(status_code=409, detail="Rejected material requests cannot receive warehouse quantities.")
    if not _receipt_eligible_items(row):
        raise HTTPException(status_code=409, detail="No approved material request rows are available for receipt entry.")


def _ensure_receipt_submitted(row: MaterialRequest) -> None:
    if _upper(row.request_kind) != "ISSUE_TO_CONTRACTOR":
        raise HTTPException(status_code=409, detail="Receipt confirmation is available only for issue-to-contractor material requests.")
    if _upper(row.status_code) != "RECEIPT_SUBMITTED":
        raise HTTPException(status_code=409, detail="Only receipt-submitted material requests can be confirmed or returned.")


def _apply_receipt(row: MaterialRequest, payload: MaterialRequestReceiptIn, *, require_complete: bool) -> None:
    eligible = _receipt_eligible_items(row)
    items_by_id = {int(item.id or 0): item for item in row.items or [] if int(item.id or 0) > 0}
    items_by_sort = {int(item.sort_order or 0): item for item in row.items or []}
    for receipt in payload.items or []:
        target = items_by_id.get(int(receipt.id or 0)) if receipt.id else None
        if target is None and receipt.sort_order is not None:
            target = items_by_sort.get(int(receipt.sort_order or 0))
        if target is None:
            raise HTTPException(status_code=400, detail="Receipt item does not match a material request row.")
        if target not in eligible:
            if receipt.received_quantity is not None or _norm(receipt.received_note):
                raise HTTPException(status_code=400, detail="Rejected material request rows cannot receive warehouse quantities.")
            continue
        target.received_quantity = receipt.received_quantity
        target.received_note = _norm(receipt.received_note) or None
    if payload.receipt_note is not None:
        row.receipt_note = _norm(payload.receipt_note) or None
    if require_complete:
        missing = [item for item in eligible if item.received_quantity is None]
        if missing:
            raise HTTPException(status_code=400, detail="received_quantity is required for all approved material request rows.")


def _storage_dir(db: Session, row: MaterialRequest, file_kind: str) -> Path:
    storage_manager = StorageManager(db)
    base = storage_manager.get_site_log_base_path()
    kind = {"pdf": "PDF", "native": "Native", "attachment": "Attachment"}.get(file_kind, "Attachment")
    slug = safe_name(row.request_no or f"MR-{row.id}")
    path = base / "material_requests" / slug / kind
    if not storage_manager._is_webdav_primary_mode():
        path.mkdir(parents=True, exist_ok=True)
    return path


def _nextcloud_adapter_for_webdav(db: Session) -> NextcloudAdapter:
    integrations = get_storage_integrations(db)
    runtime = resolve_nextcloud_runtime(integrations)
    return NextcloudAdapter(
        base_url=str(runtime.get("base_url") or ""),
        username=str(runtime.get("username") or ""),
        app_password=str(runtime.get("app_password") or ""),
        root_path=str(runtime.get("root_path") or ""),
        connect_timeout=float(runtime.get("connect_timeout") or 5),
        read_timeout=float(runtime.get("read_timeout") or 10),
        tls_verify=bool(runtime.get("tls_verify")),
    )


def _serve_attachment_file(
    db: Session,
    row: MaterialRequestAttachment,
    content_disposition_type: str = "attachment",
    media_type_override: str | None = None,
):
    if str(row.stored_path or "").strip().startswith("webdav://"):
        remote_path = str(row.stored_path or "").replace("webdav://", "", 1)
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
    path = Path(row.stored_path)
    if not path.exists():
        raise HTTPException(status_code=404, detail="Attachment file not found")
    return FileResponse(
        path=str(path),
        filename=row.file_name,
        media_type=media_type_override or row.detected_mime or row.mime_type,
        content_disposition_type=content_disposition_type,
    )


def _attachment_preview_media_type(row: MaterialRequestAttachment) -> str | None:
    for mime in [
        str(row.detected_mime or "").split(";", 1)[0].strip().lower(),
        str(row.mime_type or "").split(";", 1)[0].strip().lower(),
    ]:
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
            _nextcloud_adapter_for_webdav(db).delete_file(raw_path.replace("webdav://", "", 1))
        except Exception:
            pass
        return
    try:
        path = Path(raw_path)
        if path.exists():
            os.remove(path)
    except Exception:
        pass


def _render_print_html(row: MaterialRequest) -> str:
    payload = _serialize(row, include_rows=True)
    items = payload.get("items") or []
    checks = set(payload.get("attachment_checks") or [])
    check_labels = [
        ("datasheet", "کاتالوگ / دیتاشیت مصالح"),
        ("coa", "گواهی کیفیت / COA"),
        ("sample", "نمونه فیزیکی تحویل شده"),
        ("spec_compliance", "مطابقت با مشخصات فنی پروژه"),
        ("brand_approval", "تایید تامین کننده / برند"),
        ("schedule", "برنامه زمان بندی مصرف"),
        ("lab_records", "سوابق آزمایشگاهی"),
    ]
    item_rows = "\n".join(
        f"""
        <tr>
          <td class="num">{index + 1}</td>
          <td class="code">{html_escape(str(item.get('material_code') or ''))}</td>
          <td class="desc">{html_escape(str(item.get('standard_description') or item.get('material_code') or ''))}</td>
          <td class="desc">{html_escape(str(item.get('technical_specs') or ''))}</td>
          <td class="unit">{html_escape(str(item.get('unit') or ''))}</td>
          <td class="num">{html_escape(str(item.get('requested_quantity') or ''))}</td>
          <td class="num">{html_escape(str(item.get('approved_quantity') or ''))}</td>
          <td class="num">{html_escape(str(item.get('received_quantity') or ''))}</td>
          <td class="num">{html_escape(str(item.get('receipt_delta_quantity') if item.get('receipt_delta_quantity') is not None else ''))}</td>
          <td class="date">{html_escape(_format_jalali_date(item.get('need_by_date')))}</td>
          <td class="loc">{html_escape(" / ".join(part for part in [str(item.get('usage_block') or '').strip(), str(item.get('work_package') or '').strip()] if part))}</td>
          <td>{html_escape(str(item.get('review_result_label') or item.get('review_note') or item.get('received_note') or ''))}</td>
        </tr>
        """
        for index, item in enumerate(items)
    ) or '<tr><td colspan="12">ردیفی ثبت نشده است.</td></tr>'
    check_html = "\n".join(
        f'<div class="check"><span class="box {"on" if code in checks else ""}"></span>{html_escape(label)}</div>'
        for code, label in check_labels
    )
    title = "فرم درخواست مصالح پیمانکار"
    request_no = str(payload.get("request_no") or "")
    request_date_text = _format_jalali_date(payload.get("request_date"))
    status_text = str(payload.get("status_label") or "")
    project_code = str(payload.get("project_code") or "")
    request_kind_text = str(payload.get("request_kind_label") or "")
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
    .meta-row {{ display:grid; grid-template-columns:18mm 1fr; gap:4px; margin:2px 0; }}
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
    .items-table .col-row {{ width:4%; }}
    .items-table .col-code {{ width:8%; }}
    .items-table .col-name {{ width:18%; }}
    .items-table .col-spec {{ width:20%; }}
    .items-table .col-unit {{ width:5%; }}
    .items-table .col-requested {{ width:7%; }}
    .items-table .col-approved {{ width:7%; }}
    .items-table .col-received {{ width:7%; }}
    .items-table .col-delta {{ width:6%; }}
    .items-table .col-date {{ width:8%; }}
    .items-table .col-location {{ width:7%; }}
    .items-table .col-review {{ width:9%; }}
    .checks {{ display:grid; grid-template-columns:repeat(4,1fr); }}
    .check {{ padding:5px 7px; border-left:1px solid #D0D5DD; border-bottom:1px solid #D0D5DD; }}
    .box {{ display:inline-block; width:10px; height:10px; border:1.5px solid #475467; margin-left:5px; vertical-align:-1px; }}
    .box.on {{ background:#163B6D; }}
    .decision {{ display:grid; grid-template-columns:1fr 1fr 1fr; gap:6px; padding:7px; background:#F8FAFC; }}
    .card {{ border:1px solid #D0D5DD; border-radius:8px; background:white; padding:6px; min-height:24mm; }}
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
  <strong>{html_escape(request_no)}</strong>
  <span>پروژه: {html_escape(project_code)} | تاریخ: {html_escape(request_date_text)} | وضعیت: {html_escape(status_text)}</span>
</div>
<div class="print-running-footer">
  <span>{html_escape(request_kind_text)} - {html_escape(request_no)}</span>
  <span>صفحه <span class="print-page-number"></span></span>
</div>
<main class="page"><div class="frame">
  <header class="header">
    <div class="logo">لوگوی پروژه</div>
    <div class="title"><h1>{html_escape(title)}</h1><div class="sub">Contractor Material Request</div></div>
    <div class="meta">
      <div class="meta-row"><span class="label">شماره فرم</span><span class="value">{html_escape(request_no)}</span></div>
      <div class="meta-row"><span class="label">تاریخ</span><span class="value">{html_escape(request_date_text)}</span></div>
      <div class="meta-row"><span class="label">وضعیت</span><span class="value">{html_escape(status_text)}</span></div>
    </div>
  </header>
  <section class="section"><div class="section-title">اطلاعات اصلی درخواست</div><div class="grid">
    <div class="field"><span class="label">نوع درخواست</span><div>{html_escape(str(payload.get('request_kind_label') or ''))}</div></div>
    <div class="field"><span class="label">پروژه</span><div>{html_escape(str(payload.get('project_code') or ''))}</div></div>
    <div class="field"><span class="label">پیمانکار</span><div>{html_escape(str(payload.get('organization_name') or ''))}</div></div>
    <div class="field"><span class="label">شماره قرارداد</span><div>{html_escape(str(payload.get('contract_number') or ''))}</div></div>
    <div class="field"><span class="label">تاییدکننده</span><div>{html_escape(str(payload.get('approver_org_name') or ''))}</div></div>
    <div class="field"><span class="label">نتیجه بررسی</span><div>{html_escape(str(payload.get('review_result_label') or ''))}</div></div>
    <div class="field"><span class="label">اولویت</span><div>{html_escape(PRIORITY_LABELS.get(_upper(payload.get('priority')), str(payload.get('priority') or '')))}</div></div>
  </div></section>
  <section class="section items-section"><div class="section-title">فهرست مصالح درخواستی</div>
    <table class="items-table">
      <colgroup>
        <col class="col-row"><col class="col-code"><col class="col-name"><col class="col-spec"><col class="col-unit"><col class="col-requested">
        <col class="col-approved"><col class="col-received"><col class="col-delta"><col class="col-date"><col class="col-location"><col class="col-review">
      </colgroup>
      <thead><tr><th>ردیف</th><th>کد مصالح</th><th>نام مصالح</th><th>مشخصات</th><th>واحد</th><th>مقدار درخواستی</th><th>مقدار تایید شده</th><th>مقدار دریافتی</th><th>اختلاف</th><th>تاریخ نیاز</th><th>بلوک / طبقه مصرف</th><th>نظر ردیف</th></tr></thead><tbody>{item_rows}</tbody></table>
  </section>
  <section class="section"><div class="section-title">مدارک و کنترل های پیوست</div><div class="checks">{check_html}</div></section>
  <section class="section"><div class="section-title">نتیجه بررسی و توضیحات</div><div class="decision">
    <div class="card"><b>نتیجه کلی بررسی</b><br>{html_escape(str(payload.get('review_result_label') or ''))}</div>
    <div class="card"><b>توضیحات کلی ناظر</b><br>{html_escape(str(payload.get('reviewer_note') or ''))}</div>
    <div class="card"><b>توضیحات پیمانکار</b><br>{html_escape(str(payload.get('contractor_note') or ''))}</div>
  </div></section>
  <div class="inventory-note"><b>یادآوری کنترل موجودی:</b> قبل از اقدام برای خرید اقلام فوق، موجودی انبار و اقلام قابل تخصیص پروژه باید بررسی شود و فقط در صورت نبود موجودی قابل تخصیص، فرآیند تامین/خرید ادامه یابد.</div>
  <section class="section signature-section"><div class="section-title">گردش امضا و تایید</div><div class="signatures">
    <div class="sig"><div class="sig-title">پیمانکار</div><div class="sig-date">تاریخ:</div><div class="sig-line">مهر / امضا</div></div>
    <div class="sig"><div class="sig-title">مشاور</div><div class="sig-date">تاریخ:</div><div class="sig-line">مهر / امضا</div></div>
    <div class="sig"><div class="sig-title">کارفرما</div><div class="sig-date">تاریخ:</div><div class="sig-line">مهر / امضا</div></div>
  </div></section>
</div></main>
</body></html>"""


@router.get("/catalog")
def catalog(
    module_key: str = Query(default="contractor"),
    project_code: Optional[str] = Query(default=None),
    organization_id: Optional[int] = Query(default=None, ge=1),
    organization_contract_id: Optional[int] = Query(default=None, ge=1),
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("material_requests:read")),
):
    module = _norm(module_key).lower() or "contractor"
    if module not in {"contractor", "consultant"}:
        raise HTTPException(status_code=400, detail="Invalid module_key.")
    category = _category(user)
    if not _is_admin(user):
        if module == "contractor" and category != OrganizationType.CONTRACTOR.value:
            raise HTTPException(status_code=403, detail="Contractor module access denied.")
        if module == "consultant" and category != OrganizationType.CONSULTANT.value:
            raise HTTPException(status_code=403, detail="Consultant module access denied.")

    project_query = apply_scope_query_filters(db.query(Project), db, user, project_column=Project.code)
    projects = project_query.order_by(Project.code.asc()).limit(500).all()
    discipline_query = apply_scope_query_filters(db.query(Discipline), db, user, discipline_column=Discipline.code)
    disciplines = discipline_query.order_by(Discipline.code.asc()).limit(500).all()

    org_query = db.query(Organization).filter(Organization.is_active.is_(True))
    if module == "contractor" and not _is_admin(user):
        org_query = org_query.filter(Organization.id == int(getattr(user, "organization_id", 0) or 0))
    elif module == "consultant" and not _is_admin(user):
        org_query = org_query.filter(Organization.id == int(getattr(user, "organization_id", 0) or 0))
    organizations = org_query.order_by(Organization.org_type.asc(), Organization.name.asc()).limit(500).all()
    organization_ids = [int(row.id) for row in organizations if int(row.id or 0) > 0]

    contract_query = db.query(OrganizationContract).options(joinedload(OrganizationContract.block))
    if organization_id:
        contract_query = contract_query.filter(OrganizationContract.organization_id == int(organization_id))
    elif organization_ids:
        contract_query = contract_query.filter(OrganizationContract.organization_id.in_(organization_ids))
    contracts = contract_query.order_by(OrganizationContract.organization_id.asc(), OrganizationContract.sort_order.asc(), OrganizationContract.id.asc()).limit(1000).all()

    block_query = apply_scope_query_filters(db.query(Block), db, user, project_column=Block.project_code)
    block_query = block_query.filter(Block.is_active.is_(True))
    if project_code:
        block_query = block_query.filter(Block.project_code == _upper(project_code))
    blocks = (
        block_query
        .order_by(Block.project_code.asc(), Block.sort_order.asc(), Block.code.asc())
        .limit(2000)
        .all()
    )

    location_query = apply_scope_query_filters(
        db.query(SiteLogLocationCatalog),
        db,
        user,
        project_column=SiteLogLocationCatalog.project_code,
    )
    location_query = location_query.filter(SiteLogLocationCatalog.is_active.is_(True))
    if project_code:
        location_query = location_query.filter(SiteLogLocationCatalog.project_code == _upper(project_code))
    locations = (
        location_query
        .order_by(
            SiteLogLocationCatalog.project_code.asc(),
            SiteLogLocationCatalog.sort_order.asc(),
            SiteLogLocationCatalog.code.asc(),
        )
        .limit(2000)
        .all()
    )

    floors = _material_request_floor_options(db, user, project_code=project_code)

    material_columns = _table_columns(db, "site_log_material_catalog")
    material_rows: list[dict[str, Any]] = []
    if material_columns:
        material_column_map = {
            "id": SiteLogMaterialCatalog.id,
            "code": SiteLogMaterialCatalog.code,
            "label": SiteLogMaterialCatalog.label,
            "category": SiteLogMaterialCatalog.category,
            "main_group": SiteLogMaterialCatalog.main_group,
            "subgroup": SiteLogMaterialCatalog.subgroup,
            "unit": SiteLogMaterialCatalog.unit,
            "sort_order": SiteLogMaterialCatalog.sort_order,
            "is_active": SiteLogMaterialCatalog.is_active,
        }
        selected_columns = [
            column.label(name)
            for name, column in material_column_map.items()
            if name in material_columns and name != "is_active"
        ]
        if selected_columns:
            material_query = db.query(*selected_columns)
            if "is_active" in material_columns:
                material_query = material_query.filter(SiteLogMaterialCatalog.is_active.is_(True))
            if "sort_order" in material_columns:
                material_query = material_query.order_by(SiteLogMaterialCatalog.sort_order.asc())
            if "code" in material_columns:
                material_query = material_query.order_by(SiteLogMaterialCatalog.code.asc())
            material_rows = [dict(row._mapping) for row in material_query.all()]
    contractor_org_id = organization_id or (int(getattr(user, "organization_id", 0) or 0) if module == "contractor" else None)
    routes = _site_log_approval_routes(
        db,
        contractor_org_id=contractor_org_id,
        project_code=project_code,
        organization_contract_id=organization_contract_id,
    )
    review_rows_by_code = _material_review_result_rows_by_code(db)
    return {
        "ok": True,
        "module_key": module,
        "request_kinds": [{"code": key, "label": REQUEST_KIND_LABELS[key]} for key in sorted(REQUEST_KINDS)],
        "statuses": [
            {"code": key, "label": STATUS_LABELS[key]}
            for key in ["DRAFT", "SUBMITTED", "RETURNED", "RESPONDED", "RECEIPT_SUBMITTED", "RECEIPT_RETURNED", "RECEIPT_CONFIRMED"]
        ],
        "review_results": [
            {
                "code": row.code,
                "label": REVIEW_RESULT_LABELS.get(code) or row.label or code,
                "sort_order": row.sort_order,
            }
            for code in MATERIAL_REVIEW_RESULT_CODES
            if (row := review_rows_by_code.get(code)) is not None
        ],
        "review_results_missing": [code for code in MATERIAL_REVIEW_RESULT_CODES if code not in review_rows_by_code],
        "projects": [{"code": row.code, "name": row.name_p or row.name_e or row.code} for row in projects],
        "disciplines": [{"code": row.code, "name": row.name_p or row.name_e or row.code} for row in disciplines],
        "organizations": [{"id": row.id, "code": row.code, "name": row.name, "org_type": row.org_type} for row in organizations],
        "contracts": [
            {
                "id": row.id,
                "organization_id": row.organization_id,
                "contract_number": row.contract_number,
                "subject": row.subject,
                "block": _contract_block_label(getattr(row, "block", None)),
            }
            for row in contracts
        ],
        "blocks": [
            {
                "project_code": row.project_code,
                "code": row.code,
                "label": " - ".join(part for part in [_norm(row.code), _norm(row.name_p) or _norm(row.name_e)] if part) or row.code,
            }
            for row in blocks
        ],
        "locations": [
            {
                "project_code": row.project_code,
                "code": row.code,
                "label": row.label,
            }
            for row in locations
        ],
        "floors": floors,
        "material_catalog": [
            {
                "id": row.get("id"),
                "code": row.get("code"),
                "label": row.get("label"),
                "category": row.get("category"),
                "main_group": row.get("main_group"),
                "subgroup": row.get("subgroup"),
                "unit": row.get("unit"),
            }
            for row in material_rows
        ],
        "approver_organizations": [
            {
                "route_id": route.id,
                "organization_id": route.approver_org_id,
                "approver_org_id": route.approver_org_id,
                "name": route.approver_org.name if route.approver_org else None,
                "code": route.approver_org.code if route.approver_org else None,
                "org_type": route.approver_org.org_type if route.approver_org else None,
            }
            for route in routes
        ],
        "approval_routes_missing": bool(module == "contractor" and contractor_org_id and not routes),
    }


@router.get("/list")
def list_requests(
    module_key: str = Query(default="contractor"),
    status_code: Optional[str] = Query(default=None),
    request_kind: Optional[str] = Query(default=None),
    project_code: Optional[str] = Query(default=None),
    organization_id: Optional[int] = Query(default=None, ge=1),
    organization_contract_id: Optional[int] = Query(default=None, ge=1),
    recipient_org_id: Optional[int] = Query(default=None, ge=1),
    q: Optional[str] = Query(default=None),
    date_from: Optional[datetime] = Query(default=None),
    date_to: Optional[datetime] = Query(default=None),
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("material_requests:read")),
):
    module = _norm(module_key).lower() or "contractor"
    query = db.query(MaterialRequest)
    query = apply_scope_query_filters(query, db, user, project_column=MaterialRequest.project_code)
    if not resolve_effective_access(user).full_access:
        filters = get_user_scope_filters(db, user)
        if filters["disciplines_restricted"]:
            query = query.filter(
                or_(
                    MaterialRequest.discipline_code.is_(None),
                    MaterialRequest.discipline_code.in_(filters["disciplines"]),
                )
            )
    if not _is_admin(user):
        category = _category(user)
        user_org_id = int(getattr(user, "organization_id", 0) or 0)
        if module == "contractor":
            if category != OrganizationType.CONTRACTOR.value:
                raise HTTPException(status_code=403, detail="Contractor module access denied.")
            query = query.filter(MaterialRequest.organization_id == user_org_id)
        elif module == "consultant":
            if category != OrganizationType.CONSULTANT.value:
                raise HTTPException(status_code=403, detail="Consultant module access denied.")
            query = query.filter(MaterialRequest.approver_org_id == user_org_id)
        else:
            raise HTTPException(status_code=400, detail="Invalid module_key.")
    if status_code:
        query = query.filter(MaterialRequest.status_code == _upper(status_code))
    if request_kind:
        query = query.filter(MaterialRequest.request_kind == _normalize_request_kind(request_kind))
    if project_code:
        query = query.filter(MaterialRequest.project_code == _upper(project_code))
    if organization_id:
        query = query.filter(MaterialRequest.organization_id == int(organization_id))
    if organization_contract_id:
        query = query.filter(MaterialRequest.organization_contract_id == int(organization_contract_id))
    if recipient_org_id:
        query = query.filter(MaterialRequest.recipient_org_id == int(recipient_org_id))
    if date_from:
        query = query.filter(MaterialRequest.request_date >= date_from)
    if date_to:
        query = query.filter(MaterialRequest.request_date <= date_to)
    search = _norm(q)
    if search:
        pattern = f"%{search}%"
        query = query.filter(
            or_(
                MaterialRequest.request_no.ilike(pattern),
                MaterialRequest.contractor_note.ilike(pattern),
                MaterialRequest.reviewer_note.ilike(pattern),
                MaterialRequest.warehouse_name.ilike(pattern),
                MaterialRequest.site_block.ilike(pattern),
                MaterialRequest.items.any(
                    or_(
                        MaterialRequestItem.material_code.ilike(pattern),
                        MaterialRequestItem.standard_description.ilike(pattern),
                        MaterialRequestItem.technical_specs.ilike(pattern),
                        MaterialRequestItem.usage_block.ilike(pattern),
                        MaterialRequestItem.usage_location.ilike(pattern),
                        MaterialRequestItem.work_package.ilike(pattern),
                    )
                ),
            )
        )
    total = query.with_entities(func.count(MaterialRequest.id)).scalar() or 0
    rows = (
        query.options(
            joinedload(MaterialRequest.organization),
            joinedload(MaterialRequest.approver_org),
            joinedload(MaterialRequest.recipient_org),
            joinedload(MaterialRequest.items),
            joinedload(MaterialRequest.attachments),
        )
        .order_by(MaterialRequest.updated_at.desc(), MaterialRequest.id.desc())
        .offset(skip)
        .limit(limit)
        .all()
    )
    return {"ok": True, "data": [_serialize(row) for row in rows], "total": int(total)}


@router.get("/list-items")
def list_request_items(
    module_key: str = Query(default="contractor"),
    status_code: Optional[str] = Query(default=None),
    request_kind: Optional[str] = Query(default=None),
    project_code: Optional[str] = Query(default=None),
    organization_id: Optional[int] = Query(default=None, ge=1),
    organization_contract_id: Optional[int] = Query(default=None, ge=1),
    recipient_org_id: Optional[int] = Query(default=None, ge=1),
    q: Optional[str] = Query(default=None),
    date_from: Optional[datetime] = Query(default=None),
    date_to: Optional[datetime] = Query(default=None),
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("material_requests:read")),
):
    module = _norm(module_key).lower() or "contractor"
    query = db.query(MaterialRequestItem).join(MaterialRequest, MaterialRequest.id == MaterialRequestItem.request_id)
    query = apply_scope_query_filters(query, db, user, project_column=MaterialRequest.project_code)
    if not resolve_effective_access(user).full_access:
        filters = get_user_scope_filters(db, user)
        if filters["disciplines_restricted"]:
            query = query.filter(
                or_(
                    MaterialRequest.discipline_code.is_(None),
                    MaterialRequest.discipline_code.in_(filters["disciplines"]),
                )
            )
    if not _is_admin(user):
        category = _category(user)
        user_org_id = int(getattr(user, "organization_id", 0) or 0)
        if module == "contractor":
            if category != OrganizationType.CONTRACTOR.value:
                raise HTTPException(status_code=403, detail="Contractor module access denied.")
            query = query.filter(MaterialRequest.organization_id == user_org_id)
        elif module == "consultant":
            if category != OrganizationType.CONSULTANT.value:
                raise HTTPException(status_code=403, detail="Consultant module access denied.")
            query = query.filter(MaterialRequest.approver_org_id == user_org_id)
        else:
            raise HTTPException(status_code=400, detail="Invalid module_key.")
    if status_code:
        query = query.filter(MaterialRequest.status_code == _upper(status_code))
    if request_kind:
        query = query.filter(MaterialRequest.request_kind == _normalize_request_kind(request_kind))
    if project_code:
        query = query.filter(MaterialRequest.project_code == _upper(project_code))
    if organization_id:
        query = query.filter(MaterialRequest.organization_id == int(organization_id))
    if organization_contract_id:
        query = query.filter(MaterialRequest.organization_contract_id == int(organization_contract_id))
    if recipient_org_id:
        query = query.filter(MaterialRequest.recipient_org_id == int(recipient_org_id))
    if date_from:
        query = query.filter(MaterialRequest.request_date >= date_from)
    if date_to:
        query = query.filter(MaterialRequest.request_date <= date_to)
    search = _norm(q)
    if search:
        pattern = f"%{search}%"
        query = query.filter(
            or_(
                MaterialRequest.request_no.ilike(pattern),
                MaterialRequest.contractor_note.ilike(pattern),
                MaterialRequest.reviewer_note.ilike(pattern),
                MaterialRequest.warehouse_name.ilike(pattern),
                MaterialRequest.site_block.ilike(pattern),
                MaterialRequestItem.material_code.ilike(pattern),
                MaterialRequestItem.category.ilike(pattern),
                MaterialRequestItem.main_group.ilike(pattern),
                MaterialRequestItem.subgroup.ilike(pattern),
                MaterialRequestItem.standard_description.ilike(pattern),
                MaterialRequestItem.technical_specs.ilike(pattern),
                MaterialRequestItem.unit.ilike(pattern),
                MaterialRequestItem.usage_block.ilike(pattern),
                MaterialRequestItem.usage_location.ilike(pattern),
                MaterialRequestItem.work_package.ilike(pattern),
            )
        )
    total = query.with_entities(func.count(MaterialRequestItem.id)).scalar() or 0
    rows = (
        query.options(
            joinedload(MaterialRequestItem.request).joinedload(MaterialRequest.organization),
            joinedload(MaterialRequestItem.request).joinedload(MaterialRequest.approver_org),
            joinedload(MaterialRequestItem.request).joinedload(MaterialRequest.recipient_org),
            joinedload(MaterialRequestItem.request).joinedload(MaterialRequest.receipt_submitted_by),
            joinedload(MaterialRequestItem.request).joinedload(MaterialRequest.receipt_confirmed_by),
            joinedload(MaterialRequestItem.request).joinedload(MaterialRequest.attachments),
        )
        .order_by(
            func.upper(func.coalesce(MaterialRequestItem.material_code, "")).asc(),
            func.upper(func.coalesce(MaterialRequestItem.standard_description, "")).asc(),
            MaterialRequest.request_date.desc(),
            MaterialRequest.request_no.desc(),
            MaterialRequestItem.sort_order.asc(),
            MaterialRequestItem.id.asc(),
        )
        .offset(skip)
        .limit(limit)
        .all()
    )
    return {"ok": True, "data": [_serialize_item_report(row) for row in rows], "total": int(total)}


@router.get("/reports/items.csv")
def report_request_items_csv(
    module_key: str = Query(default="contractor"),
    status_code: Optional[str] = Query(default=None),
    request_kind: Optional[str] = Query(default=None),
    project_code: Optional[str] = Query(default=None),
    organization_id: Optional[int] = Query(default=None, ge=1),
    organization_contract_id: Optional[int] = Query(default=None, ge=1),
    recipient_org_id: Optional[int] = Query(default=None, ge=1),
    q: Optional[str] = Query(default=None),
    search: Optional[str] = Query(default=None),
    date_from: Optional[datetime] = Query(default=None),
    date_to: Optional[datetime] = Query(default=None),
    limit: int = Query(default=5000, ge=1, le=5000),
    db: Session = Depends(get_db),
    principal: User | PowerBiReportAccess = Depends(_material_requests_csv_report_reader),
):
    module = _norm(module_key).lower() or "contractor"
    query = db.query(MaterialRequestItem).join(MaterialRequest, MaterialRequest.id == MaterialRequestItem.request_id)

    if isinstance(principal, PowerBiReportAccess):
        requested_project = _upper(project_code)
        allowed_projects = [str(item or "").strip().upper() for item in principal.allowed_project_codes or []]
        if allowed_projects:
            if requested_project and requested_project not in allowed_projects:
                query = query.filter(MaterialRequest.project_code == "__POWERBI_DENIED_PROJECT__")
            else:
                query = query.filter(MaterialRequest.project_code.in_(allowed_projects))
        elif requested_project:
            query = query.filter(MaterialRequest.project_code == requested_project)
    else:
        user = principal
        query = apply_scope_query_filters(query, db, user, project_column=MaterialRequest.project_code)
        if not resolve_effective_access(user).full_access:
            filters = get_user_scope_filters(db, user)
            if filters["disciplines_restricted"]:
                query = query.filter(
                    or_(
                        MaterialRequest.discipline_code.is_(None),
                        MaterialRequest.discipline_code.in_(filters["disciplines"]),
                    )
                )
        if not _is_admin(user):
            category = _category(user)
            user_org_id = int(getattr(user, "organization_id", 0) or 0)
            if module == "contractor":
                if category != OrganizationType.CONTRACTOR.value:
                    raise HTTPException(status_code=403, detail="Contractor module access denied.")
                query = query.filter(MaterialRequest.organization_id == user_org_id)
            elif module == "consultant":
                if category != OrganizationType.CONSULTANT.value:
                    raise HTTPException(status_code=403, detail="Consultant module access denied.")
                query = query.filter(MaterialRequest.approver_org_id == user_org_id)
            else:
                raise HTTPException(status_code=400, detail="Invalid module_key.")

    if status_code:
        query = query.filter(MaterialRequest.status_code == _upper(status_code))
    if request_kind:
        query = query.filter(MaterialRequest.request_kind == _normalize_request_kind(request_kind))
    if project_code and not isinstance(principal, PowerBiReportAccess):
        query = query.filter(MaterialRequest.project_code == _upper(project_code))
    if organization_id:
        query = query.filter(MaterialRequest.organization_id == int(organization_id))
    if organization_contract_id:
        query = query.filter(MaterialRequest.organization_contract_id == int(organization_contract_id))
    if recipient_org_id:
        query = query.filter(MaterialRequest.recipient_org_id == int(recipient_org_id))
    if date_from:
        query = query.filter(MaterialRequest.request_date >= date_from)
    if date_to:
        query = query.filter(MaterialRequest.request_date <= date_to)

    search_value = _norm(search or q)
    if search_value:
        pattern = f"%{search_value}%"
        query = query.filter(
            or_(
                MaterialRequest.request_no.ilike(pattern),
                MaterialRequest.contractor_note.ilike(pattern),
                MaterialRequest.reviewer_note.ilike(pattern),
                MaterialRequest.warehouse_name.ilike(pattern),
                MaterialRequest.site_block.ilike(pattern),
                MaterialRequestItem.material_code.ilike(pattern),
                MaterialRequestItem.category.ilike(pattern),
                MaterialRequestItem.main_group.ilike(pattern),
                MaterialRequestItem.subgroup.ilike(pattern),
                MaterialRequestItem.standard_description.ilike(pattern),
                MaterialRequestItem.technical_specs.ilike(pattern),
                MaterialRequestItem.unit.ilike(pattern),
                MaterialRequestItem.usage_block.ilike(pattern),
                MaterialRequestItem.usage_location.ilike(pattern),
                MaterialRequestItem.work_package.ilike(pattern),
            )
        )

    rows = (
        query.options(
            joinedload(MaterialRequestItem.request).joinedload(MaterialRequest.organization),
            joinedload(MaterialRequestItem.request).joinedload(MaterialRequest.approver_org),
            joinedload(MaterialRequestItem.request).joinedload(MaterialRequest.recipient_org),
            joinedload(MaterialRequestItem.request).joinedload(MaterialRequest.receipt_submitted_by),
            joinedload(MaterialRequestItem.request).joinedload(MaterialRequest.receipt_confirmed_by),
            joinedload(MaterialRequestItem.request).joinedload(MaterialRequest.attachments),
        )
        .order_by(
            func.upper(func.coalesce(MaterialRequestItem.material_code, "")).asc(),
            func.upper(func.coalesce(MaterialRequestItem.standard_description, "")).asc(),
            MaterialRequest.request_date.desc(),
            MaterialRequest.request_no.desc(),
            MaterialRequestItem.sort_order.asc(),
            MaterialRequestItem.id.asc(),
        )
        .limit(limit)
        .all()
    )
    filename = f"material_requests_report_{datetime.utcnow().strftime('%Y%m%d_%H%M%S')}.csv"
    return dict_rows_csv_response([_serialize_item_report(row) for row in rows], filename=filename)


BALANCE_REQUEST_STATUSES = {"SUBMITTED", "RESPONDED", "RECEIPT_SUBMITTED", "RECEIPT_RETURNED", "RECEIPT_CONFIRMED"}


def _balance_number(value: Any) -> float:
    try:
        number = float(value or 0)
    except Exception:
        return 0.0
    return round(number, 6)


def _balance_group_key(
    *,
    project_code: Any,
    material_code: Any,
    title: Any,
    unit: Any,
    block: Any,
    floor: Any,
) -> tuple[str, str, str, str, str]:
    material_key = _upper(material_code) or _norm(title).casefold()
    return (
        _upper(project_code),
        material_key,
        _norm(unit).casefold(),
        _norm(block).casefold(),
        _norm(floor).casefold(),
    )


def _material_balance_request_query(
    db: Session,
    user: User,
    *,
    module_key: str,
    status_code: str | None,
    project_code: str | None,
    organization_id: int | None,
    q: str | None,
    date_from: datetime | None,
    date_to: datetime | None,
):
    module = _norm(module_key).lower() or "contractor"
    query = db.query(MaterialRequestItem).join(MaterialRequest, MaterialRequest.id == MaterialRequestItem.request_id)
    query = apply_scope_query_filters(query, db, user, project_column=MaterialRequest.project_code)
    if not resolve_effective_access(user).full_access:
        filters = get_user_scope_filters(db, user)
        if filters["disciplines_restricted"]:
            query = query.filter(
                or_(
                    MaterialRequest.discipline_code.is_(None),
                    MaterialRequest.discipline_code.in_(filters["disciplines"]),
                )
            )
    if not _is_admin(user):
        category = _category(user)
        user_org_id = int(getattr(user, "organization_id", 0) or 0)
        if module == "contractor":
            if category != OrganizationType.CONTRACTOR.value:
                raise HTTPException(status_code=403, detail="Contractor module access denied.")
            query = query.filter(MaterialRequest.organization_id == user_org_id)
        elif module == "consultant":
            if category != OrganizationType.CONSULTANT.value:
                raise HTTPException(status_code=403, detail="Consultant module access denied.")
            query = query.filter(MaterialRequest.approver_org_id == user_org_id)
        else:
            raise HTTPException(status_code=400, detail="Invalid module_key.")
    query = query.filter(MaterialRequest.request_kind == "ISSUE_TO_CONTRACTOR")
    if status_code:
        query = query.filter(MaterialRequest.status_code == _upper(status_code))
    else:
        query = query.filter(MaterialRequest.status_code.in_(sorted(BALANCE_REQUEST_STATUSES)))
    if project_code:
        query = query.filter(MaterialRequest.project_code == _upper(project_code))
    if organization_id:
        query = query.filter(MaterialRequest.organization_id == int(organization_id))
    if date_from:
        query = query.filter(MaterialRequest.request_date >= date_from)
    if date_to:
        query = query.filter(MaterialRequest.request_date <= date_to)
    search = _norm(q)
    if search:
        pattern = f"%{search}%"
        query = query.filter(
            or_(
                MaterialRequest.request_no.ilike(pattern),
                MaterialRequest.contractor_note.ilike(pattern),
                MaterialRequest.reviewer_note.ilike(pattern),
                MaterialRequestItem.material_code.ilike(pattern),
                MaterialRequestItem.category.ilike(pattern),
                MaterialRequestItem.main_group.ilike(pattern),
                MaterialRequestItem.standard_description.ilike(pattern),
                MaterialRequestItem.technical_specs.ilike(pattern),
                MaterialRequestItem.usage_block.ilike(pattern),
                MaterialRequestItem.usage_location.ilike(pattern),
                MaterialRequestItem.work_package.ilike(pattern),
            )
        )
    return query.options(
        joinedload(MaterialRequestItem.request).joinedload(MaterialRequest.organization),
        joinedload(MaterialRequestItem.request).joinedload(MaterialRequest.approver_org),
    )


def _material_balance_consumption_query(
    db: Session,
    user: User,
    *,
    project_code: str | None,
    organization_id: int | None,
    q: str | None,
    date_from: datetime | None,
    date_to: datetime | None,
):
    query = db.query(SiteLogMaterialRow, SiteLog).join(SiteLog, SiteLog.id == SiteLogMaterialRow.site_log_id)
    query = apply_scope_query_filters(query, db, user, project_column=SiteLog.project_code, discipline_column=None)
    if not _is_admin(user) and _category(user) == OrganizationType.CONTRACTOR.value:
        user_org_id = int(getattr(user, "organization_id", 0) or 0)
        query = query.filter(SiteLog.organization_id == user_org_id)
    if project_code:
        query = query.filter(SiteLog.project_code == _upper(project_code))
    if organization_id:
        query = query.filter(SiteLog.organization_id == int(organization_id))
    if date_from:
        query = query.filter(SiteLog.log_date >= date_from)
    if date_to:
        query = query.filter(SiteLog.log_date <= date_to)
    search = _norm(q)
    if search:
        pattern = f"%{search}%"
        query = query.filter(
            or_(
                SiteLog.log_no.ilike(pattern),
                SiteLog.project_code.ilike(pattern),
                SiteLog.contract_number.ilike(pattern),
                SiteLog.contract_subject.ilike(pattern),
                SiteLogMaterialRow.material_code.ilike(pattern),
                SiteLogMaterialRow.title.ilike(pattern),
                SiteLogMaterialRow.consumption_block.ilike(pattern),
                SiteLogMaterialRow.consumption_location.ilike(pattern),
                SiteLogMaterialRow.consumption_floor.ilike(pattern),
                SiteLogMaterialRow.unit.ilike(pattern),
                SiteLogMaterialRow.note.ilike(pattern),
            )
        )
    return query


def _material_balance_report_rows(
    db: Session,
    user: User,
    *,
    module_key: str,
    status_code: str | None,
    project_code: str | None,
    organization_id: int | None,
    q: str | None,
    date_from: datetime | None,
    date_to: datetime | None,
    skip: int,
    limit: int,
) -> tuple[list[dict[str, Any]], int]:
    groups: dict[tuple[str, str, str, str, str], dict[str, Any]] = {}

    for item in _material_balance_request_query(
        db,
        user,
        module_key=module_key,
        status_code=status_code,
        project_code=project_code,
        organization_id=organization_id,
        q=q,
        date_from=date_from,
        date_to=date_to,
    ).all():
        request = item.request
        key = _balance_group_key(
            project_code=request.project_code if request else None,
            material_code=item.material_code,
            title=_material_item_title(item),
            unit=item.unit,
            block=item.usage_block,
            floor=item.work_package,
        )
        group = groups.setdefault(
            key,
            {
                "project_code": request.project_code if request else None,
                "material_code": _upper(item.material_code) or item.material_code,
                "material_title": _material_item_title(item),
                "category": item.category,
                "main_group": item.main_group,
                "technical_specs": item.technical_specs,
                "unit": item.unit,
                "usage_block": item.usage_block,
                "work_package": item.work_package,
                "requested_quantity_total": 0.0,
                "approved_quantity_total": 0.0,
                "consumed_quantity_total": 0.0,
                "incoming_quantity_total": 0.0,
                "request_item_count": 0,
                "site_log_row_count": 0,
                "request_numbers": [],
                "site_log_numbers": [],
                "organization_names": [],
                "approver_org_names": [],
            },
        )
        requested = _balance_number(item.requested_quantity)
        approved = _balance_number(item.approved_quantity)
        group["requested_quantity_total"] += requested
        group["approved_quantity_total"] += approved
        group["request_item_count"] += 1
        if request and request.request_no and request.request_no not in group["request_numbers"]:
            group["request_numbers"].append(request.request_no)
        org_name = request.organization.name if request and request.organization else None
        if org_name and org_name not in group["organization_names"]:
            group["organization_names"].append(org_name)
        approver_name = request.approver_org.name if request and request.approver_org else None
        if approver_name and approver_name not in group["approver_org_names"]:
            group["approver_org_names"].append(approver_name)

    for material_row, log in _material_balance_consumption_query(
        db,
        user,
        project_code=project_code,
        organization_id=organization_id,
        q=q,
        date_from=date_from,
        date_to=date_to,
    ).all():
        key = _balance_group_key(
            project_code=log.project_code if log else None,
            material_code=material_row.material_code,
            title=material_row.title,
            unit=material_row.unit,
            block=material_row.consumption_block,
            floor=material_row.consumption_floor,
        )
        group = groups.setdefault(
            key,
            {
                "project_code": log.project_code if log else None,
                "material_code": _upper(material_row.material_code) or material_row.material_code,
                "material_title": _norm(material_row.title) or _norm(material_row.material_code) or "مصالح",
                "category": None,
                "main_group": None,
                "technical_specs": material_row.title,
                "unit": material_row.unit,
                "usage_block": material_row.consumption_block,
                "work_package": material_row.consumption_floor,
                "requested_quantity_total": 0.0,
                "approved_quantity_total": 0.0,
                "consumed_quantity_total": 0.0,
                "incoming_quantity_total": 0.0,
                "request_item_count": 0,
                "site_log_row_count": 0,
                "request_numbers": [],
                "site_log_numbers": [],
                "organization_names": [],
                "approver_org_names": [],
            },
        )
        if not group.get("material_title") or group.get("material_title") == group.get("material_code"):
            group["material_title"] = _norm(material_row.title) or group.get("material_title")
        group["consumed_quantity_total"] += _balance_number(material_row.consumed_quantity)
        group["incoming_quantity_total"] += _balance_number(material_row.incoming_quantity)
        group["site_log_row_count"] += 1
        if log and log.log_no and log.log_no not in group["site_log_numbers"]:
            group["site_log_numbers"].append(log.log_no)

    rows: list[dict[str, Any]] = []
    for group in groups.values():
        requested = _balance_number(group.get("requested_quantity_total"))
        approved = _balance_number(group.get("approved_quantity_total"))
        consumed = _balance_number(group.get("consumed_quantity_total"))
        requested_delta = _balance_number(requested - consumed)
        approved_delta = _balance_number(approved - consumed)
        rows.append(
            {
                **group,
                "requested_quantity_total": requested,
                "approved_quantity_total": approved,
                "consumed_quantity_total": consumed,
                "incoming_quantity_total": _balance_number(group.get("incoming_quantity_total")),
                "requested_consumed_delta": requested_delta,
                "approved_consumed_delta": approved_delta,
                "variance_type": "OVER_CONSUMED" if requested_delta < -1e-9 else ("HAS_REMAINING" if requested_delta > 1e-9 else "BALANCED"),
                "request_numbers": "، ".join(group.get("request_numbers") or []),
                "site_log_numbers": "، ".join(group.get("site_log_numbers") or []),
                "organization_names": "، ".join(group.get("organization_names") or []),
                "approver_org_names": "، ".join(group.get("approver_org_names") or []),
            }
        )
    rows.sort(
        key=lambda row: (
            _upper(row.get("project_code")),
            _upper(row.get("material_code")),
            _norm(row.get("usage_block")),
            _norm(row.get("work_package")),
        )
    )
    total = len(rows)
    return rows[max(0, skip) : max(0, skip) + max(1, limit)], total


@router.get("/reports/balance")
def report_material_balance(
    module_key: str = Query(default="contractor"),
    status_code: Optional[str] = Query(default=None),
    project_code: Optional[str] = Query(default=None),
    organization_id: Optional[int] = Query(default=None, ge=1),
    q: Optional[str] = Query(default=None),
    date_from: Optional[datetime] = Query(default=None),
    date_to: Optional[datetime] = Query(default=None),
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("material_requests:read")),
):
    rows, total = _material_balance_report_rows(
        db,
        user,
        module_key=module_key,
        status_code=status_code,
        project_code=project_code,
        organization_id=organization_id,
        q=q,
        date_from=date_from,
        date_to=date_to,
        skip=skip,
        limit=limit,
    )
    return {"ok": True, "data": rows, "total": int(total)}


@router.get("/reports/balance.csv")
def report_material_balance_csv(
    module_key: str = Query(default="contractor"),
    status_code: Optional[str] = Query(default=None),
    project_code: Optional[str] = Query(default=None),
    organization_id: Optional[int] = Query(default=None, ge=1),
    q: Optional[str] = Query(default=None),
    search: Optional[str] = Query(default=None),
    date_from: Optional[datetime] = Query(default=None),
    date_to: Optional[datetime] = Query(default=None),
    limit: int = Query(default=5000, ge=1, le=5000),
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("material_requests:read")),
):
    rows, _ = _material_balance_report_rows(
        db,
        user,
        module_key=module_key,
        status_code=status_code,
        project_code=project_code,
        organization_id=organization_id,
        q=search or q,
        date_from=date_from,
        date_to=date_to,
        skip=0,
        limit=limit,
    )
    filename = f"material_balance_report_{datetime.utcnow().strftime('%Y%m%d_%H%M%S')}.csv"
    return dict_rows_csv_response(rows, filename=filename)


@router.post("/create")
def create_request(
    payload: MaterialRequestCreateIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("material_requests:create")),
):
    _require_contractor_flow(user)
    request_date = payload.request_date or datetime.utcnow()
    project_code = _check_project_exists(db, payload.project_code)
    row = MaterialRequest(
        request_no=_next_request_no(
            db,
            project_code=project_code,
            request_kind=payload.request_kind,
            request_date=request_date,
        ),
        request_date=request_date,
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
    _record_status(db, request_id=row.id, from_status=None, to_status="DRAFT", user_id=getattr(user, "id", None), note="created")
    db.commit()
    return {"ok": True, "data": _serialize(_load_request_or_404(db, row.id), include_rows=True, db=db)}


@router.get("/{request_id:int}")
def get_request(
    request_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("material_requests:read")),
):
    row = _load_request_or_404(db, request_id)
    _enforce_request_scope(db, user, row)
    return {"ok": True, "data": _serialize(row, include_rows=True, db=db)}


@router.put("/{request_id:int}")
def update_request(
    request_id: int,
    payload: MaterialRequestUpdateIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("material_requests:update")),
):
    _require_contractor_flow(user)
    row = _load_request_or_404(db, request_id)
    _enforce_request_scope(db, user, row)
    _enforce_editable(row, user)
    _apply_common_fields(db, row, payload, user)
    db.commit()
    return {"ok": True, "data": _serialize(_load_request_or_404(db, request_id), include_rows=True, db=db)}


@router.post("/{request_id:int}/submit")
def submit_request(
    request_id: int,
    payload: TransitionNoteIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("material_requests:submit")),
):
    _require_contractor_flow(user)
    row = _load_request_or_404(db, request_id)
    _enforce_request_scope(db, user, row)
    _enforce_editable(row, user)
    _validate_submit_ready(db, row)
    prev = row.status_code
    row.status_code = "SUBMITTED"
    row.submitted_by_id = getattr(user, "id", None)
    row.submitted_at = datetime.utcnow()
    row.updated_at = datetime.utcnow()
    _record_status(db, request_id=request_id, from_status=prev, to_status="SUBMITTED", user_id=getattr(user, "id", None), note=payload.note)
    db.commit()
    return {"ok": True, "data": _serialize(_load_request_or_404(db, request_id), include_rows=True, db=db)}


@router.post("/{request_id:int}/return")
def return_request(
    request_id: int,
    payload: TransitionNoteIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("material_requests:review")),
):
    _require_consultant_flow(user)
    note = _norm(payload.note)
    if not note:
        raise HTTPException(status_code=400, detail="Return note is required.")
    row = _load_request_or_404(db, request_id)
    _enforce_request_scope(db, user, row)
    if _upper(row.status_code) != "SUBMITTED":
        raise HTTPException(status_code=409, detail="Only SUBMITTED material requests can be returned.")
    prev = row.status_code
    row.status_code = "RETURNED"
    row.responded_by_id = None
    row.responded_at = None
    row.updated_at = datetime.utcnow()
    user_id = getattr(user, "id", None)
    db.add(MaterialRequestComment(request_id=request_id, comment_text=note, comment_type="return", created_by_id=user_id, created_at=datetime.utcnow()))
    _record_status(db, request_id=request_id, from_status=prev, to_status="RETURNED", user_id=user_id, note=note)
    db.commit()
    return {"ok": True, "data": _serialize(_load_request_or_404(db, request_id), include_rows=True, db=db)}


@router.post("/{request_id:int}/respond")
def respond_request(
    request_id: int,
    payload: MaterialRequestRespondIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("material_requests:review")),
):
    _require_consultant_flow(user)
    row = _load_request_or_404(db, request_id)
    _enforce_request_scope(db, user, row)
    if _upper(row.status_code) != "SUBMITTED":
        raise HTTPException(status_code=409, detail="Only SUBMITTED material requests can be responded.")
    _apply_review(db, row, payload)
    prev = row.status_code
    row.status_code = "RESPONDED"
    row.responded_by_id = getattr(user, "id", None)
    row.responded_at = datetime.utcnow()
    row.updated_at = datetime.utcnow()
    _record_status(db, request_id=request_id, from_status=prev, to_status="RESPONDED", user_id=getattr(user, "id", None), note=payload.note or payload.reviewer_note)
    db.commit()
    return {"ok": True, "data": _serialize(_load_request_or_404(db, request_id), include_rows=True, db=db)}


@router.post("/{request_id:int}/receipt/save")
def save_receipt(
    request_id: int,
    payload: MaterialRequestReceiptIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("material_requests:update")),
):
    _require_contractor_flow(user)
    row = _load_request_or_404(db, request_id)
    _enforce_request_scope(db, user, row)
    _ensure_receipt_editable(row)
    _apply_receipt(row, payload, require_complete=False)
    row.updated_at = datetime.utcnow()
    db.commit()
    return {"ok": True, "data": _serialize(_load_request_or_404(db, request_id), include_rows=True, db=db)}


@router.post("/{request_id:int}/receipt/submit")
def submit_receipt(
    request_id: int,
    payload: MaterialRequestReceiptIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("material_requests:submit")),
):
    _require_contractor_flow(user)
    row = _load_request_or_404(db, request_id)
    _enforce_request_scope(db, user, row)
    _ensure_receipt_editable(row)
    _apply_receipt(row, payload, require_complete=True)
    prev = row.status_code
    row.status_code = "RECEIPT_SUBMITTED"
    row.receipt_submitted_by_id = getattr(user, "id", None)
    row.receipt_submitted_at = datetime.utcnow()
    row.receipt_confirmed_by_id = None
    row.receipt_confirmed_at = None
    row.updated_at = datetime.utcnow()
    _record_status(
        db,
        request_id=request_id,
        from_status=prev,
        to_status="RECEIPT_SUBMITTED",
        user_id=getattr(user, "id", None),
        note=payload.receipt_note,
    )
    db.commit()
    return {"ok": True, "data": _serialize(_load_request_or_404(db, request_id), include_rows=True, db=db)}


@router.post("/{request_id:int}/receipt/return")
def return_receipt(
    request_id: int,
    payload: MaterialRequestReceiptDecisionIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("material_requests:review")),
):
    _require_consultant_flow(user)
    note = _norm(payload.note)
    if not note:
        raise HTTPException(status_code=400, detail="Receipt return note is required.")
    row = _load_request_or_404(db, request_id)
    _enforce_request_scope(db, user, row)
    _ensure_receipt_submitted(row)
    prev = row.status_code
    row.status_code = "RECEIPT_RETURNED"
    row.receipt_review_note = note
    row.receipt_confirmed_by_id = None
    row.receipt_confirmed_at = None
    row.updated_at = datetime.utcnow()
    user_id = getattr(user, "id", None)
    db.add(MaterialRequestComment(request_id=request_id, comment_text=note, comment_type="receipt_return", created_by_id=user_id, created_at=datetime.utcnow()))
    _record_status(db, request_id=request_id, from_status=prev, to_status="RECEIPT_RETURNED", user_id=user_id, note=note)
    db.commit()
    return {"ok": True, "data": _serialize(_load_request_or_404(db, request_id), include_rows=True, db=db)}


@router.post("/{request_id:int}/receipt/confirm")
def confirm_receipt(
    request_id: int,
    payload: MaterialRequestReceiptDecisionIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("material_requests:review")),
):
    _require_consultant_flow(user)
    row = _load_request_or_404(db, request_id)
    _enforce_request_scope(db, user, row)
    _ensure_receipt_submitted(row)
    prev = row.status_code
    note = _norm(payload.note)
    row.status_code = "RECEIPT_CONFIRMED"
    if note:
        row.receipt_review_note = note
    row.receipt_confirmed_by_id = getattr(user, "id", None)
    row.receipt_confirmed_at = datetime.utcnow()
    row.updated_at = datetime.utcnow()
    _record_status(db, request_id=request_id, from_status=prev, to_status="RECEIPT_CONFIRMED", user_id=getattr(user, "id", None), note=note or None)
    db.commit()
    return {"ok": True, "data": _serialize(_load_request_or_404(db, request_id), include_rows=True, db=db)}


@router.get("/{request_id:int}/timeline")
def timeline(
    request_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("material_requests:read")),
):
    row = _load_request_or_404(db, request_id)
    _enforce_request_scope(db, user, row)
    rows = (
        db.query(MaterialRequestStatusLog)
        .options(joinedload(MaterialRequestStatusLog.changed_by))
        .filter(MaterialRequestStatusLog.request_id == request_id)
        .order_by(MaterialRequestStatusLog.changed_at.desc(), MaterialRequestStatusLog.id.desc())
        .all()
    )
    return {"ok": True, "data": [_serialize_status(item) for item in rows]}


@router.get("/{request_id:int}/comments")
def list_comments(
    request_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("material_requests:read")),
):
    row = _load_request_or_404(db, request_id)
    _enforce_request_scope(db, user, row)
    rows = (
        db.query(MaterialRequestComment)
        .options(joinedload(MaterialRequestComment.created_by))
        .filter(MaterialRequestComment.request_id == request_id)
        .order_by(MaterialRequestComment.created_at.desc(), MaterialRequestComment.id.desc())
        .all()
    )
    return {"ok": True, "data": [_serialize_comment(item) for item in rows]}


@router.post("/{request_id:int}/comments")
def create_comment(
    request_id: int,
    payload: MaterialRequestCommentIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("material_requests:comment_create")),
):
    row = _load_request_or_404(db, request_id)
    _enforce_request_scope(db, user, row)
    _enforce_not_responded(row, user)
    item = MaterialRequestComment(
        request_id=request_id,
        comment_text=_norm(payload.comment_text),
        comment_type=_norm(payload.comment_type) or "comment",
        created_by_id=getattr(user, "id", None),
        created_at=datetime.utcnow(),
    )
    db.add(item)
    db.commit()
    item = db.query(MaterialRequestComment).options(joinedload(MaterialRequestComment.created_by)).filter(MaterialRequestComment.id == item.id).first()
    return {"ok": True, "data": _serialize_comment(item)}


@router.get("/{request_id:int}/attachments")
def list_attachments(
    request_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("material_requests:read")),
):
    row = _load_request_or_404(db, request_id)
    _enforce_request_scope(db, user, row)
    rows = (
        db.query(MaterialRequestAttachment)
        .options(joinedload(MaterialRequestAttachment.uploaded_by))
        .filter(MaterialRequestAttachment.request_id == request_id)
        .order_by(MaterialRequestAttachment.uploaded_at.desc(), MaterialRequestAttachment.id.desc())
        .all()
    )
    return {"ok": True, "data": [_serialize_attachment(item) for item in rows]}


@router.post("/{request_id:int}/attachments")
def upload_attachment(
    request_id: int,
    file: UploadFile = File(...),
    file_kind: str = Form("attachment"),
    note: Optional[str] = Form(None),
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("material_requests:attachment_upload")),
):
    row = _load_request_or_404(db, request_id)
    _enforce_request_scope(db, user, row)
    _enforce_not_responded(row, user)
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
        slug = safe_name(row.request_no or f"MR-{row.id}")
        absolute_path = f"{base}/material_requests/{slug}/{kind}/{unique}"
        relative_path = StorageManager.relativize_webdav_path(absolute_path, root_path)
        saved = storage_manager.save_upload_to_webdav(file=file, remote_relative_path=relative_path, file_kind=fk)
        stored_path = saved.stored_path
    else:
        folder = _storage_dir(db, row, fk)
        saved = storage_manager.save_upload_secure(file=file, destination_folder=str(folder), new_name=unique, file_kind=fk)
        stored_path = str(Path(saved.stored_path))
    item = MaterialRequestAttachment(
        request_id=request_id,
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
    item = db.query(MaterialRequestAttachment).options(joinedload(MaterialRequestAttachment.uploaded_by)).filter(MaterialRequestAttachment.id == item.id).first()
    return {"ok": True, "data": _serialize_attachment(item)}


@router.get("/attachments/{attachment_id:int}/download")
def download_attachment(
    attachment_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("material_requests:read")),
):
    item = _load_attachment_or_404(db, attachment_id)
    row = _load_request_or_404(db, item.request_id)
    _enforce_request_scope(db, user, row)
    return _serve_attachment_file(db, item, "attachment")


@router.get("/attachments/{attachment_id:int}/preview")
def preview_attachment(
    attachment_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("material_requests:read")),
):
    item = _load_attachment_or_404(db, attachment_id)
    row = _load_request_or_404(db, item.request_id)
    _enforce_request_scope(db, user, row)
    media_type = _attachment_preview_media_type(item)
    if not media_type:
        raise HTTPException(status_code=415, detail="Preview is supported only for PDF and image files.")
    return _serve_attachment_file(db, item, "inline", media_type)


@router.delete("/{request_id:int}/attachments")
def delete_attachment(
    request_id: int,
    attachment_id: int = Query(..., ge=1),
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("material_requests:attachment_delete")),
):
    row = _load_request_or_404(db, request_id)
    _enforce_request_scope(db, user, row)
    _enforce_not_responded(row, user)
    item = _load_attachment_or_404(db, attachment_id)
    if int(item.request_id or 0) != int(request_id):
        raise HTTPException(status_code=400, detail="Attachment does not belong to this material request.")
    stored_path = str(item.stored_path or "")
    db.delete(item)
    db.commit()
    _delete_stored_attachment_file(db, stored_path)
    return {"ok": True}


@router.get("/{request_id:int}/print-preview", response_class=HTMLResponse)
def print_preview(
    request_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("material_requests:read")),
):
    row = _load_request_or_404(db, request_id)
    _enforce_request_scope(db, user, row)
    return HTMLResponse(_render_print_html(row))
