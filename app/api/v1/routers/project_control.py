from __future__ import annotations

from datetime import date, datetime
from io import BytesIO
from typing import Optional
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.dependencies import User, get_current_user, get_db, has_permission_for_user, require_permission
from app.services.project_control_service import (
    ACTIVITY_QC_FEEDBACK_STATUSES,
    QC_STATUSES,
    csv_text,
    get_payment_work_activity_boq,
    get_source_report,
    list_activity_measurements,
    payment_work_activities,
    payment_work_activities_summary,
    payment_work_report,
    payment_work_report_csv_text,
    update_activity_qc_feedback,
    update_payment_work_boq_measurement,
    transition_measurement,
    update_measurement,
)
from app.services.power_bi_tokens import (
    POWER_BI_PROJECT_CONTROL_SCOPE,
    PowerBiReportAccess,
    is_power_bi_token_value,
    resolve_power_bi_report_access,
)


router = APIRouter(prefix="/project-control", tags=["Project Control"])
POWER_BI_PAYMENT_WORK_REPORT_TABLE_KEY = "payment_work_report"


class ActivityMeasurementUpdateIn(BaseModel):
    supervisor_today_quantity: Optional[float] = Field(default=None, ge=0)
    supervisor_cumulative_quantity: Optional[float] = Field(default=None, ge=0)
    specialist_approved_quantity: Optional[float] = Field(default=None, ge=0)
    supervisor_approved_quantity: Optional[float] = Field(default=None, ge=0)
    supervisor_unit: Optional[str] = Field(default=None, max_length=64)
    supervisor_pms_step_code: Optional[str] = Field(default=None, max_length=64)
    verified_progress_pct: Optional[float] = Field(default=None, ge=0, le=100)
    qc_status: Optional[str] = Field(default=None, max_length=32)
    qc_note: Optional[str] = None
    note: Optional[str] = None


class ActivityMeasurementTransitionIn(BaseModel):
    target: str = Field(..., max_length=32)


class ActivityQcFeedbackIn(BaseModel):
    permit_station_id: int = Field(..., ge=1)
    status_code: str = Field(..., max_length=32)
    note: Optional[str] = None


class PaymentWorkBoqMeasurementUpdateIn(BaseModel):
    specialist_approved_quantity: Optional[float] = Field(default=None, ge=0)
    supervisor_approved_quantity: Optional[float] = Field(default=None, ge=0)
    measurement_count: Optional[float] = Field(default=None, ge=0)
    measurement_length: Optional[float] = Field(default=None, ge=0)
    measurement_height: Optional[float] = Field(default=None, ge=0)
    measurement_width: Optional[float] = Field(default=None, ge=0)
    measurement_unit_weight: Optional[float] = Field(default=None, ge=0)
    deduction_quantity: Optional[float] = Field(default=None, ge=0)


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


def _payment_work_csv_report_reader(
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
        if not (
            has_permission_for_user(db, user, "project_control:view")
            or has_permission_for_user(db, user, POWER_BI_PROJECT_CONTROL_SCOPE)
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Access denied. Missing permission: project_control:view",
            )
        return user
    except HTTPException as exc:
        jwt_error = exc

    if is_power_bi_token_value(token):
        _, access = resolve_power_bi_report_access(
            db,
            token_value=token,
            client_ip=_request_client_ip(request),
            required_scope=POWER_BI_PROJECT_CONTROL_SCOPE,
        )
        _power_bi_section_allowed(access, POWER_BI_PAYMENT_WORK_REPORT_TABLE_KEY)
        return access

    raise jwt_error or HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )


def _filters(
    *,
    project_code: str | None,
    discipline_code: str | None,
    organization_id: int | None,
    organization_ids: str | None,
    organization_name: str | None,
    organization_contract_id: int | None,
    activity_code: str | None,
    work_package: str | None,
    pms_template_code: str | None,
    qc_status: str | None,
    measurement_status: str | None,
    quick_filter: str | None,
    date_from: date | None,
    date_to: date | None,
    search: str | None,
) -> dict[str, object]:
    return {
        "project_code": project_code,
        "discipline_code": discipline_code,
        "organization_id": organization_id,
        "organization_ids": organization_ids,
        "organization_name": organization_name,
        "organization_contract_id": organization_contract_id,
        "activity_code": activity_code,
        "work_package": work_package,
        "pms_template_code": pms_template_code,
        "qc_status": qc_status,
        "measurement_status": measurement_status,
        "quick_filter": quick_filter,
        "date_from": date_from,
        "date_to": date_to,
        "search": search,
    }


def _ensure_qc_permission(db: Session, user: User, payload: ActivityMeasurementUpdateIn) -> None:
    touched_qc = "qc_status" in getattr(payload, "model_fields_set", set()) or "qc_note" in getattr(
        payload, "model_fields_set", set()
    )
    if touched_qc and not has_permission_for_user(db, user, "project_control:qc"):
        raise HTTPException(status_code=403, detail="Access denied. Missing permission: project_control:qc")


@router.get("/activity-measurements")
def list_measurements(
    project_code: Optional[str] = Query(default=None),
    discipline_code: Optional[str] = Query(default=None),
    organization_id: Optional[int] = Query(default=None, ge=1),
    organization_ids: Optional[str] = Query(default=None),
    organization_name: Optional[str] = Query(default=None),
    organization_contract_id: Optional[int] = Query(default=None, ge=1),
    activity_code: Optional[str] = Query(default=None),
    work_package: Optional[str] = Query(default=None),
    pms_template_code: Optional[str] = Query(default=None),
    qc_status: Optional[str] = Query(default=None),
    measurement_status: Optional[str] = Query(default=None),
    date_from: Optional[date] = Query(default=None),
    date_to: Optional[date] = Query(default=None),
    search: Optional[str] = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=5000),
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("project_control:view")),
):
    return list_activity_measurements(
        db,
        user,
        filters=_filters(
            project_code=project_code,
            discipline_code=discipline_code,
            organization_id=organization_id,
            organization_ids=organization_ids,
            organization_name=organization_name,
            organization_contract_id=organization_contract_id,
            activity_code=activity_code,
            work_package=work_package,
            pms_template_code=pms_template_code,
            qc_status=qc_status,
            measurement_status=measurement_status,
            quick_filter=None,
            date_from=date_from,
            date_to=date_to,
            search=search,
        ),
        page=page,
        page_size=page_size,
    )


@router.patch("/activity-measurements/{row_id}")
def patch_measurement(
    row_id: int,
    payload: ActivityMeasurementUpdateIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("project_control:measure")),
):
    _ensure_qc_permission(db, user, payload)
    body = payload.model_dump(exclude_unset=True)
    qc = str(body.get("qc_status") or "").strip().upper()
    if qc and qc not in QC_STATUSES:
        raise HTTPException(status_code=400, detail=f"Invalid qc_status: {qc}")
    return {"ok": True, "data": update_measurement(db, row_id, body, user)}


@router.patch("/activity-measurements/{row_id}/qc-feedback")
def patch_activity_qc_feedback(
    row_id: int,
    payload: ActivityQcFeedbackIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("project_control:qc")),
):
    body = payload.model_dump(exclude_unset=True)
    status_code = str(body.get("status_code") or "").strip().upper()
    if status_code not in ACTIVITY_QC_FEEDBACK_STATUSES:
        raise HTTPException(status_code=400, detail=f"Invalid activity QC feedback status: {status_code}")
    body["status_code"] = status_code
    return {"ok": True, "data": update_activity_qc_feedback(db, row_id, body, user)}


@router.post("/activity-measurements/{row_id}/transition")
def transition_measurement_row(
    row_id: int,
    payload: ActivityMeasurementTransitionIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("project_control:qc")),
):
    return {"ok": True, "data": transition_measurement(db, row_id, payload.target, user)}


@router.get("/activity-measurements.csv")
def export_measurements_csv(
    project_code: Optional[str] = Query(default=None),
    discipline_code: Optional[str] = Query(default=None),
    organization_id: Optional[int] = Query(default=None, ge=1),
    organization_ids: Optional[str] = Query(default=None),
    organization_name: Optional[str] = Query(default=None),
    organization_contract_id: Optional[int] = Query(default=None, ge=1),
    activity_code: Optional[str] = Query(default=None),
    work_package: Optional[str] = Query(default=None),
    pms_template_code: Optional[str] = Query(default=None),
    qc_status: Optional[str] = Query(default=None),
    measurement_status: Optional[str] = Query(default=None),
    date_from: Optional[date] = Query(default=None),
    date_to: Optional[date] = Query(default=None),
    search: Optional[str] = Query(default=None),
    shape: str = Query(default="wide"),
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("project_control:view")),
):
    normalized_shape = str(shape or "wide").strip().lower()
    if normalized_shape not in {"wide", "long"}:
        raise HTTPException(status_code=400, detail="shape must be wide or long.")
    text = csv_text(
        db,
        user,
        filters=_filters(
            project_code=project_code,
            discipline_code=discipline_code,
            organization_id=organization_id,
            organization_ids=organization_ids,
            organization_name=organization_name,
            organization_contract_id=organization_contract_id,
            activity_code=activity_code,
            work_package=work_package,
            pms_template_code=pms_template_code,
            qc_status=qc_status,
            measurement_status=measurement_status,
            quick_filter=None,
            date_from=date_from,
            date_to=date_to,
            search=search,
        ),
        shape=normalized_shape,
    )
    filename = f"project-control-activity-measurements-{normalized_shape}-{datetime.utcnow().strftime('%Y%m%d-%H%M%S')}.csv"
    return StreamingResponse(
        BytesIO(text.encode("utf-8-sig")),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f"attachment; filename=\"{filename}\"; filename*=UTF-8''{quote(filename)}",
            "Cache-Control": "no-store",
        },
    )


@router.get("/payment-work-activities")
def payment_work_activities_endpoint(
    project_code: Optional[str] = Query(default=None),
    discipline_code: Optional[str] = Query(default=None),
    organization_id: Optional[int] = Query(default=None, ge=1),
    organization_ids: Optional[str] = Query(default=None),
    organization_name: Optional[str] = Query(default=None),
    organization_contract_id: Optional[int] = Query(default=None, ge=1),
    payment_contract_item_id: Optional[int] = Query(default=None, ge=1),
    activity_code: Optional[str] = Query(default=None),
    work_package: Optional[str] = Query(default=None),
    pms_template_code: Optional[str] = Query(default=None),
    qc_status: Optional[str] = Query(default=None),
    measurement_status: Optional[str] = Query(default=None),
    quick_filter: Optional[str] = Query(default=None),
    date_from: Optional[date] = Query(default=None),
    date_to: Optional[date] = Query(default=None),
    search: Optional[str] = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=100, ge=1, le=5000),
    include_boq_items: bool = Query(default=True),
    include_summary: bool = Query(default=True),
    include_qc: bool = Query(default=True),
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("project_control:view")),
):
    filters = _filters(
        project_code=project_code,
        discipline_code=discipline_code,
        organization_id=organization_id,
        organization_ids=organization_ids,
        organization_name=organization_name,
        organization_contract_id=organization_contract_id,
        activity_code=activity_code,
        work_package=work_package,
        pms_template_code=pms_template_code,
        qc_status=qc_status,
        measurement_status=measurement_status,
        quick_filter=quick_filter,
        date_from=date_from,
        date_to=date_to,
        search=search,
    )
    filters["payment_contract_item_id"] = payment_contract_item_id
    return payment_work_activities(
        db,
        user,
        filters=filters,
        page=page,
        page_size=page_size,
        include_boq_items=include_boq_items,
        include_summary=include_summary,
        include_qc=include_qc,
    )


@router.get("/payment-work-activities/summary")
def payment_work_activities_summary_endpoint(
    project_code: Optional[str] = Query(default=None),
    discipline_code: Optional[str] = Query(default=None),
    organization_id: Optional[int] = Query(default=None, ge=1),
    organization_ids: Optional[str] = Query(default=None),
    organization_name: Optional[str] = Query(default=None),
    organization_contract_id: Optional[int] = Query(default=None, ge=1),
    payment_contract_item_id: Optional[int] = Query(default=None, ge=1),
    activity_code: Optional[str] = Query(default=None),
    work_package: Optional[str] = Query(default=None),
    pms_template_code: Optional[str] = Query(default=None),
    qc_status: Optional[str] = Query(default=None),
    measurement_status: Optional[str] = Query(default=None),
    quick_filter: Optional[str] = Query(default=None),
    date_from: Optional[date] = Query(default=None),
    date_to: Optional[date] = Query(default=None),
    search: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("project_control:view")),
):
    filters = _filters(
        project_code=project_code,
        discipline_code=discipline_code,
        organization_id=organization_id,
        organization_ids=organization_ids,
        organization_name=organization_name,
        organization_contract_id=organization_contract_id,
        activity_code=activity_code,
        work_package=work_package,
        pms_template_code=pms_template_code,
        qc_status=qc_status,
        measurement_status=measurement_status,
        quick_filter=quick_filter,
        date_from=date_from,
        date_to=date_to,
        search=search,
    )
    filters["payment_contract_item_id"] = payment_contract_item_id
    return payment_work_activities_summary(db, user, filters=filters)


@router.get("/payment-work-activities/{row_id}/boq")
def payment_work_activity_boq_endpoint(
    row_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("project_control:view")),
):
    return {
        "ok": True,
        "data": get_payment_work_activity_boq(db, user, row_id),
    }


@router.patch("/payment-work-activities/{row_id}/boq/{payment_contract_item_id}")
def patch_payment_work_boq_measurement(
    row_id: int,
    payment_contract_item_id: int,
    payload: PaymentWorkBoqMeasurementUpdateIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("project_control:measure")),
):
    body = payload.model_dump(exclude_unset=True)
    if not body:
        raise HTTPException(status_code=400, detail="No BOQ measurement fields were provided.")
    return {
        "ok": True,
        "data": update_payment_work_boq_measurement(db, row_id, payment_contract_item_id, body, user),
    }


@router.get("/payment-work-report")
def payment_work_report_endpoint(
    project_code: Optional[str] = Query(default=None),
    discipline_code: Optional[str] = Query(default=None),
    organization_id: Optional[int] = Query(default=None, ge=1),
    organization_ids: Optional[str] = Query(default=None),
    organization_contract_id: Optional[int] = Query(default=None, ge=1),
    organization_name: Optional[str] = Query(default=None),
    payment_contract_item_id: Optional[int] = Query(default=None, ge=1),
    activity_code: Optional[str] = Query(default=None),
    work_package: Optional[str] = Query(default=None),
    pms_template_code: Optional[str] = Query(default=None),
    qc_status: Optional[str] = Query(default=None),
    measurement_status: Optional[str] = Query(default=None),
    date_from: Optional[date] = Query(default=None),
    date_to: Optional[date] = Query(default=None),
    search: Optional[str] = Query(default=None),
    group_by: Optional[str] = Query(default=None),
    include_empty_boq: bool = Query(default=False),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=100, ge=1, le=5000),
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("project_control:view")),
):
    return payment_work_report(
        db,
        user,
        filters={
            "project_code": project_code,
            "discipline_code": discipline_code,
            "organization_id": organization_id,
            "organization_ids": organization_ids,
            "organization_contract_id": organization_contract_id,
            "organization_name": organization_name,
            "payment_contract_item_id": payment_contract_item_id,
            "activity_code": activity_code,
            "work_package": work_package,
            "pms_template_code": pms_template_code,
            "qc_status": qc_status,
            "measurement_status": measurement_status,
            "date_from": date_from,
            "date_to": date_to,
            "search": search,
        },
        page=page,
        page_size=page_size,
        group_by=group_by,
        include_empty_boq=include_empty_boq,
    )


@router.get("/payment-work-report.csv")
def export_payment_work_report_csv(
    project_code: Optional[str] = Query(default=None),
    discipline_code: Optional[str] = Query(default=None),
    organization_id: Optional[int] = Query(default=None, ge=1),
    organization_ids: Optional[str] = Query(default=None),
    organization_contract_id: Optional[int] = Query(default=None, ge=1),
    organization_name: Optional[str] = Query(default=None),
    payment_contract_item_id: Optional[int] = Query(default=None, ge=1),
    activity_code: Optional[str] = Query(default=None),
    work_package: Optional[str] = Query(default=None),
    pms_template_code: Optional[str] = Query(default=None),
    qc_status: Optional[str] = Query(default=None),
    measurement_status: Optional[str] = Query(default=None),
    date_from: Optional[date] = Query(default=None),
    date_to: Optional[date] = Query(default=None),
    search: Optional[str] = Query(default=None),
    group_by: Optional[str] = Query(default=None),
    include_empty_boq: bool = Query(default=False),
    db: Session = Depends(get_db),
    principal: User | PowerBiReportAccess = Depends(_payment_work_csv_report_reader),
):
    user = principal if isinstance(principal, User) else None
    bi_access = principal if isinstance(principal, PowerBiReportAccess) else None
    text = payment_work_report_csv_text(
        db,
        user,
        bi_access=bi_access,
        group_by=group_by,
        include_empty_boq=include_empty_boq,
        filters={
            "project_code": project_code,
            "discipline_code": discipline_code,
            "organization_id": organization_id,
            "organization_ids": organization_ids,
            "organization_contract_id": organization_contract_id,
            "organization_name": organization_name,
            "payment_contract_item_id": payment_contract_item_id,
            "activity_code": activity_code,
            "work_package": work_package,
            "pms_template_code": pms_template_code,
            "qc_status": qc_status,
            "measurement_status": measurement_status,
            "date_from": date_from,
            "date_to": date_to,
            "search": search,
        },
    )
    filename = f"project-control-payment-work-report-{datetime.utcnow().strftime('%Y%m%d-%H%M%S')}.csv"
    return StreamingResponse(
        BytesIO(text.encode("utf-8-sig")),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f"attachment; filename=\"{filename}\"; filename*=UTF-8''{quote(filename)}",
            "Cache-Control": "no-store",
        },
    )


@router.get("/activity-measurements/{row_id}/source-report")
def source_report(
    row_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("project_control:view")),
):
    return get_source_report(db, user, row_id)
