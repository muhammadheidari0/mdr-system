from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.dependencies import (
    User,
    enforce_organization_access,
    enforce_scope_access,
    get_db,
    require_any_permission,
    require_permission,
)
from app.db.models import PermitQcPermit
from app.services.access_control import resolve_effective_access
from app.services.permit_qc.assignment_service import (
    get_template_assignment_detail as _service_get_template_assignment_detail,
    list_template_assignments as _service_list_template_assignments,
    serialize_template_assignment as _service_serialize_template_assignment,
    upsert_template_assignment as _service_upsert_template_assignment,
)
from app.services.permit_qc.attachment_service import (
    delete_permit_attachment as _service_delete_permit_attachment,
    download_attachment_response as _service_download_attachment_response,
    get_attachment_or_404 as _service_get_attachment_or_404,
    list_attachments as _service_list_attachments,
    upload_permit_attachment as _service_upload_permit_attachment,
)
from app.services.permit_qc.activity_scope_service import (
    list_permit_activity_scope as _service_list_permit_activity_scope,
    save_permit_activity_scope as _service_save_permit_activity_scope,
)
from app.services.permit_qc.catalog_service import (
    permit_catalog as _service_permit_catalog,
)
from app.services.permit_qc.control_item_service import (
    list_control_items as _service_list_control_items,
    serialize_control_item as _service_serialize_control_item,
    upsert_control_item as _service_upsert_control_item,
)
from app.services.permit_qc.document_catalog_service import (
    list_document_catalog_items as _service_list_document_catalog_items,
    serialize_document_catalog_item as _service_serialize_document_catalog_item,
    upsert_document_catalog_item as _service_upsert_document_catalog_item,
)
from app.services.permit_qc.permit_workflow_service import (
    cancel_permit as _service_cancel_permit,
    assignment_preview as _service_assignment_preview,
    create_permit as _service_create_permit,
    list_permits as _service_list_permits,
    list_timeline_events as _service_list_timeline_events,
    load_permit_or_404 as _service_load_permit_or_404,
    serialize_attachment as _service_serialize_attachment,
    serialize_event as _service_serialize_event,
    serialize_permit_detail as _service_serialize_permit_detail,
    submit_permit as _service_submit_permit,
    sync_open_station_checks_from_template as _service_sync_open_station_checks_from_template,
    sync_open_station_documents_from_template as _service_sync_open_station_documents_from_template,
    update_permit as _service_update_permit,
)
from app.services.permit_qc.print_service import render_permit_qc_print_html as _service_render_permit_qc_print_html
from app.services.permit_qc.review_service import reject_permit as _service_reject_permit
from app.services.permit_qc.review_service import request_station_inspection as _service_request_station_inspection
from app.services.permit_qc.review_service import review_permit as _service_review_permit
from app.services.permit_qc.review_service import save_contractor_qc as _service_save_contractor_qc
from app.services.permit_qc.template_service import (
    activate_template as _service_activate_template,
    get_template_detail as _service_get_template_detail,
    list_templates as _service_list_templates,
    serialize_template as _service_serialize_template,
    upsert_template as _service_upsert_template,
    upsert_template_check as _service_upsert_template_check,
    upsert_template_station_document as _service_upsert_template_station_document,
    upsert_template_station as _service_upsert_template_station,
)
from app.services.permit_qc.topic_service import (
    list_topics as _service_list_topics,
    serialize_topic as _service_serialize_topic,
    upsert_topic as _service_upsert_topic,
)
router = APIRouter(prefix="/permit-qc", tags=["Permit QC"])

MODULE_KEYS = {"contractor", "consultant"}
CONSULTANT_CATEGORIES = {"consultant", "employer"}


def _norm(value: Any) -> str:
    return str(value or "").strip()


def _lower(value: Any) -> str:
    return _norm(value).lower()


def _upper(value: Any) -> str:
    return _norm(value).upper()


def _permission_category(user: User) -> str:
    return str(resolve_effective_access(user).permission_category or "").strip().lower()


def _is_system_admin(user: User) -> bool:
    return bool(resolve_effective_access(user).is_system_admin)


def _module_key_or_400(value: str) -> str:
    module = _lower(value)
    if module not in MODULE_KEYS:
        raise HTTPException(status_code=400, detail=f"Invalid module_key: {value}")
    return module


def _ensure_module_access(user: User, module_key: str) -> str:
    module = _module_key_or_400(module_key)
    if _is_system_admin(user):
        return module
    category = _permission_category(user)
    if module == "contractor" and category != "contractor":
        raise HTTPException(
            status_code=403,
            detail="این عملیات مربوط به هاب پیمانکار است، اما کاربر فعلی دسترسی پیمانکار ندارد.",
        )
    if module == "consultant" and category not in CONSULTANT_CATEGORIES:
        raise HTTPException(
            status_code=403,
            detail="این عملیات مربوط به هاب مشاور/کارفرما است، اما کاربر فعلی دسترسی بررسی مشاور ندارد.",
        )
    return module


def _ensure_consultant_template_access(user: User) -> None:
    if _is_system_admin(user):
        return
    category = _permission_category(user)
    if category not in CONSULTANT_CATEGORIES:
        raise HTTPException(
            status_code=403,
            detail="Template management is available only for consultant module access.",
        )


def _effective_read_module_key(user: User, requested: str | None) -> str:
    if requested:
        return _ensure_module_access(user, requested)
    category = _permission_category(user)
    fallback = "contractor" if category == "contractor" else "consultant"
    return _ensure_module_access(user, fallback)


def _permit_scope_access_message(exc: HTTPException, permit: PermitQcPermit) -> str:
    detail = str(exc.detail or "")
    project = _upper(permit.project_code) or "-"
    if "project" in detail.lower():
        return f"این پرمیت مربوط به پروژه «{project}» است و کاربر فعلی به این پروژه دسترسی ندارد."
    return f"کاربر فعلی به محدوده پروژه این پرمیت دسترسی ندارد. پروژه: {project}"


def _raise_precise_permit_scope_access(exc: HTTPException, permit: PermitQcPermit) -> None:
    if int(getattr(exc, "status_code", 0) or 0) != 403:
        raise exc
    raise HTTPException(status_code=403, detail=_permit_scope_access_message(exc, permit)) from exc


def _raise_precise_contractor_access(
    exc: HTTPException,
    user: User,
    permit: PermitQcPermit,
    target_org_id: int | None,
) -> None:
    if int(getattr(exc, "status_code", 0) or 0) != 403:
        raise exc
    if not target_org_id:
        message = "برای این پرمیت سازمان پیمانکار ثبت نشده است؛ بنابراین از هاب پیمانکار قابل باز کردن نیست."
    else:
        user_org_id = int(getattr(user, "organization_id", 0) or 0)
        suffix = f" سازمان پرمیت: {target_org_id}."
        if user_org_id:
            suffix = f" سازمان پرمیت: {target_org_id}، سازمان کاربر: {user_org_id}."
        message = f"این پرمیت به سازمان پیمانکار کاربر فعلی تعلق ندارد.{suffix}"
    raise HTTPException(status_code=403, detail=message) from exc


def _enforce_permit_module_access(db: Session, user: User, permit: PermitQcPermit, *, module_key: str) -> str:
    module = _ensure_module_access(user, module_key)
    try:
        enforce_scope_access(
            db,
            user,
            project_code=permit.project_code,
        )
    except HTTPException as exc:
        _raise_precise_permit_scope_access(exc, permit)
    if _is_system_admin(user):
        return module

    if module == "contractor":
        target_org_id = int(permit.contractor_org_id or permit.organization_id or 0) or None
        try:
            enforce_organization_access(db, user, organization_id=target_org_id)
        except HTTPException as exc:
            _raise_precise_contractor_access(exc, user, permit, target_org_id)
        return module

    user_org_id = int(getattr(user, "organization_id", 0) or 0)
    permit_org_id = int(permit.consultant_org_id or 0)
    if permit_org_id > 0 and user_org_id > 0 and permit_org_id != user_org_id:
        raise HTTPException(
            status_code=403,
            detail=(
                "این پرمیت برای سازمان تاییدکننده دیگری ارسال شده است. "
                f"سازمان پرمیت: {permit_org_id}، سازمان کاربر: {user_org_id}."
            ),
        )
    if permit_org_id > 0 and user_org_id <= 0:
        raise HTTPException(
            status_code=403,
            detail="برای کاربر فعلی سازمان تاییدکننده/مشاور مشخص نیست؛ امکان بررسی این پرمیت وجود ندارد.",
        )
    return module


class PermitQcCreateIn(BaseModel):
    module_key: str = Field(default="contractor", max_length=32)
    permit_no: Optional[str] = Field(default=None, max_length=128)
    permit_date: Optional[datetime] = None
    title: Optional[str] = Field(default=None, max_length=255)
    description: Optional[str] = None
    wall_name: Optional[str] = Field(default=None, max_length=255)
    floor_label: Optional[str] = Field(default=None, max_length=64)
    elevation_start: Optional[str] = Field(default=None, max_length=64)
    elevation_end: Optional[str] = Field(default=None, max_length=64)
    project_code: Optional[str] = Field(default=None, max_length=50)
    discipline_code: Optional[str] = Field(default=None, max_length=20)
    topic_code: Optional[str] = Field(default=None, max_length=64)
    work_package: Optional[str] = Field(default=None, max_length=64)
    organization_contract_id: Optional[int] = Field(default=None, ge=1)
    contract_number: Optional[str] = Field(default=None, max_length=128)
    contract_subject: Optional[str] = Field(default=None, max_length=500)
    contract_block: Optional[str] = Field(default=None, max_length=255)
    template_id: Optional[int] = Field(default=None, ge=1)
    template_assignment_id: Optional[int] = Field(default=None, ge=1)
    approver_org_id: Optional[int] = Field(default=None, ge=1)
    consultant_org_id: Optional[int] = Field(default=None, ge=1)


class PermitQcUpdateIn(BaseModel):
    permit_no: Optional[str] = Field(default=None, min_length=1, max_length=128)
    permit_date: Optional[datetime] = None
    title: Optional[str] = Field(default=None, min_length=1, max_length=255)
    description: Optional[str] = None
    wall_name: Optional[str] = Field(default=None, max_length=255)
    floor_label: Optional[str] = Field(default=None, max_length=64)
    elevation_start: Optional[str] = Field(default=None, max_length=64)
    elevation_end: Optional[str] = Field(default=None, max_length=64)
    project_code: Optional[str] = Field(default=None, min_length=1, max_length=50)
    discipline_code: Optional[str] = Field(default=None, min_length=1, max_length=20)
    topic_code: Optional[str] = Field(default=None, max_length=64)
    work_package: Optional[str] = Field(default=None, max_length=64)
    organization_contract_id: Optional[int] = Field(default=None, ge=1)
    contract_number: Optional[str] = Field(default=None, max_length=128)
    contract_subject: Optional[str] = Field(default=None, max_length=500)
    contract_block: Optional[str] = Field(default=None, max_length=255)
    template_id: Optional[int] = Field(default=None, ge=1)
    template_assignment_id: Optional[int] = Field(default=None, ge=1)
    approver_org_id: Optional[int] = Field(default=None, ge=1)
    consultant_org_id: Optional[int] = Field(default=None, ge=1)


class PermitQcReviewCheckIn(BaseModel):
    check_id: int = Field(..., ge=1)
    value_text: Optional[str] = None
    value_bool: Optional[bool] = None
    value_number: Optional[float] = None
    value_date: Optional[datetime] = None
    note: Optional[str] = None


class PermitQcReviewIn(BaseModel):
    station_id: int = Field(..., ge=1)
    action: str = Field(..., min_length=1, max_length=16)
    note: Optional[str] = None
    checks: list[PermitQcReviewCheckIn] = Field(default_factory=list)


class PermitQcContractorQcIn(BaseModel):
    station_id: int = Field(..., ge=1)
    checks: list[PermitQcReviewCheckIn] = Field(default_factory=list)


class PermitQcRequestInspectionIn(BaseModel):
    station_id: int = Field(..., ge=1)
    note: Optional[str] = None


class PermitQcSyncStationChecksIn(BaseModel):
    reason: Optional[str] = None


class PermitQcRejectIn(BaseModel):
    note: Optional[str] = None


class PermitQcActivityScopeSaveIn(BaseModel):
    activity_catalog_ids: list[int] = Field(default_factory=list)


def _parse_print_station_ids(raw_value: str | None) -> list[int] | None:
    if not raw_value:
        return None
    values: list[int] = []
    for part in str(raw_value).replace(";", ",").split(","):
        value = part.strip()
        if not value:
            continue
        try:
            parsed = int(value)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="Invalid station_ids value") from exc
        if parsed > 0:
            values.append(parsed)
    return values or None


class PermitQcTemplateUpsertIn(BaseModel):
    id: Optional[int] = Field(default=None, ge=1)
    code: Optional[str] = Field(default=None, max_length=64)
    name: str = Field(..., min_length=1, max_length=255)
    description: Optional[str] = None
    project_code: Optional[str] = Field(default=None, max_length=50)
    discipline_code: Optional[str] = Field(default=None, max_length=20)
    topic_code: Optional[str] = Field(default=None, max_length=64)
    is_active: bool = True
    is_default: bool = False


class PermitQcTopicUpsertIn(BaseModel):
    id: Optional[int] = Field(default=None, ge=1)
    code: str = Field(..., min_length=1, max_length=64)
    category_code: Optional[str] = Field(default=None, max_length=64)
    category_label: Optional[str] = Field(default=None, max_length=255)
    label: str = Field(..., min_length=1, max_length=255)
    description: Optional[str] = None
    sort_order: int = 0
    is_active: bool = True


class PermitQcTemplateStationUpsertIn(BaseModel):
    id: Optional[int] = Field(default=None, ge=1)
    station_key: str = Field(..., min_length=1, max_length=64)
    station_label: str = Field(..., min_length=1, max_length=255)
    topic_code: Optional[str] = Field(default=None, max_length=64)
    organization_id: Optional[int] = Field(default=None, ge=1)
    is_required: bool = True
    is_hold_point: bool = False
    hold_point_note: Optional[str] = None
    is_active: bool = True
    sort_order: int = 0


class PermitQcTemplateCheckUpsertIn(BaseModel):
    id: Optional[int] = Field(default=None, ge=1)
    station_id: int = Field(..., ge=1)
    control_item_id: Optional[int] = Field(default=None, ge=1)
    check_code: Optional[str] = Field(default=None, max_length=64)
    check_label: Optional[str] = Field(default=None, max_length=255)
    check_type: Optional[str] = Field(default="BOOLEAN", max_length=32)
    is_required: bool = True
    is_active: bool = True
    sort_order: int = 0


class PermitQcTemplateStationDocumentUpsertIn(BaseModel):
    id: Optional[int] = Field(default=None, ge=1)
    station_id: int = Field(..., ge=1)
    document_code: Optional[str] = Field(default=None, max_length=64)
    document_label: str = Field(..., min_length=1, max_length=255)
    is_required: bool = True
    is_active: bool = True
    sort_order: int = 0


class PermitQcTemplateActivateIn(BaseModel):
    is_active: bool = True
    is_default: Optional[bool] = None


class PermitQcControlItemUpsertIn(BaseModel):
    id: Optional[int] = Field(default=None, ge=1)
    code: str = Field(..., min_length=1, max_length=64)
    label: str = Field(..., min_length=1, max_length=255)
    description: Optional[str] = None
    topic_code: Optional[str] = Field(default=None, max_length=64)
    check_type: str = Field(default="BOOLEAN", max_length=32)
    is_required: bool = True
    is_active: bool = True
    sort_order: int = 0


class PermitQcDocumentCatalogItemUpsertIn(BaseModel):
    id: Optional[int] = Field(default=None, ge=1)
    code: str = Field(..., min_length=1, max_length=64)
    label: str = Field(..., min_length=1, max_length=255)
    description: Optional[str] = None
    is_active: bool = True
    sort_order: int = 0


class PermitQcTemplateAssignmentUpsertIn(BaseModel):
    id: Optional[int] = Field(default=None, ge=1)
    template_id: int = Field(..., ge=1)
    project_code: Optional[str] = Field(default=None, max_length=50)
    discipline_code: Optional[str] = Field(default=None, max_length=20)
    topic_code: Optional[str] = Field(default=None, max_length=64)
    work_package: Optional[str] = Field(default=None, max_length=64)
    contractor_org_id: Optional[int] = Field(default=None, ge=1)
    organization_contract_id: Optional[int] = Field(default=None, ge=1)
    priority: int = 100
    is_active: bool = True


@router.get("/catalog")
def permit_qc_catalog(
    module_key: str = Query(..., min_length=1),
    project_code: Optional[str] = Query(default=None),
    discipline_code: Optional[str] = Query(default=None),
    work_project_code: Optional[str] = Query(default=None),
    topic_code: Optional[str] = Query(default=None),
    work_package: Optional[str] = Query(default=None),
    contractor_org_id: Optional[int] = Query(default=None, ge=1),
    organization_contract_id: Optional[int] = Query(default=None, ge=1),
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("permit_qc:read")),
):
    module = _ensure_module_access(user, module_key)
    return _service_permit_catalog(
        db,
        user=user,
        module=module,
        project_code=project_code,
        discipline_code=discipline_code,
        work_project_code=work_project_code,
        topic_code_value=topic_code,
        work_package=work_package,
        contractor_org_id=contractor_org_id,
        organization_contract_id=organization_contract_id,
    )


@router.get("/list")
def permit_qc_list(
    module_key: str = Query(..., min_length=1),
    status_code: Optional[str] = Query(default=None),
    project_code: Optional[str] = Query(default=None),
    discipline_code: Optional[str] = Query(default=None),
    topic_code: Optional[str] = Query(default=None),
    work_package: Optional[str] = Query(default=None),
    contractor_org_id: Optional[int] = Query(default=None, ge=1),
    organization_contract_id: Optional[int] = Query(default=None, ge=1),
    permit_no: Optional[str] = Query(default=None),
    q: Optional[str] = Query(default=None),
    date_from: Optional[datetime] = Query(default=None),
    date_to: Optional[datetime] = Query(default=None),
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("permit_qc:read")),
):
    module = _ensure_module_access(user, module_key)
    return _service_list_permits(
        db,
        user=user,
        module_key=module,
        status_code=status_code,
        project_code=project_code,
        discipline_code=discipline_code,
        topic_code_value=topic_code,
        work_package=work_package,
        organization_contract_id=organization_contract_id,
        permit_no=permit_no,
        q=q,
        date_from=date_from,
        date_to=date_to,
        skip=skip,
        limit=limit,
    )


@router.post("/create")
def permit_qc_create(
    payload: PermitQcCreateIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("permit_qc:create")),
):
    module = _module_key_or_400(payload.module_key or "contractor")
    if module != "contractor":
        raise HTTPException(status_code=403, detail="Permit creation is available only from contractor module.")
    _ensure_module_access(user, "contractor")
    row = _service_create_permit(db, payload=payload, user=user)
    return {
        "ok": True,
        "data": _service_serialize_permit_detail(db, user, row, module_key="contractor"),
    }


@router.get("/{permit_id:int}")
def permit_qc_get(
    permit_id: int,
    module_key: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("permit_qc:read")),
):
    row = _service_load_permit_or_404(db, permit_id)
    module = _enforce_permit_module_access(db, user, row, module_key=_effective_read_module_key(user, module_key))
    return {"ok": True, "data": _service_serialize_permit_detail(db, user, row, module_key=module)}


@router.get("/{permit_id:int}/activities")
def permit_qc_activity_scope(
    permit_id: int,
    module_key: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("permit_qc:read")),
):
    row = _service_load_permit_or_404(db, permit_id)
    module = _enforce_permit_module_access(db, user, row, module_key=_effective_read_module_key(user, module_key))
    return _service_list_permit_activity_scope(db, permit=row, module_key=module)


@router.post("/{permit_id:int}/activities")
def permit_qc_activity_scope_save(
    permit_id: int,
    payload: PermitQcActivityScopeSaveIn,
    module_key: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    user: User = Depends(require_any_permission(
        "permit_qc:update",
        "permit_qc:save_contractor_qc",
        "permit_qc:request_inspection",
        "permit_qc:review",
    )),
):
    row = _service_load_permit_or_404(db, permit_id)
    module = _enforce_permit_module_access(db, user, row, module_key=_effective_read_module_key(user, module_key))
    return _service_save_permit_activity_scope(
        db,
        permit=row,
        module_key=module,
        activity_catalog_ids=payload.activity_catalog_ids,
        user_id=getattr(user, "id", None),
    )


@router.get("/{permit_id:int}/print-preview", response_class=HTMLResponse)
def permit_qc_print_preview(
    permit_id: int,
    module_key: Optional[str] = Query(default=None),
    print_mode: Optional[str] = Query(default=None),
    station_ids: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("permit_qc:read")),
):
    row = _service_load_permit_or_404(db, permit_id)
    module = _enforce_permit_module_access(db, user, row, module_key=_effective_read_module_key(user, module_key))
    del module
    return HTMLResponse(
        _service_render_permit_qc_print_html(
            db,
            row,
            print_mode=print_mode,
            station_ids=_parse_print_station_ids(station_ids),
        )
    )


@router.put("/{permit_id:int}")
def permit_qc_update(
    permit_id: int,
    payload: PermitQcUpdateIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("permit_qc:update")),
):
    row = _service_load_permit_or_404(db, permit_id)
    _enforce_permit_module_access(db, user, row, module_key="contractor")
    row = _service_update_permit(
        db,
        permit=row,
        payload=payload,
        user=user,
    )
    return {"ok": True, "data": _service_serialize_permit_detail(db, user, row, module_key="contractor")}


@router.post("/{permit_id:int}/submit")
def permit_qc_submit(
    permit_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("permit_qc:submit")),
):
    row = _service_load_permit_or_404(db, permit_id)
    _enforce_permit_module_access(db, user, row, module_key="contractor")
    row = _service_submit_permit(
        db,
        permit=row,
        user=user,
    )
    return {"ok": True, "data": _service_serialize_permit_detail(db, user, row, module_key="contractor")}


@router.post("/{permit_id:int}/cancel")
def permit_qc_cancel(
    permit_id: int,
    note: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("permit_qc:submit")),
):
    row = _service_load_permit_or_404(db, permit_id)
    _enforce_permit_module_access(db, user, row, module_key="contractor")
    row = _service_cancel_permit(
        db,
        permit=row,
        user=user,
        note=note,
    )
    return {"ok": True, "data": _service_serialize_permit_detail(db, user, row, module_key="contractor")}


@router.post("/{permit_id:int}/contractor-qc")
def permit_qc_contractor_qc(
    permit_id: int,
    payload: PermitQcContractorQcIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_any_permission("permit_qc:save_contractor_qc", "permit_qc:update")),
):
    row = _service_load_permit_or_404(db, permit_id)
    _enforce_permit_module_access(db, user, row, module_key="contractor")
    row = _service_save_contractor_qc(
        db,
        permit=row,
        station_id=payload.station_id,
        checks=payload.checks,
        user_id=getattr(user, "id", None),
    )
    return {"ok": True, "data": _service_serialize_permit_detail(db, user, row, module_key="contractor")}


@router.post("/{permit_id:int}/request-inspection")
def permit_qc_request_inspection(
    permit_id: int,
    payload: PermitQcRequestInspectionIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_any_permission("permit_qc:request_inspection", "permit_qc:submit")),
):
    row = _service_load_permit_or_404(db, permit_id)
    _enforce_permit_module_access(db, user, row, module_key="contractor")
    row = _service_request_station_inspection(
        db,
        permit=row,
        station_id=payload.station_id,
        note=payload.note,
        user_id=getattr(user, "id", None),
    )
    return {"ok": True, "data": _service_serialize_permit_detail(db, user, row, module_key="contractor")}


@router.post("/{permit_id:int}/sync-station-documents")
def permit_qc_sync_station_documents(
    permit_id: int,
    module_key: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    user: User = Depends(require_any_permission("permit_qc:template_manage", "permit_qc:update")),
):
    row = _service_load_permit_or_404(db, permit_id)
    effective_module = _effective_read_module_key(user, module_key)
    _enforce_permit_module_access(db, user, row, module_key=effective_module)
    row, summary = _service_sync_open_station_documents_from_template(
        db,
        permit=row,
        user_id=getattr(user, "id", None),
    )
    return {"ok": True, "sync": summary, "data": _service_serialize_permit_detail(db, user, row, module_key=effective_module)}


@router.post("/{permit_id:int}/sync-station-checks")
def permit_qc_sync_station_checks(
    permit_id: int,
    payload: Optional[PermitQcSyncStationChecksIn] = None,
    module_key: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    user: User = Depends(require_any_permission("permit_qc:template_manage", "permit_qc:update")),
):
    row = _service_load_permit_or_404(db, permit_id)
    effective_module = _effective_read_module_key(user, module_key)
    _enforce_permit_module_access(db, user, row, module_key=effective_module)
    row, summary = _service_sync_open_station_checks_from_template(
        db,
        permit=row,
        user_id=getattr(user, "id", None),
        reason=payload.reason if payload else None,
    )
    return {"ok": True, "sync": summary, "data": _service_serialize_permit_detail(db, user, row, module_key=effective_module)}


@router.post("/{permit_id:int}/review")
def permit_qc_review(
    permit_id: int,
    payload: PermitQcReviewIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("permit_qc:review")),
):
    row = _service_load_permit_or_404(db, permit_id)
    _enforce_permit_module_access(db, user, row, module_key="consultant")
    row = _service_review_permit(
        db,
        permit=row,
        station_id=payload.station_id,
        action=payload.action,
        checks=payload.checks,
        note=payload.note,
        user_id=getattr(user, "id", None),
        user_org_id=int(getattr(user, "organization_id", 0) or 0),
        is_system_admin=_is_system_admin(user),
    )
    return {"ok": True, "data": _service_serialize_permit_detail(db, user, row, module_key="consultant")}


@router.post("/{permit_id:int}/reject")
def permit_qc_reject(
    permit_id: int,
    payload: PermitQcRejectIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_any_permission("permit_qc:reject", "permit_qc:review")),
):
    row = _service_load_permit_or_404(db, permit_id)
    _enforce_permit_module_access(db, user, row, module_key="consultant")
    row = _service_reject_permit(
        db,
        permit=row,
        note=payload.note,
        user_id=getattr(user, "id", None),
    )
    return {"ok": True, "data": _service_serialize_permit_detail(db, user, row, module_key="consultant")}


@router.get("/{permit_id:int}/attachments")
def permit_qc_list_attachments(
    permit_id: int,
    module_key: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("permit_qc:read")),
):
    row = _service_load_permit_or_404(db, permit_id)
    _enforce_permit_module_access(db, user, row, module_key=_effective_read_module_key(user, module_key))
    attachments = _service_list_attachments(db, permit_id=int(row.id))
    return {"ok": True, "data": [_service_serialize_attachment(item) for item in attachments]}


@router.post("/{permit_id:int}/attachments")
def permit_qc_upload_attachment(
    permit_id: int,
    module_key: str = Form("contractor"),
    file: UploadFile = File(...),
    file_kind: str = Form("attachment"),
    note: Optional[str] = Form(None),
    station_id: Optional[int] = Form(default=None),
    station_document_id: Optional[int] = Form(default=None),
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("permit_qc:attachment_upload")),
):
    row = _service_load_permit_or_404(db, permit_id)
    _enforce_permit_module_access(db, user, row, module_key=module_key)
    attachment = _service_upload_permit_attachment(
        db,
        permit=row,
        file=file,
        file_kind=file_kind,
        note=note,
        uploaded_by_id=getattr(user, "id", None),
        station_id=station_id,
        station_document_id=station_document_id,
    )
    return {"ok": True, "data": _service_serialize_attachment(attachment)}


@router.get("/attachments/{attachment_id}/download")
def permit_qc_download_attachment(
    attachment_id: int,
    module_key: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("permit_qc:read")),
):
    row = _service_get_attachment_or_404(db, attachment_id)
    permit = _service_load_permit_or_404(db, int(row.permit_id))
    _enforce_permit_module_access(db, user, permit, module_key=_effective_read_module_key(user, module_key))
    return _service_download_attachment_response(db, row)


@router.delete("/{permit_id:int}/attachments")
def permit_qc_delete_attachment(
    permit_id: int,
    attachment_id: int = Query(..., ge=1),
    module_key: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("permit_qc:attachment_delete")),
):
    permit = _service_load_permit_or_404(db, permit_id)
    _enforce_permit_module_access(db, user, permit, module_key=_effective_read_module_key(user, module_key))
    _service_delete_permit_attachment(
        db,
        permit=permit,
        attachment_id=attachment_id,
        deleted_by_id=getattr(user, "id", None),
    )
    return {"ok": True}


@router.get("/{permit_id:int}/timeline")
def permit_qc_timeline(
    permit_id: int,
    module_key: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("permit_qc:read")),
):
    permit = _service_load_permit_or_404(db, permit_id)
    _enforce_permit_module_access(db, user, permit, module_key=_effective_read_module_key(user, module_key))
    rows = _service_list_timeline_events(db, permit_id=int(permit.id))
    return {"ok": True, "data": [_service_serialize_event(row) for row in rows]}


@router.get("/assignment-preview")
def permit_qc_assignment_preview(
    module_key: str = Query(default="contractor"),
    project_code: Optional[str] = Query(default=None),
    discipline_code: Optional[str] = Query(default=None),
    topic_code: Optional[str] = Query(default=None),
    work_package: Optional[str] = Query(default=None),
    contractor_org_id: Optional[int] = Query(default=None, ge=1),
    organization_contract_id: Optional[int] = Query(default=None, ge=1),
    template_id: Optional[int] = Query(default=None, ge=1),
    template_assignment_id: Optional[int] = Query(default=None, ge=1),
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("permit_qc:read")),
):
    module = _ensure_module_access(user, module_key)
    return _service_assignment_preview(
        db,
        user=user,
        module=module,
        project_code=project_code,
        discipline_code=discipline_code,
        topic_code_value=topic_code,
        work_package=work_package,
        contractor_org_id=contractor_org_id,
        organization_contract_id=organization_contract_id,
        template_id=template_id,
        template_assignment_id=template_assignment_id,
    )


@router.get("/topics")
def permit_qc_topics_list(
    include_inactive: bool = Query(default=False),
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("permit_qc:template_manage")),
):
    _ensure_consultant_template_access(user)
    rows = _service_list_topics(db, include_inactive=include_inactive)
    return {"ok": True, "data": [_service_serialize_topic(row) for row in rows]}


@router.post("/topics/upsert")
def permit_qc_topics_upsert(
    payload: PermitQcTopicUpsertIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("permit_qc:template_manage")),
):
    _ensure_consultant_template_access(user)
    row = _service_upsert_topic(
        db,
        user_id=getattr(user, "id", None),
        topic_id=payload.id,
        code=payload.code,
        category_code=payload.category_code,
        category_label=payload.category_label,
        label=payload.label,
        description=payload.description,
        sort_order=payload.sort_order,
        is_active=payload.is_active,
    )
    return {"ok": True, "data": _service_serialize_topic(row)}


@router.get("/control-items")
def permit_qc_control_items_list(
    include_inactive: bool = Query(default=False),
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("permit_qc:template_manage")),
):
    _ensure_consultant_template_access(user)
    rows = _service_list_control_items(db, include_inactive=include_inactive)
    return {"ok": True, "data": [_service_serialize_control_item(row) for row in rows]}


@router.post("/control-items/upsert")
def permit_qc_control_items_upsert(
    payload: PermitQcControlItemUpsertIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("permit_qc:template_manage")),
):
    _ensure_consultant_template_access(user)
    row = _service_upsert_control_item(
        db,
        user_id=getattr(user, "id", None),
        control_item_id=payload.id,
        code=payload.code,
        label=payload.label,
        description=payload.description,
        topic_code=payload.topic_code,
        check_type=payload.check_type,
        is_required=payload.is_required,
        is_active=payload.is_active,
        sort_order=payload.sort_order,
    )
    return {"ok": True, "data": _service_serialize_control_item(row)}


@router.get("/document-catalog")
def permit_qc_document_catalog_list(
    include_inactive: bool = Query(default=False),
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("permit_qc:template_manage")),
):
    _ensure_consultant_template_access(user)
    rows = _service_list_document_catalog_items(db, include_inactive=include_inactive)
    return {"ok": True, "data": rows}


@router.post("/document-catalog/upsert")
def permit_qc_document_catalog_upsert(
    payload: PermitQcDocumentCatalogItemUpsertIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("permit_qc:template_manage")),
):
    _ensure_consultant_template_access(user)
    row = _service_upsert_document_catalog_item(
        db,
        user_id=getattr(user, "id", None),
        item_id=payload.id,
        code=payload.code,
        label=payload.label,
        description=payload.description,
        is_active=payload.is_active,
        sort_order=payload.sort_order,
    )
    return {"ok": True, "data": _service_serialize_document_catalog_item(row)}


@router.get("/template-assignments")
def permit_qc_template_assignments_list(
    include_inactive: bool = Query(default=False),
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("permit_qc:template_manage")),
):
    _ensure_consultant_template_access(user)
    rows = _service_list_template_assignments(db, include_inactive=include_inactive)
    return {"ok": True, "data": [_service_serialize_template_assignment(row) for row in rows]}


@router.post("/template-assignments/upsert")
def permit_qc_template_assignments_upsert(
    payload: PermitQcTemplateAssignmentUpsertIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("permit_qc:template_manage")),
):
    _ensure_consultant_template_access(user)
    assignment_id = _service_upsert_template_assignment(
        db,
        user_id=getattr(user, "id", None),
        template_id=payload.template_id,
        assignment_id=payload.id,
        project_code=payload.project_code,
        discipline_code=payload.discipline_code,
        topic_code=payload.topic_code,
        work_package=payload.work_package,
        contractor_org_id=payload.contractor_org_id,
        organization_contract_id=payload.organization_contract_id,
        priority=payload.priority,
        is_active=payload.is_active,
    )
    row = _service_get_template_assignment_detail(db, assignment_id)
    return {"ok": True, "data": _service_serialize_template_assignment(row)}


@router.get("/templates")
def permit_qc_templates_list(
    project_code: Optional[str] = Query(default=None),
    discipline_code: Optional[str] = Query(default=None),
    topic_code: Optional[str] = Query(default=None),
    include_inactive: bool = Query(default=False),
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("permit_qc:template_manage")),
):
    _ensure_consultant_template_access(user)
    project_value = _upper(project_code)
    if project_value:
        enforce_scope_access(db, user, project_code=project_value)
    discipline_value = _upper(discipline_code)
    if discipline_value:
        enforce_scope_access(db, user, discipline_code=discipline_value)

    rows = _service_list_templates(
        db,
        project_code=project_code,
        discipline_code=discipline_code,
        topic_code=topic_code,
        include_inactive=include_inactive,
    )
    return {"ok": True, "data": [_service_serialize_template(row) for row in rows]}


@router.post("/templates/upsert")
def permit_qc_templates_upsert(
    payload: PermitQcTemplateUpsertIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("permit_qc:template_manage")),
):
    _ensure_consultant_template_access(user)
    template_id = _service_upsert_template(
        db,
        user_id=getattr(user, "id", None),
        template_id=payload.id,
        code=payload.code,
        name=payload.name,
        description=payload.description,
        project_code=payload.project_code,
        discipline_code=payload.discipline_code,
        topic_code=payload.topic_code,
        is_active=payload.is_active,
        is_default=payload.is_default,
    )
    row = _service_get_template_detail(db, int(template_id))
    return {"ok": True, "data": _service_serialize_template(row)}


@router.post("/templates/{template_id}/stations/upsert")
def permit_qc_templates_station_upsert(
    template_id: int,
    payload: PermitQcTemplateStationUpsertIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("permit_qc:template_manage")),
):
    _ensure_consultant_template_access(user)
    template_id = _service_upsert_template_station(
        db,
        template_id=template_id,
        station_id=payload.id,
        station_key=payload.station_key,
        station_label=payload.station_label,
        topic_code=payload.topic_code,
        organization_id=payload.organization_id,
        is_required=payload.is_required,
        is_hold_point=payload.is_hold_point,
        hold_point_note=payload.hold_point_note,
        is_active=payload.is_active,
        sort_order=payload.sort_order,
    )
    template = _service_get_template_detail(db, int(template_id))
    return {"ok": True, "data": _service_serialize_template(template)}


@router.post("/templates/{template_id}/checks/upsert")
def permit_qc_templates_check_upsert(
    template_id: int,
    payload: PermitQcTemplateCheckUpsertIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("permit_qc:template_manage")),
):
    _ensure_consultant_template_access(user)
    template_id = _service_upsert_template_check(
        db,
        template_id=template_id,
        station_id=payload.station_id,
        check_id=payload.id,
        control_item_id=payload.control_item_id,
        check_code=payload.check_code,
        check_label=payload.check_label,
        check_type=payload.check_type,
        is_required=payload.is_required,
        is_active=payload.is_active,
        sort_order=payload.sort_order,
    )
    template = _service_get_template_detail(db, int(template_id))
    return {"ok": True, "data": _service_serialize_template(template)}


@router.post("/templates/{template_id}/station-documents/upsert")
def permit_qc_templates_station_document_upsert(
    template_id: int,
    payload: PermitQcTemplateStationDocumentUpsertIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("permit_qc:template_manage")),
):
    _ensure_consultant_template_access(user)
    template_id = _service_upsert_template_station_document(
        db,
        template_id=template_id,
        station_id=payload.station_id,
        document_id=payload.id,
        document_code=payload.document_code,
        document_label=payload.document_label,
        is_required=payload.is_required,
        is_active=payload.is_active,
        sort_order=payload.sort_order,
    )
    template = _service_get_template_detail(db, int(template_id))
    return {"ok": True, "data": _service_serialize_template(template)}


@router.post("/templates/{template_id}/activate")
def permit_qc_templates_activate(
    template_id: int,
    payload: PermitQcTemplateActivateIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("permit_qc:template_manage")),
):
    _ensure_consultant_template_access(user)
    template_id = _service_activate_template(
        db,
        template_id=template_id,
        is_active=payload.is_active,
        is_default=payload.is_default,
        user_id=getattr(user, "id", None),
    )
    template = _service_get_template_detail(db, int(template_id))
    return {"ok": True, "data": _service_serialize_template(template)}
