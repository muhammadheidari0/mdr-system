from __future__ import annotations

import json
from datetime import datetime
from typing import Any, Optional

from fastapi import HTTPException
from sqlalchemy import func, inspect, or_
from sqlalchemy.orm import Session, joinedload, selectinload

from app.core.organizations import ALL_ORG_TYPES, normalize_org_type
from app.core.redaction import redact_secrets
from app.db.models import (
    Block,
    Organization,
    OrganizationApprovalRoute,
    OrganizationContract,
    OrganizationProject,
    Project,
    SettingsAuditLog,
    User,
    WorkboardItem,
)


def _norm(value: Any) -> str:
    return str(value or "").strip()


def _upper(value: Any) -> str:
    return _norm(value).upper()


def _safe_json_dump(payload: Any) -> str:
    return json.dumps(redact_secrets(payload), ensure_ascii=False, default=str)


def _db_has_table(db: Session, table_name: str) -> bool:
    try:
        return inspect(db.get_bind()).has_table(table_name)
    except Exception:
        return False


def _audit_log(
    db: Session,
    *,
    actor: User,
    action: str,
    target_type: str,
    target_key: str | None,
    before: Any,
    after: Any,
) -> None:
    db.add(
        SettingsAuditLog(
            action=action,
            target_type=target_type,
            target_key=_norm(target_key) or None,
            actor_user_id=actor.id,
            actor_email=actor.email,
            actor_name=actor.full_name,
            before_json=_safe_json_dump(before),
            after_json=_safe_json_dump(after),
            created_at=datetime.utcnow(),
        )
    )


def _normalize_org_type_or_400(value: Optional[str]) -> str:
    key = _norm(value).lower()
    if not key:
        raise HTTPException(status_code=400, detail="org_type is required")
    if key not in ALL_ORG_TYPES:
        raise HTTPException(status_code=400, detail=f"Invalid org_type: {value}")
    return key


def _organization_sort_key(row: Organization) -> tuple[str, str, int]:
    return (_norm(row.name).lower(), _norm(row.code).lower(), int(row.id))


def _flatten_organizations(rows: list[Organization]) -> list[tuple[Organization, int]]:
    rows_by_id: dict[int, Organization] = {int(row.id): row for row in rows}
    children_map: dict[Optional[int], list[Organization]] = {}
    for row in rows:
        parent_id = int(row.parent_id) if row.parent_id is not None and int(row.parent_id) in rows_by_id else None
        children_map.setdefault(parent_id, []).append(row)

    for items in children_map.values():
        items.sort(key=_organization_sort_key)

    ordered: list[tuple[Organization, int]] = []

    def walk(parent_id: Optional[int], depth: int, trail: set[int]) -> None:
        for item in children_map.get(parent_id, []):
            item_id = int(item.id)
            if item_id in trail:
                continue
            ordered.append((item, depth))
            walk(item_id, depth + 1, trail | {item_id})

    walk(None, 0, set())

    if len(ordered) < len(rows):
        visited = {int(row.id) for row, _ in ordered}
        leftovers = [row for row in rows if int(row.id) not in visited]
        leftovers.sort(key=_organization_sort_key)
        for row in leftovers:
            ordered.append((row, 0))

    return ordered


def _build_organization_tree(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    nodes = {
        int(item["id"]): {
            **item,
            "children": [],
        }
        for item in items
    }
    roots: list[dict[str, Any]] = []
    for item in items:
        item_id = int(item["id"])
        parent_id = item.get("parent_id")
        node = nodes[item_id]
        if parent_id is not None and int(parent_id) in nodes:
            nodes[int(parent_id)]["children"].append(node)
        else:
            roots.append(node)
    return roots


def _organization_contract_block_label(block: Block | None) -> Optional[str]:
    if block is None:
        return None
    primary = "/".join(part for part in [_norm(block.project_code), _norm(block.code)] if part)
    name = _norm(getattr(block, "name_p", None)) or _norm(getattr(block, "name_e", None))
    if not primary:
        return name or None
    return f"{primary} - {name}" if name else primary


def _serialize_organization_contract(row: OrganizationContract) -> dict[str, Any]:
    block = row.block
    return {
        "id": row.id,
        "contract_number": row.contract_number,
        "subject": row.subject,
        "project_code": block.project_code if block else None,
        "block_id": row.block_id,
        "block_ids": [int(row.block_id)] if row.block_id else [],
        "block_code": block.code if block else None,
        "block_project_code": block.project_code if block else None,
        "block_label": _organization_contract_block_label(block),
        "sort_order": row.sort_order,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


def _serialize_organization_project(row: OrganizationProject) -> dict[str, Any]:
    project = row.project
    project_code = _upper(row.project_code)
    return {
        "id": int(row.id or 0),
        "organization_id": int(row.organization_id or 0),
        "project_code": project_code,
        "code": project_code,
        "project_name": _norm(getattr(project, "name_e", None)) or _norm(getattr(project, "name_p", None)) or project_code,
        "name_e": _norm(getattr(project, "name_e", None)) or None,
        "name_p": _norm(getattr(project, "name_p", None)) or None,
        "sort_order": int(row.sort_order or 0),
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


def _serialize_organization_approval_route(row: OrganizationApprovalRoute) -> dict[str, Any]:
    approver = row.approver_org
    contract = row.organization_contract
    return {
        "id": int(row.id or 0),
        "contractor_org_id": int(row.contractor_org_id or 0),
        "approver_org_id": int(row.approver_org_id or 0),
        "approver_org_code": _norm(getattr(approver, "code", None)) or None,
        "approver_org_name": _norm(getattr(approver, "name", None)) or None,
        "approver_org_type": _norm(getattr(approver, "org_type", None)) or None,
        "project_code": _upper(row.project_code) or None,
        "organization_contract_id": int(row.organization_contract_id or 0) or None,
        "contract_number": _norm(getattr(contract, "contract_number", None)) or None,
        "applies_to_permit_qc": bool(row.applies_to_permit_qc),
        "applies_to_site_log": bool(row.applies_to_site_log),
        "applies_to_comm_items": bool(row.applies_to_comm_items),
        "is_default": bool(row.is_default),
        "is_active": bool(row.is_active),
        "sort_order": int(row.sort_order or 0),
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


def _serialize_organization_snapshot(row: Organization | None) -> dict[str, Any] | None:
    if row is None:
        return None
    contracts = [
        _serialize_organization_contract(contract)
        for contract in sorted(
            list(row.contracts or []),
            key=lambda item: (int(item.sort_order or 0), int(item.id or 0)),
        )
    ]
    approval_routes = [
        _serialize_organization_approval_route(route)
        for route in sorted(
            list(row.__dict__.get("approval_routes_as_contractor", []) or []),
            key=lambda item: (not bool(item.is_active), int(item.sort_order or 0), int(item.id or 0)),
        )
    ]
    projects = [
        _serialize_organization_project(link)
        for link in sorted(
            list(row.__dict__.get("project_links", []) or []),
            key=lambda item: (int(item.sort_order or 0), int(item.id or 0)),
        )
    ]
    return {
        "id": row.id,
        "code": row.code,
        "name": row.name,
        "org_type": row.org_type,
        "parent_id": row.parent_id,
        "is_active": bool(row.is_active),
        "contracts": contracts,
        "contracts_count": len(contracts),
        "project_codes": [item["project_code"] for item in projects if item.get("project_code")],
        "projects": projects,
        "projects_count": len(projects),
        "approval_routes": approval_routes,
        "approval_routes_count": len(approval_routes),
    }


def _serialize_organization_list_item(
    row: Organization,
    *,
    parent: Organization | None,
    depth: int,
    users_count: dict[int, int],
    children_count: dict[int, int],
) -> dict[str, Any]:
    snapshot = _serialize_organization_snapshot(row) or {}
    snapshot.update(
        {
            "parent_code": parent.code if parent else None,
            "parent_name": parent.name if parent else None,
            "created_at": row.created_at.isoformat() if row.created_at else None,
            "users_count": users_count.get(int(row.id), 0),
            "children_count": children_count.get(int(row.id), 0),
            "depth": int(depth),
        }
    )
    return snapshot


def _organization_load_options() -> list[Any]:
    options: list[Any] = [
        joinedload(Organization.contracts).joinedload(OrganizationContract.block),
        selectinload(Organization.project_links).joinedload(OrganizationProject.project),
    ]
    if _APPROVAL_ROUTES_ENABLED:
        options.extend(
            [
                selectinload(Organization.approval_routes_as_contractor).joinedload(OrganizationApprovalRoute.approver_org),
                selectinload(Organization.approval_routes_as_contractor).joinedload(OrganizationApprovalRoute.organization_contract),
            ]
        )
    return options


_APPROVAL_ROUTES_ENABLED = True


def _query_with_filters(
    db: Session,
    *,
    include_inactive: bool,
    search: Optional[str],
    org_type: Optional[str],
    status: Optional[str],
):
    q = db.query(Organization)
    if not include_inactive:
        q = q.filter(Organization.is_active == True)
    type_value = normalize_org_type(org_type)
    if type_value:
        if type_value not in ALL_ORG_TYPES:
            raise HTTPException(status_code=400, detail=f"Invalid org_type: {org_type}")
        q = q.filter(Organization.org_type == type_value)
    status_value = _norm(status).lower()
    if status_value == "active":
        q = q.filter(Organization.is_active == True)
    elif status_value == "inactive":
        q = q.filter(Organization.is_active == False)
    elif status_value:
        raise HTTPException(status_code=400, detail=f"Invalid status: {status}")
    search_value = _norm(search)
    if search_value:
        pattern = f"%{search_value}%"
        q = q.filter(
            or_(
                Organization.code.ilike(pattern),
                Organization.name.ilike(pattern),
            )
        )
    return q


def _counts(db: Session) -> tuple[dict[int, int], dict[int, int]]:
    users_count = {
        int(org_id): int(count)
        for org_id, count in (
            db.query(User.organization_id, func.count(User.id))
            .group_by(User.organization_id)
            .all()
        )
        if org_id is not None
    }
    children_count = {
        int(parent_id): int(count)
        for parent_id, count in (
            db.query(Organization.parent_id, func.count(Organization.id))
            .group_by(Organization.parent_id)
            .all()
        )
        if parent_id is not None
    }
    return users_count, children_count


def list_organizations(
    db: Session,
    *,
    include_inactive: bool = False,
    tree: bool = False,
    page: Optional[int] = None,
    page_size: Optional[int] = None,
    search: Optional[str] = None,
    org_type: Optional[str] = None,
    status: Optional[str] = None,
) -> dict[str, Any]:
    global _APPROVAL_ROUTES_ENABLED
    _APPROVAL_ROUTES_ENABLED = _db_has_table(db, "organization_approval_routes")

    pagination_requested = page is not None or page_size is not None
    if not pagination_requested:
        org_query = db.query(Organization).options(*_organization_load_options())
        all_rows = org_query.order_by(Organization.id.asc()).all()
        parent_lookup = {int(row.id): row for row in all_rows}
        rows = [row for row in all_rows if include_inactive or bool(row.is_active)]
        users_count, children_count = _counts(db)
        items = [
            _serialize_organization_list_item(
                row,
                parent=parent_lookup.get(int(row.parent_id)) if row.parent_id is not None else None,
                depth=depth,
                users_count=users_count,
                children_count=children_count,
            )
            for row, depth in _flatten_organizations(rows)
        ]
        payload: dict[str, Any] = {"ok": True, "count": len(items), "items": items}
        if tree:
            payload["tree"] = _build_organization_tree(items)
        return payload

    effective_page = max(1, int(page or 1))
    effective_page_size = min(200, max(1, int(page_size or 25)))
    filtered_query = _query_with_filters(
        db,
        include_inactive=include_inactive,
        search=search,
        org_type=org_type,
        status=status,
    )
    total = int(filtered_query.count())
    total_pages = max(1, (total + effective_page_size - 1) // effective_page_size)
    effective_page = min(effective_page, total_pages) if total else 1
    offset = (effective_page - 1) * effective_page_size

    rows = (
        filtered_query
        .options(*_organization_load_options())
        .order_by(Organization.name.asc(), Organization.code.asc(), Organization.id.asc())
        .offset(offset)
        .limit(effective_page_size)
        .all()
    )
    all_parents = {int(row.id): row for row in db.query(Organization).all()}
    parent_lookup = all_parents
    users_count, children_count = _counts(db)
    items = [
        _serialize_organization_list_item(
            row,
            parent=parent_lookup.get(int(row.parent_id)) if row.parent_id is not None else None,
            depth=_depth_for(row, all_parents),
            users_count=users_count,
            children_count=children_count,
        )
        for row in rows
    ]
    payload = {
        "ok": True,
        "count": len(items),
        "items": items,
        "pagination": {
            "total": total,
            "page": effective_page,
            "page_size": effective_page_size,
            "total_pages": total_pages,
            "count": len(items),
            "has_prev": effective_page > 1,
            "has_next": effective_page < total_pages,
        },
    }
    if tree:
        payload["tree"] = _build_organization_tree(items)
    return payload


def _depth_for(row: Organization, lookup: dict[int, Organization]) -> int:
    depth = 0
    probe_id = int(row.parent_id) if row.parent_id is not None else None
    visited: set[int] = set()
    while probe_id is not None and probe_id not in visited:
        visited.add(probe_id)
        parent = lookup.get(probe_id)
        if parent is None:
            break
        depth += 1
        probe_id = int(parent.parent_id) if parent.parent_id is not None else None
    return depth


def _normalize_organization_contracts_or_400(
    payload_contracts: Optional[list[Any]],
    db: Session,
) -> tuple[list[dict[str, Any]], dict[int, Block]]:
    normalized: list[dict[str, Any]] = []
    block_ids: set[int] = set()
    project_codes: set[str] = set()

    for index, item in enumerate(payload_contracts or []):
        contract_number = _norm(getattr(item, "contract_number", None))
        subject = _norm(getattr(item, "subject", None))
        project_code = _upper(getattr(item, "project_code", None)) or None
        raw_block_ids = list(getattr(item, "block_ids", None) or [])
        block_id_raw = getattr(item, "block_id", None)
        if block_id_raw is not None:
            raw_block_ids.insert(0, block_id_raw)
        item_block_ids: list[int] = []
        seen_block_ids: set[int] = set()
        for raw_block_id in raw_block_ids:
            block_id = int(raw_block_id or 0)
            if block_id <= 0 or block_id in seen_block_ids:
                continue
            seen_block_ids.add(block_id)
            item_block_ids.append(block_id)

        if not contract_number and not subject and not item_block_ids and project_code is None:
            continue
        if not contract_number:
            raise HTTPException(status_code=400, detail=f"Contract #{index + 1}: contract_number is required")
        if not subject:
            raise HTTPException(status_code=400, detail=f"Contract #{index + 1}: subject is required")

        if project_code:
            project_codes.add(project_code)
        if not item_block_ids:
            normalized.append(
                {
                    "id": int(getattr(item, "id", None)) if getattr(item, "id", None) is not None else None,
                    "contract_number": contract_number,
                    "subject": subject,
                    "project_code": project_code,
                    "block_id": None,
                    "sort_order": len(normalized),
                }
            )
            continue

        for block_index, block_id in enumerate(item_block_ids):
            normalized.append(
                {
                    "id": int(getattr(item, "id", None)) if block_index == 0 and getattr(item, "id", None) is not None else None,
                    "contract_number": contract_number,
                    "subject": subject,
                    "project_code": project_code,
                    "block_id": block_id,
                    "sort_order": len(normalized),
                }
            )
            block_ids.add(block_id)

    if project_codes:
        existing_projects = {
            _upper(code)
            for (code,) in db.query(Project.code).filter(Project.code.in_(sorted(project_codes))).all()
        }
        missing_projects = sorted(project_codes - existing_projects)
        if missing_projects:
            raise HTTPException(
                status_code=400,
                detail=f"Project not found for contract(s): {', '.join(missing_projects)}",
            )

    block_lookup: dict[int, Block] = {}
    if block_ids:
        block_lookup = {
            int(block.id): block
            for block in db.query(Block).filter(Block.id.in_(sorted(block_ids))).all()
        }
        missing_ids = sorted(block_ids - set(block_lookup))
        if missing_ids:
            raise HTTPException(
                status_code=400,
                detail=f"Block not found for contract(s): {', '.join(str(item) for item in missing_ids)}",
            )
        for item in normalized:
            block_id = item.get("block_id")
            project_code = _upper(item.get("project_code")) or None
            if not block_id or not project_code:
                continue
            block = block_lookup.get(int(block_id))
            if block and _upper(block.project_code) != project_code:
                raise HTTPException(
                    status_code=400,
                    detail=(
                        f"Contract #{int(item.get('sort_order') or 0) + 1}: "
                        f"block {block.code} belongs to project {block.project_code}, not {project_code}"
                    ),
                )

    return normalized, block_lookup


def _sync_organization_contracts(
    row: Organization,
    *,
    contracts_payload: list[dict[str, Any]],
    block_lookup: dict[int, Block],
) -> None:
    existing_by_id = {
        int(contract.id): contract
        for contract in list(row.contracts or [])
        if contract.id is not None
    }
    next_contracts: list[OrganizationContract] = []

    for item in contracts_payload:
        contract_id = item.get("id")
        contract = existing_by_id.get(int(contract_id)) if contract_id is not None else None
        if contract_id is not None and contract is None:
            raise HTTPException(status_code=400, detail=f"Organization contract not found: {contract_id}")
        if contract is None:
            contract = OrganizationContract()

        contract.contract_number = item["contract_number"]
        contract.subject = item["subject"]
        contract.block_id = item["block_id"]
        contract.block = block_lookup.get(item["block_id"]) if item["block_id"] is not None else None
        contract.sort_order = int(item["sort_order"])
        next_contracts.append(contract)

    row.contracts[:] = next_contracts


def _normalize_organization_project_codes_or_400(payload_project_codes: Optional[list[Any]], db: Session) -> list[str]:
    normalized: list[str] = []
    seen: set[str] = set()
    for raw_code in payload_project_codes or []:
        code = _upper(raw_code)
        if not code or code in seen:
            continue
        seen.add(code)
        normalized.append(code)

    if not normalized:
        return []

    existing = {_upper(code) for (code,) in db.query(Project.code).filter(Project.code.in_(normalized)).all()}
    missing = [code for code in normalized if code not in existing]
    if missing:
        raise HTTPException(status_code=400, detail=f"Project not found for organization scope(s): {', '.join(missing)}")
    return normalized


def _validate_employer_project_uniqueness(
    db: Session,
    *,
    organization_id: int | None,
    org_type: str,
    project_codes: list[str],
) -> None:
    if org_type != "employer" or not project_codes:
        return

    query = (
        db.query(OrganizationProject.project_code, Organization.code, Organization.name)
        .join(Organization, Organization.id == OrganizationProject.organization_id)
        .filter(Organization.org_type == "employer")
        .filter(OrganizationProject.project_code.in_(project_codes))
    )
    if organization_id:
        query = query.filter(Organization.id != int(organization_id))
    conflicts = query.order_by(OrganizationProject.project_code.asc(), Organization.name.asc()).all()
    if not conflicts:
        return

    details = []
    for project_code, org_code, org_name in conflicts:
        label = " - ".join(part for part in [_upper(project_code), _norm(org_name) or _norm(org_code)] if part)
        details.append(label or _upper(project_code))
    raise HTTPException(
        status_code=409,
        detail=(
            "Employer project already assigned. "
            f"Each project can be linked to only one employer: {', '.join(details)}"
        ),
    )


def _sync_organization_projects(row: Organization, *, project_codes: list[str]) -> None:
    existing_by_code = {
        _upper(link.project_code): link
        for link in list(getattr(row, "project_links", []) or [])
        if _upper(link.project_code)
    }
    next_links: list[OrganizationProject] = []
    for index, project_code in enumerate(project_codes):
        link = existing_by_code.get(project_code)
        if link is None:
            link = OrganizationProject(project_code=project_code)
        link.project_code = project_code
        link.sort_order = index
        next_links.append(link)
    row.project_links[:] = next_links


def _normalize_organization_approval_routes_or_400(payload_routes: Optional[list[Any]], db: Session) -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    project_codes: set[str] = set()
    approver_ids: set[int] = set()
    contract_ids: set[int] = set()

    for index, item in enumerate(payload_routes or []):
        approver_org_id = int(getattr(item, "approver_org_id", None) or 0)
        if approver_org_id <= 0:
            raise HTTPException(status_code=400, detail=f"Approval route #{index + 1}: approver_org_id is required")
        project_code = _upper(getattr(item, "project_code", None)) or None
        contract_id = int(getattr(item, "organization_contract_id", None) or 0) or None
        if project_code:
            project_codes.add(project_code)
        if contract_id:
            contract_ids.add(contract_id)
        approver_ids.add(approver_org_id)
        normalized.append(
            {
                "id": int(getattr(item, "id", None)) if getattr(item, "id", None) is not None else None,
                "approver_org_id": approver_org_id,
                "project_code": project_code,
                "organization_contract_id": contract_id,
                "applies_to_permit_qc": bool(getattr(item, "applies_to_permit_qc", False)),
                "applies_to_site_log": bool(getattr(item, "applies_to_site_log", False)),
                "applies_to_comm_items": bool(getattr(item, "applies_to_comm_items", False)),
                "is_default": bool(getattr(item, "is_default", False)),
                "is_active": bool(getattr(item, "is_active", True)),
                "sort_order": int(getattr(item, "sort_order", None) or index),
            }
        )

    if project_codes:
        existing = {_upper(code) for (code,) in db.query(Project.code).filter(Project.code.in_(sorted(project_codes))).all()}
        missing = sorted(project_codes - existing)
        if missing:
            raise HTTPException(status_code=400, detail=f"Project not found for approval route(s): {', '.join(missing)}")

    if approver_ids:
        existing = {int(org_id) for (org_id,) in db.query(Organization.id).filter(Organization.id.in_(sorted(approver_ids))).all()}
        missing = sorted(approver_ids - existing)
        if missing:
            raise HTTPException(
                status_code=400,
                detail=f"Approver organization not found for route(s): {', '.join(str(item) for item in missing)}",
            )

    if contract_ids:
        existing = {
            int(contract_id)
            for (contract_id,) in db.query(OrganizationContract.id)
            .filter(OrganizationContract.id.in_(sorted(contract_ids)))
            .all()
        }
        missing = sorted(contract_ids - existing)
        if missing:
            raise HTTPException(
                status_code=400,
                detail=f"Organization contract not found for approval route(s): {', '.join(str(item) for item in missing)}",
            )

    return normalized


def _sync_organization_approval_routes(row: Organization, *, routes_payload: list[dict[str, Any]]) -> None:
    row_id = int(row.id or 0)
    if row_id <= 0:
        raise HTTPException(status_code=400, detail="Organization must be saved before approval routes can be synced")

    contract_ids_for_org = {
        int(contract.id)
        for contract in list(getattr(row, "contracts", []) or [])
        if contract.id is not None
    }
    existing_by_id = {
        int(route.id): route
        for route in list(getattr(row, "approval_routes_as_contractor", []) or [])
        if route.id is not None
    }
    next_routes: list[OrganizationApprovalRoute] = []
    seen_scope: set[tuple[int, str, int]] = set()

    for item in routes_payload:
        contract_id = int(item.get("organization_contract_id") or 0) or None
        if contract_id is not None and contract_id not in contract_ids_for_org:
            raise HTTPException(status_code=400, detail=f"Approval route contract does not belong to organization: {contract_id}")
        scope = (int(item["approver_org_id"]), _upper(item.get("project_code")) or "", int(contract_id or 0))
        if scope in seen_scope:
            raise HTTPException(status_code=409, detail="Duplicate approval route scope in payload")
        seen_scope.add(scope)

        route_id = item.get("id")
        route = existing_by_id.get(int(route_id)) if route_id is not None else None
        if route_id is not None and route is None:
            raise HTTPException(status_code=400, detail=f"Approval route not found: {route_id}")
        if route is None:
            route = OrganizationApprovalRoute(contractor_org_id=row_id, created_at=datetime.utcnow())

        route.contractor_org_id = row_id
        route.approver_org_id = int(item["approver_org_id"])
        route.project_code = _upper(item.get("project_code")) or None
        route.organization_contract_id = contract_id
        route.applies_to_permit_qc = bool(item.get("applies_to_permit_qc"))
        route.applies_to_site_log = bool(item.get("applies_to_site_log"))
        route.applies_to_comm_items = bool(item.get("applies_to_comm_items"))
        route.is_default = bool(item.get("is_default"))
        route.is_active = bool(item.get("is_active"))
        route.sort_order = int(item.get("sort_order") or 0)
        route.updated_at = datetime.utcnow()
        next_routes.append(route)

    row.approval_routes_as_contractor[:] = next_routes


def upsert_organization(db: Session, payload: Any, *, actor: User) -> dict[str, Any]:
    code = _upper(payload.code)
    name = _norm(payload.name)
    org_type = _normalize_org_type_or_400(payload.org_type)
    parent_id = int(payload.parent_id) if payload.parent_id is not None else None
    payload_fields = payload.model_fields_set if hasattr(payload, "model_fields_set") else getattr(payload, "__fields_set__", set())
    project_codes_provided = "project_codes" in payload_fields
    contracts_provided = "contracts" in payload_fields
    approval_routes_provided = "approval_routes" in payload_fields
    project_codes_payload: Optional[list[str]] = None
    contracts_payload: Optional[list[dict[str, Any]]] = None
    approval_routes_payload: Optional[list[dict[str, Any]]] = None
    block_lookup: dict[int, Block] = {}

    if not code:
        raise HTTPException(status_code=400, detail="code is required")
    if not name:
        raise HTTPException(status_code=400, detail="name is required")
    if project_codes_provided:
        project_codes_payload = _normalize_organization_project_codes_or_400(payload.project_codes, db)
    if contracts_provided:
        contracts_payload, block_lookup = _normalize_organization_contracts_or_400(payload.contracts, db)
    if approval_routes_provided:
        if not _db_has_table(db, "organization_approval_routes"):
            if payload.approval_routes:
                raise HTTPException(status_code=503, detail="Approval routes table is not migrated yet.")
            approval_routes_provided = False
        else:
            approval_routes_payload = _normalize_organization_approval_routes_or_400(payload.approval_routes, db)

    row = None
    if payload.id is not None:
        row = (
            db.query(Organization)
            .options(*_organization_load_options())
            .filter(Organization.id == int(payload.id))
            .first()
        )
        if not row:
            raise HTTPException(status_code=404, detail=f"Organization not found: {payload.id}")
    if row is None:
        row = (
            db.query(Organization)
            .options(*_organization_load_options())
            .filter(Organization.code == code)
            .first()
        )

    parent = None
    if parent_id is not None:
        parent = db.query(Organization).filter(Organization.id == parent_id).first()
        if not parent:
            raise HTTPException(status_code=400, detail=f"Parent organization not found: {parent_id}")

    if row is not None and parent is not None:
        if int(row.id) == int(parent.id):
            raise HTTPException(status_code=400, detail="Organization cannot be its own parent")
        probe_id: Optional[int] = int(parent.id)
        visited: set[int] = set()
        while probe_id is not None and probe_id not in visited:
            if probe_id == int(row.id):
                raise HTTPException(status_code=400, detail="Invalid parent_id: cycle detected in organization hierarchy")
            visited.add(probe_id)
            probe_id = db.query(Organization.parent_id).filter(Organization.id == probe_id).scalar()

    duplicate = db.query(Organization).filter(Organization.code == code)
    if row is not None:
        duplicate = duplicate.filter(Organization.id != int(row.id))
    if duplicate.first():
        raise HTTPException(status_code=409, detail=f"Organization code already exists: {code}")

    effective_project_codes = project_codes_payload
    if effective_project_codes is None and row is not None:
        effective_project_codes = [
            _upper(link.project_code)
            for link in sorted(
                getattr(row, "project_links", []) or [],
                key=lambda item: (int(item.sort_order or 0), _upper(item.project_code)),
            )
            if _upper(link.project_code)
        ]
    if effective_project_codes is not None:
        _validate_employer_project_uniqueness(
            db,
            organization_id=int(row.id) if row is not None and row.id is not None else None,
            org_type=org_type,
            project_codes=effective_project_codes,
        )

    before = _serialize_organization_snapshot(row)
    if row:
        row.code = code
        row.name = name
        row.org_type = org_type
        row.parent_id = parent_id
        row.is_active = bool(payload.is_active)
    else:
        row = Organization(code=code, name=name, org_type=org_type, parent_id=parent_id, is_active=bool(payload.is_active))
        db.add(row)

    if contracts_payload is not None:
        _sync_organization_contracts(row, contracts_payload=contracts_payload, block_lookup=block_lookup)
    if project_codes_payload is not None:
        _sync_organization_projects(row, project_codes=project_codes_payload)

    db.flush()
    if approval_routes_payload is not None:
        _sync_organization_approval_routes(row, routes_payload=approval_routes_payload)
        db.flush()
    after = _serialize_organization_snapshot(row)
    _audit_log(
        db,
        actor=actor,
        action="organization.upsert",
        target_type="organization",
        target_key=code,
        before=before,
        after=after,
    )
    db.commit()
    return {
        "ok": True,
        "message": "Organization upserted",
        "id": after["id"] if after else None,
        "code": after["code"] if after else code,
        "item": after,
    }


def delete_organization(db: Session, payload: Any, *, actor: User) -> dict[str, Any]:
    if payload.id is None and not _norm(payload.code):
        raise HTTPException(status_code=400, detail="id or code is required")

    row = None
    if payload.id is not None:
        row = (
            db.query(Organization)
            .options(*_organization_load_options())
            .filter(Organization.id == int(payload.id))
            .first()
        )
    if row is None and _norm(payload.code):
        row = (
            db.query(Organization)
            .options(*_organization_load_options())
            .filter(Organization.code == _upper(payload.code))
            .first()
        )
    if row is None:
        return {"ok": True, "message": "Organization not found (noop)"}

    code = _upper(row.code)
    if code == "SYSTEM_ROOT":
        raise HTTPException(status_code=409, detail="SYSTEM_ROOT is protected and cannot be deleted")

    children_count = db.query(Organization).filter(Organization.parent_id == int(row.id)).count()
    users_count = db.query(User).filter(User.organization_id == int(row.id)).count()
    workboard_count = db.query(WorkboardItem).filter(WorkboardItem.organization_id == int(row.id)).count()
    dependencies = {
        "children": int(children_count),
        "users": int(users_count),
        "workboard_items": int(workboard_count),
    }

    before = _serialize_organization_snapshot(row)
    if payload.hard_delete:
        if children_count > 0 or users_count > 0 or workboard_count > 0:
            raise HTTPException(
                status_code=409,
                detail=(
                    "Cannot hard delete organization with dependencies. "
                    f"children={children_count}, users={users_count}, workboard_items={workboard_count}"
                ),
            )
        _audit_log(
            db,
            actor=actor,
            action="organization.delete.hard",
            target_type="organization",
            target_key=code,
            before=before,
            after=None,
        )
        db.delete(row)
        db.commit()
        return {"ok": True, "message": "Organization deleted", "id": row.id, "code": code}

    row.is_active = False
    after = _serialize_organization_snapshot(row)
    _audit_log(
        db,
        actor=actor,
        action="organization.delete.soft",
        target_type="organization",
        target_key=code,
        before=before,
        after=after,
    )
    db.commit()
    return {
        "ok": True,
        "message": "Organization disabled",
        "id": row.id,
        "code": code,
        "dependencies": dependencies,
    }
