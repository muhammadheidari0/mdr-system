from __future__ import annotations

from typing import Any

from fastapi import HTTPException
from sqlalchemy import inspect, or_
from sqlalchemy.orm import Session, joinedload

from app.db.models import Organization, OrganizationApprovalRoute


def _norm(value: Any) -> str:
    return str(value or "").strip()


def _upper(value: Any) -> str:
    return _norm(value).upper()


def _db_has_table(db: Session, table_name: str) -> bool:
    try:
        return bool(inspect(db.get_bind()).has_table(table_name))
    except Exception:
        return False


def _contract_block_label(block: Any | None) -> str | None:
    if not block:
        return None
    code = _norm(getattr(block, "code", None))
    name = _norm(getattr(block, "name", None))
    if code and name:
        return f"{code} - {name}"
    return code or name or None


def ensure_organization_exists(db: Session, organization_id: int | None, *, field_name: str) -> int | None:
    value = int(organization_id or 0) or None
    if value is None:
        return None
    exists = db.query(Organization.id).filter(Organization.id == value).first()
    if not exists:
        raise HTTPException(status_code=404, detail=f"{field_name} not found")
    return value


def approval_route_candidates(
    db: Session,
    *,
    contractor_org_id: int | None,
    project_code: str | None,
    organization_contract_id: int | None,
    permit_only: bool,
    comm_items_only: bool = False,
) -> list[OrganizationApprovalRoute]:
    if not _db_has_table(db, "organization_approval_routes"):
        return []
    contractor_value = int(contractor_org_id or 0) or None
    if not contractor_value:
        return []
    project_value = _upper(project_code) or None
    contract_value = int(organization_contract_id or 0) or None
    query = (
        db.query(OrganizationApprovalRoute)
        .options(
            joinedload(OrganizationApprovalRoute.approver_org),
            joinedload(OrganizationApprovalRoute.organization_contract),
        )
        .filter(
            OrganizationApprovalRoute.contractor_org_id == contractor_value,
            OrganizationApprovalRoute.is_active.is_(True),
        )
    )
    if permit_only:
        query = query.filter(OrganizationApprovalRoute.applies_to_permit_qc.is_(True))
    if comm_items_only:
        query = query.filter(OrganizationApprovalRoute.applies_to_comm_items.is_(True))
    if project_value:
        query = query.filter(
            or_(
                OrganizationApprovalRoute.project_code == project_value,
                OrganizationApprovalRoute.project_code.is_(None),
            )
        )
    if contract_value:
        query = query.filter(
            or_(
                OrganizationApprovalRoute.organization_contract_id == contract_value,
                OrganizationApprovalRoute.organization_contract_id.is_(None),
            )
        )
    rows = query.all()

    def _rank(row: OrganizationApprovalRoute) -> tuple[int, int, int, int, int]:
        exact_contract = 1 if contract_value and int(row.organization_contract_id or 0) == contract_value else 0
        exact_project = 1 if project_value and _upper(row.project_code) == project_value else 0
        default = 1 if bool(row.is_default) else 0
        return (
            exact_contract,
            exact_project,
            default,
            -int(row.sort_order or 0),
            -int(row.id or 0),
        )

    rows.sort(key=_rank, reverse=True)
    return rows


def serialize_approval_route_option(row: OrganizationApprovalRoute) -> dict[str, Any]:
    org = row.approver_org
    return {
        "id": int(row.id or 0),
        "route_id": int(row.id or 0),
        "organization_id": int(row.approver_org_id or 0),
        "approver_org_id": int(row.approver_org_id or 0),
        "code": getattr(org, "code", None),
        "name": getattr(org, "name", None),
        "org_type": getattr(org, "org_type", None),
        "project_code": row.project_code,
        "organization_contract_id": row.organization_contract_id,
        "contract_number": getattr(getattr(row, "organization_contract", None), "contract_number", None),
        "contract_block": _contract_block_label(getattr(getattr(row, "organization_contract", None), "block", None)),
        "applies_to_permit_qc": bool(row.applies_to_permit_qc),
        "applies_to_site_log": bool(row.applies_to_site_log),
        "applies_to_comm_items": bool(row.applies_to_comm_items),
        "is_default": bool(row.is_default),
        "is_active": bool(row.is_active),
        "sort_order": int(row.sort_order or 0),
    }


def dedupe_approval_route_options(rows: list[OrganizationApprovalRoute]) -> list[dict[str, Any]]:
    seen: set[int] = set()
    output: list[dict[str, Any]] = []
    for row in rows:
        approver_id = int(row.approver_org_id or 0)
        if not approver_id or approver_id in seen:
            continue
        seen.add(approver_id)
        output.append(serialize_approval_route_option(row))
    return output


def resolve_permit_approver_org_id(
    db: Session,
    *,
    contractor_org_id: int | None,
    project_code: str | None,
    organization_contract_id: int | None,
    requested_approver_org_id: int | None,
) -> int | None:
    requested_value = int(requested_approver_org_id or 0) or None
    route_table_available = _db_has_table(db, "organization_approval_routes")
    routes = approval_route_candidates(
        db,
        contractor_org_id=contractor_org_id,
        project_code=project_code,
        organization_contract_id=organization_contract_id,
        permit_only=True,
    )
    if route_table_available and int(contractor_org_id or 0) > 0 and not routes:
        raise HTTPException(
            status_code=400,
            detail="No permit approval route is defined for this contractor/project/contract.",
        )
    if requested_value:
        ensure_organization_exists(db, requested_value, field_name="approver_org_id")
        if routes and not any(int(route.approver_org_id or 0) == requested_value for route in routes):
            raise HTTPException(status_code=403, detail="Selected approver organization is not routed for this contractor.")
        return requested_value
    if routes:
        return int(routes[0].approver_org_id or 0) or None
    return None
