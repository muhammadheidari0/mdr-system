from __future__ import annotations

import json
import re
from datetime import datetime
from typing import Any

from fastapi import HTTPException
from sqlalchemy import and_, or_
from sqlalchemy.orm import Session, selectinload

from app.db.models import (
    Organization,
    OrganizationContract,
    PaymentContractItem,
    PermitQcPermit,
    PermitQcPermitActivityScope,
    PermitQcPermitEvent,
    Project,
    SiteLogActivityCatalog,
    SiteLogActivityPaymentItem,
    SiteLogActivityPmsMapping,
    SiteLogActivityPmsStep,
    SiteLogPmsTemplate,
)
from app.services.site_log_activity_catalog import serialize_activity_catalog_row


TERMINAL_PERMIT_STATUSES = {"APPROVED", "REJECTED", "CANCELLED"}


def _norm(value: Any) -> str:
    return str(value or "").strip()


def _upper(value: Any) -> str:
    return _norm(value).upper()


def _as_int(value: Any) -> int | None:
    try:
        number = int(value or 0)
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def _is_blank(column):
    return or_(column.is_(None), column == "")


def _optional_equal(column, value: Any):
    text = _norm(value)
    if not text:
        return None
    return or_(_is_blank(column), column == text, column == _upper(text))


def _display_value_tokens(
    value: Any,
    *,
    include_single_letter_codes: bool = False,
    include_floor_number_codes: bool = False,
) -> list[str]:
    text = _norm(value)
    if not text:
        return []

    tokens: set[str] = {text, _upper(text)}
    for separator in (" - ", " – ", " — ", " / ", " | "):
        if separator in text:
            code_part = _norm(text.split(separator, 1)[0])
            if code_part:
                tokens.add(code_part)
                tokens.add(_upper(code_part))
            break

    code_pattern = r"[A-Za-z]+\d*" if include_single_letter_codes else r"[A-Za-z]+\d+"
    for match in re.finditer(code_pattern, text):
        token = _norm(match.group(0))
        if token:
            tokens.add(token)
            tokens.add(_upper(token))

    if include_floor_number_codes:
        for match in re.finditer(r"\d+", text):
            number = _norm(match.group(0))
            if number:
                tokens.add(number)
                tokens.add(f"L{number}")

    return sorted(tokens, key=lambda item: (len(item), item))


def _optional_equal_display(column, value: Any, *, include_single_letter_codes: bool = False):
    tokens = _display_value_tokens(
        value,
        include_single_letter_codes=include_single_letter_codes,
        include_floor_number_codes=True,
    )
    if not tokens:
        return None
    return or_(_is_blank(column), *(column == token for token in tokens))


def _candidate_options():
    return (
        selectinload(SiteLogActivityCatalog.project).load_only(Project.code, Project.name_e, Project.name_p),
        selectinload(SiteLogActivityCatalog.organization).load_only(Organization.id, Organization.name, Organization.org_type),
        selectinload(SiteLogActivityCatalog.organization_contract).load_only(
            OrganizationContract.id,
            OrganizationContract.contract_number,
            OrganizationContract.subject,
            OrganizationContract.organization_id,
        ),
        selectinload(SiteLogActivityCatalog.payment_contract_item).load_only(
            PaymentContractItem.id,
            PaymentContractItem.item_code,
            PaymentContractItem.title,
            PaymentContractItem.unit,
            PaymentContractItem.unit_rate,
        ),
        selectinload(SiteLogActivityCatalog.payment_item_links)
        .selectinload(SiteLogActivityPaymentItem.payment_contract_item)
        .load_only(
            PaymentContractItem.id,
            PaymentContractItem.project_code,
            PaymentContractItem.organization_id,
            PaymentContractItem.organization_contract_id,
            PaymentContractItem.item_code,
            PaymentContractItem.title,
            PaymentContractItem.unit,
            PaymentContractItem.contract_quantity,
            PaymentContractItem.unit_rate,
            PaymentContractItem.is_active,
        ),
        selectinload(SiteLogActivityCatalog.pms_mapping)
        .load_only(
            SiteLogActivityPmsMapping.id,
            SiteLogActivityPmsMapping.template_id,
            SiteLogActivityPmsMapping.template_code,
            SiteLogActivityPmsMapping.template_title,
            SiteLogActivityPmsMapping.snapshot_version,
        )
        .selectinload(SiteLogActivityPmsMapping.template)
        .load_only(SiteLogPmsTemplate.id, SiteLogPmsTemplate.code, SiteLogPmsTemplate.title, SiteLogPmsTemplate.version),
        selectinload(SiteLogActivityCatalog.pms_mapping)
        .selectinload(SiteLogActivityPmsMapping.steps)
        .load_only(
            SiteLogActivityPmsStep.id,
            SiteLogActivityPmsStep.step_code,
            SiteLogActivityPmsStep.step_title,
            SiteLogActivityPmsStep.weight_pct,
            SiteLogActivityPmsStep.sort_order,
            SiteLogActivityPmsStep.is_active,
        ),
    )


def _candidate_query(db: Session, permit: PermitQcPermit):
    query = (
        db.query(SiteLogActivityCatalog)
        .options(*_candidate_options())
        .filter(SiteLogActivityCatalog.is_active.is_(True))
    )

    project_code = _upper(getattr(permit, "project_code", None))
    if project_code:
        query = query.filter(SiteLogActivityCatalog.project_code == project_code)

    organization_id = _as_int(getattr(permit, "contractor_org_id", None)) or _as_int(
        getattr(permit, "organization_id", None)
    )
    if organization_id:
        query = query.filter(
            or_(SiteLogActivityCatalog.organization_id.is_(None), SiteLogActivityCatalog.organization_id == organization_id)
        )

    contract_id = _as_int(getattr(permit, "organization_contract_id", None))
    if contract_id:
        query = query.filter(
            or_(
                SiteLogActivityCatalog.organization_contract_id.is_(None),
                SiteLogActivityCatalog.organization_contract_id == contract_id,
            )
        )

    work_filter = _optional_equal(SiteLogActivityCatalog.work_package, getattr(permit, "work_package", None))
    if work_filter is not None:
        query = query.filter(work_filter)

    floor_filter = _optional_equal_display(SiteLogActivityCatalog.floor, getattr(permit, "floor_label", None))
    if floor_filter is not None:
        query = query.filter(floor_filter)

    block = _norm(getattr(permit, "wall_name", None)) or _norm(getattr(permit, "contract_block", None))
    if block:
        block_tokens = _display_value_tokens(block, include_single_letter_codes=True)
        block_clauses = [
            and_(_is_blank(SiteLogActivityCatalog.default_location), _is_blank(SiteLogActivityCatalog.direction_location))
        ]
        for token in block_tokens:
            if len(token) <= 2:
                block_clauses.extend(
                    [
                        SiteLogActivityCatalog.default_location == token,
                        SiteLogActivityCatalog.direction_location == token,
                    ]
                )
                continue
            pattern = f"%{token}%"
            block_clauses.extend(
                [
                    SiteLogActivityCatalog.default_location.ilike(pattern),
                    SiteLogActivityCatalog.direction_location.ilike(pattern),
                ]
            )
        query = query.filter(
            or_(*block_clauses)
        )

    return query.order_by(
        SiteLogActivityCatalog.sort_order.asc(),
        SiteLogActivityCatalog.activity_code.asc(),
        SiteLogActivityCatalog.id.asc(),
    )


def _candidate_rows(db: Session, permit: PermitQcPermit) -> list[SiteLogActivityCatalog]:
    return list(_candidate_query(db, permit).limit(1000).all())


def _snapshot_scope(permit: PermitQcPermit, activity: SiteLogActivityCatalog) -> PermitQcPermitActivityScope:
    payload = serialize_activity_catalog_row(activity)
    return PermitQcPermitActivityScope(
        permit_id=int(permit.id),
        activity_catalog_id=int(activity.id),
        activity_code=_upper(activity.activity_code),
        activity_title=_norm(activity.activity_title) or None,
        project_code=_upper(activity.project_code) or _upper(getattr(permit, "project_code", None)) or None,
        organization_id=_as_int(activity.organization_id),
        organization_contract_id=_as_int(activity.organization_contract_id),
        work_package=_norm(activity.work_package) or _norm(getattr(permit, "work_package", None)) or None,
        block_label=_norm(activity.default_location)
        or _norm(activity.direction_location)
        or _norm(getattr(permit, "wall_name", None))
        or _norm(getattr(permit, "contract_block", None))
        or None,
        floor_label=_norm(activity.floor) or _norm(getattr(permit, "floor_label", None)) or None,
        default_unit=_norm(activity.default_unit) or _norm(payload.get("payment_unit")) or None,
        default_quantity=float(activity.default_quantity) if activity.default_quantity is not None else None,
        default_location=_norm(activity.default_location) or None,
        direction_location=_norm(activity.direction_location) or None,
    )


def _existing_scopes(db: Session, permit_id: int) -> list[PermitQcPermitActivityScope]:
    return (
        db.query(PermitQcPermitActivityScope)
        .filter(PermitQcPermitActivityScope.permit_id == int(permit_id))
        .order_by(PermitQcPermitActivityScope.id.asc())
        .all()
    )


def _serialize_scope_row(
    activity: SiteLogActivityCatalog,
    scope: PermitQcPermitActivityScope | None,
    *,
    permit: PermitQcPermit,
    module_key: str,
    permit_status: str,
) -> dict[str, Any]:
    payload = serialize_activity_catalog_row(activity)
    permit_block = _norm(getattr(permit, "wall_name", None)) or _norm(getattr(permit, "contract_block", None))
    location_label = _norm(payload.get("default_location"))
    direction_label = _norm(payload.get("direction_location"))
    block_label = permit_block or _norm(getattr(scope, "block_label", None)) or location_label or direction_label
    contractor_selected = bool(getattr(scope, "contractor_selected", False)) if scope else False
    consultant_selected = bool(getattr(scope, "consultant_selected", False)) if scope else False
    consultant_touched = bool(
        scope and (getattr(scope, "consultant_selected_at", None) or getattr(scope, "consultant_selected_by_id", None))
    )
    effective_selected = consultant_selected if consultant_touched else contractor_selected
    contractor_locked = (
        module_key == "contractor"
        and permit_status != "DRAFT"
        and contractor_selected
    )
    payload.update(
        {
            "scope_id": int(getattr(scope, "id", 0) or 0) or None,
            "activity_catalog_id": int(getattr(activity, "id", 0) or 0),
            "contractor_selected": contractor_selected,
            "consultant_selected": consultant_selected,
            "consultant_touched": consultant_touched,
            "effective_selected": bool(effective_selected),
            "contractor_locked": bool(contractor_locked),
            "contractor_selected_at": (
                getattr(scope, "contractor_selected_at", None).isoformat()
                if scope and getattr(scope, "contractor_selected_at", None)
                else None
            ),
            "consultant_selected_at": (
                getattr(scope, "consultant_selected_at", None).isoformat()
                if scope and getattr(scope, "consultant_selected_at", None)
                else None
            ),
            "block_label": block_label or None,
            "location_label": location_label or None,
            "direction_label": direction_label or None,
        }
    )
    return payload


def list_permit_activity_scope(db: Session, *, permit: PermitQcPermit, module_key: str) -> dict[str, Any]:
    module = _norm(module_key).lower() or "contractor"
    status = _upper(getattr(permit, "status_code", None)) or "DRAFT"
    candidates = _candidate_rows(db, permit)
    scopes = _existing_scopes(db, int(permit.id))
    scope_by_catalog = {
        int(scope.activity_catalog_id): scope
        for scope in scopes
        if _as_int(scope.activity_catalog_id)
    }
    rows = [
        _serialize_scope_row(
            activity,
            scope_by_catalog.get(int(activity.id)),
            permit=permit,
            module_key=module,
            permit_status=status,
        )
        for activity in candidates
    ]
    contractor_count = sum(1 for row in rows if bool(row.get("contractor_selected")))
    consultant_count = sum(1 for row in rows if bool(row.get("consultant_selected")))
    effective_count = sum(1 for row in rows if bool(row.get("effective_selected")))
    return {
        "ok": True,
        "data": rows,
        "summary": {
            "candidate_count": len(rows),
            "contractor_selected_count": contractor_count,
            "consultant_selected_count": consultant_count,
            "effective_selected_count": effective_count,
            "contractor_can_remove": module == "contractor" and status == "DRAFT",
            "can_save": status not in TERMINAL_PERMIT_STATUSES,
        },
    }


def _event_payload(module_key: str, selected_ids: set[int], *, candidate_count: int, mode: str) -> str:
    return json.dumps(
        {
            "module_key": module_key,
            "selection_mode": mode,
            "selected_activity_catalog_ids": sorted(selected_ids),
            "selected_count": len(selected_ids),
            "candidate_count": candidate_count,
        },
        ensure_ascii=False,
    )


def save_permit_activity_scope(
    db: Session,
    *,
    permit: PermitQcPermit,
    module_key: str,
    activity_catalog_ids: list[int],
    user_id: int | None,
) -> dict[str, Any]:
    module = _norm(module_key).lower() or "contractor"
    if module not in {"contractor", "consultant"}:
        raise HTTPException(status_code=400, detail="Invalid module_key.")

    status = _upper(getattr(permit, "status_code", None)) or "DRAFT"
    if status in TERMINAL_PERMIT_STATUSES:
        raise HTTPException(status_code=409, detail="Permit is terminal; activity scope cannot be changed.")

    selected_ids = {int(item) for item in activity_catalog_ids if _as_int(item)}
    candidates = _candidate_rows(db, permit)
    candidate_by_id = {int(row.id): row for row in candidates}
    invalid_ids = selected_ids.difference(candidate_by_id.keys())
    if invalid_ids:
        raise HTTPException(
            status_code=400,
            detail=f"Activity is outside this permit work scope: {sorted(invalid_ids)[0]}",
        )

    now = datetime.utcnow()
    scopes = _existing_scopes(db, int(permit.id))
    scope_by_catalog = {
        int(scope.activity_catalog_id): scope
        for scope in scopes
        if _as_int(scope.activity_catalog_id)
    }

    for activity_id in selected_ids:
        if activity_id not in scope_by_catalog:
            scope = _snapshot_scope(permit, candidate_by_id[activity_id])
            db.add(scope)
            scope_by_catalog[activity_id] = scope

    if module == "contractor":
        if status == "DRAFT":
            scope_ids = set(scope_by_catalog.keys()).intersection(candidate_by_id.keys())
        else:
            scope_ids = selected_ids
        for activity_id in scope_ids:
            scope = scope_by_catalog.get(activity_id)
            if not scope:
                continue
            should_select = activity_id in selected_ids
            if status != "DRAFT" and not should_select:
                continue
            scope.contractor_selected = should_select
            scope.contractor_selected_by_id = user_id if should_select else None
            scope.contractor_selected_at = now if should_select else None
            scope.updated_at = now
        mode = "contractor_add_only" if status != "DRAFT" else "contractor_replace"
    else:
        for activity_id, scope in list(scope_by_catalog.items()):
            if activity_id not in candidate_by_id:
                continue
            scope.consultant_selected = activity_id in selected_ids
            scope.consultant_selected_by_id = user_id
            scope.consultant_selected_at = now
            scope.updated_at = now
        mode = "consultant_replace"

    permit.updated_by_id = user_id
    permit.updated_at = now
    db.add(
        PermitQcPermitEvent(
            permit_id=int(permit.id),
            event_type="ACTIVITY_SCOPE_UPDATE",
            from_status_code=status,
            to_status_code=status,
            note=None,
            payload_json=_event_payload(module, selected_ids, candidate_count=len(candidates), mode=mode),
            created_by_id=user_id,
        )
    )
    db.commit()
    db.refresh(permit)
    return list_permit_activity_scope(db, permit=permit, module_key=module)
