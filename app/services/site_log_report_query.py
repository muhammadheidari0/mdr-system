from __future__ import annotations

from datetime import date, datetime, time as dt_time
from typing import Any

from fastapi import HTTPException
from sqlalchemy import or_
from sqlalchemy.orm import Session, load_only, selectinload

from app.api.dependencies import User, apply_organization_query_filters, apply_scope_query_filters
from app.db.models import (
    Organization,
    SiteLog,
    SiteLogActivityRow,
    SiteLogEquipmentRow,
    SiteLogIssueRow,
    SiteLogManpowerRow,
    SiteLogMaterialRow,
)
from app.db.models import User as DbUser
from app.services.power_bi_tokens import PowerBiReportAccess

LOG_TYPES = {"DAILY", "WEEKLY", "SAFETY_INCIDENT"}
STATUSES = {"DRAFT", "SUBMITTED", "RETURNED", "VERIFIED"}
REPORT_SECTIONS = {"general", "manpower", "equipment", "material", "activity", "issue"}


def _norm(value: Any) -> str:
    return str(value or "").strip()


def _upper(value: Any) -> str:
    return _norm(value).upper()


def _to_day_start(value: date | datetime | None) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        row = value
    else:
        row = datetime.combine(value, dt_time.min)
    return row.replace(hour=0, minute=0, second=0, microsecond=0, tzinfo=None)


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


def _normalize_report_section(value: str | None) -> str:
    section = _norm(value or "general").lower()
    return section if section in REPORT_SECTIONS else "general"


def _report_query_options(report_section: str | None):
    section = _normalize_report_section(report_section)
    options = [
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
            SiteLog.status_code,
            SiteLog.created_at,
            SiteLog.updated_at,
        ),
        selectinload(SiteLog.organization).load_only(Organization.id, Organization.name),
    ]
    if section == "general":
        options.extend(
            [
                selectinload(SiteLog.manpower_rows),
                selectinload(SiteLog.equipment_rows),
                selectinload(SiteLog.activity_rows),
                selectinload(SiteLog.issue_rows),
                selectinload(SiteLog.attachment_rows),
                selectinload(SiteLog.attachments),
            ]
        )
    elif section == "manpower":
        options.extend([selectinload(SiteLog.manpower_rows), selectinload(SiteLog.attachments)])
    elif section == "equipment":
        options.extend([selectinload(SiteLog.equipment_rows), selectinload(SiteLog.attachments)])
    elif section == "material":
        options.extend([selectinload(SiteLog.material_rows), selectinload(SiteLog.attachments)])
    elif section == "activity":
        options.extend([selectinload(SiteLog.activity_rows), selectinload(SiteLog.attachments)])
    elif section == "issue":
        options.extend(
                [
                    selectinload(SiteLog.issue_rows)
                    .selectinload(SiteLogIssueRow.reviewed_by_user)
                    .load_only(DbUser.id, DbUser.email, DbUser.full_name),
                    selectinload(SiteLog.attachments),
                ]
            )
    return options


def site_log_report_query(
    db: Session,
    user: User | None,
    *,
    bi_access: PowerBiReportAccess | None = None,
    project_code: str | None = None,
    discipline_code: str | None = None,
    log_type: str | None = None,
    status_code: str | None = None,
    organization_id: int | None = None,
    organization_contract_id: int | None = None,
    log_date_from: date | datetime | None = None,
    log_date_to: date | datetime | None = None,
    search: str | None = None,
    report_section: str | None = None,
):
    q = db.query(SiteLog).options(*_report_query_options(report_section))
    if user is not None:
        q = apply_scope_query_filters(q, db, user, project_column=SiteLog.project_code, discipline_column=None)
        q = apply_organization_query_filters(q, db, user, organization_column=SiteLog.organization_id)
    elif bi_access is not None and bi_access.allowed_project_codes:
        q = q.filter(SiteLog.project_code.in_(bi_access.allowed_project_codes))
    if project_code:
        q = q.filter(SiteLog.project_code == _upper(project_code))
    if discipline_code:
        q = q.filter(SiteLog.discipline_code == _upper(discipline_code))
    if log_type:
        q = q.filter(SiteLog.log_type == _normalize_log_type(log_type))
    if status_code:
        q = q.filter(SiteLog.status_code == _normalize_status(status_code))
    if organization_id:
        q = q.filter(SiteLog.organization_id == int(organization_id))
    if organization_contract_id:
        q = q.filter(SiteLog.organization_contract_id == int(organization_contract_id))
    if log_date_from:
        q = q.filter(SiteLog.log_date >= _to_day_start(log_date_from))
    if log_date_to:
        d = _to_day_start(log_date_to)
        if d:
            q = q.filter(SiteLog.log_date <= d.replace(hour=23, minute=59, second=59))
    if _norm(search):
        pattern = f"%{_norm(search)}%"
        q = q.filter(
            or_(
                SiteLog.log_no.ilike(pattern),
                SiteLog.project_code.ilike(pattern),
                SiteLog.discipline_code.ilike(pattern),
                SiteLog.summary.ilike(pattern),
                SiteLog.current_work_summary.ilike(pattern),
                SiteLog.next_plan_summary.ilike(pattern),
                SiteLog.contract_number.ilike(pattern),
                SiteLog.contract_subject.ilike(pattern),
                SiteLog.contract_block.ilike(pattern),
                SiteLog.qc_summary_note.ilike(pattern),
                SiteLog.organization.has(Organization.name.ilike(pattern)),
                SiteLog.manpower_rows.any(
                    or_(
                        SiteLogManpowerRow.role_code.ilike(pattern),
                        SiteLogManpowerRow.role_label.ilike(pattern),
                        SiteLogManpowerRow.work_section_label.ilike(pattern),
                        SiteLogManpowerRow.work_block.ilike(pattern),
                        SiteLogManpowerRow.work_location.ilike(pattern),
                        SiteLogManpowerRow.work_floor.ilike(pattern),
                        SiteLogManpowerRow.note.ilike(pattern),
                    )
                ),
                SiteLog.equipment_rows.any(
                    or_(
                        SiteLogEquipmentRow.equipment_code.ilike(pattern),
                        SiteLogEquipmentRow.equipment_label.ilike(pattern),
                        SiteLogEquipmentRow.work_block.ilike(pattern),
                        SiteLogEquipmentRow.work_location.ilike(pattern),
                        SiteLogEquipmentRow.work_floor.ilike(pattern),
                        SiteLogEquipmentRow.claimed_status.ilike(pattern),
                        SiteLogEquipmentRow.verified_status.ilike(pattern),
                        SiteLogEquipmentRow.note.ilike(pattern),
                    )
                ),
                SiteLog.material_rows.any(
                    or_(
                        SiteLogMaterialRow.material_code.ilike(pattern),
                        SiteLogMaterialRow.title.ilike(pattern),
                        SiteLogMaterialRow.consumption_block.ilike(pattern),
                        SiteLogMaterialRow.consumption_location.ilike(pattern),
                        SiteLogMaterialRow.consumption_floor.ilike(pattern),
                        SiteLogMaterialRow.unit.ilike(pattern),
                        SiteLogMaterialRow.note.ilike(pattern),
                    )
                ),
                SiteLog.activity_rows.any(
                    or_(
                        SiteLogActivityRow.activity_code.ilike(pattern),
                        SiteLogActivityRow.activity_title.ilike(pattern),
                        SiteLogActivityRow.pms_step_title.ilike(pattern),
                        SiteLogActivityRow.block.ilike(pattern),
                        SiteLogActivityRow.floor.ilike(pattern),
                        SiteLogActivityRow.unit.ilike(pattern),
                        SiteLogActivityRow.activity_status.ilike(pattern),
                        SiteLogActivityRow.stop_reason.ilike(pattern),
                        SiteLogActivityRow.note.ilike(pattern),
                    )
                ),
                SiteLog.issue_rows.any(
                    or_(
                        SiteLogIssueRow.issue_type.ilike(pattern),
                        SiteLogIssueRow.description.ilike(pattern),
                        SiteLogIssueRow.responsible_party.ilike(pattern),
                        SiteLogIssueRow.status.ilike(pattern),
                        SiteLogIssueRow.note.ilike(pattern),
                        SiteLogIssueRow.review_note.ilike(pattern),
                    )
                ),
            )
        )
    return q
