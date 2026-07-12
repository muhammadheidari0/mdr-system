from __future__ import annotations

from datetime import date, datetime
from io import BytesIO
from typing import Any, Optional
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.dependencies import User, get_db, has_permission_for_user, require_any_permission, require_permission
from app.services.payment_statement_service import (
    contract_hub_payload,
    create_statement,
    get_statement,
    list_eligible_lines,
    list_statements,
    statement_csv_text,
    transition_statement,
)


router = APIRouter(prefix="/payment-statements", tags=["Payment Statements"])

TRANSITION_PERMISSION_BY_TARGET = {
    "SUBMITTED": "payment_statements:submit",
    "APPROVED": "payment_statements:approve",
    "CANCELLED": "payment_statements:cancel",
    "REOPEN_DRAFT": "payment_statements:submit",
}


class PaymentStatementCreateIn(BaseModel):
    project_code: Optional[str] = None
    organization_id: Optional[int] = Field(default=None, ge=1)
    organization_contract_id: Optional[int] = Field(default=None, ge=1)
    period_from: Optional[datetime | date] = None
    period_to: Optional[datetime | date] = None
    statement_no: Optional[str] = Field(default=None, max_length=128)
    note: Optional[str] = None
    source_keys: list[str] = Field(default_factory=list)
    filters: dict[str, Any] = Field(default_factory=dict)


class PaymentStatementTransitionIn(BaseModel):
    target: str = Field(min_length=1, max_length=32)


def _require_transition_permission(db: Session, user: User, target: str) -> None:
    permission = TRANSITION_PERMISSION_BY_TARGET.get(str(target or "").strip().upper())
    if permission and not has_permission_for_user(db, user, permission):
        raise HTTPException(status_code=403, detail=f"Access denied. Missing permission: {permission}")


def _filters(
    *,
    project_code: str | None = None,
    discipline_code: str | None = None,
    organization_id: int | None = None,
    organization_ids: str | None = None,
    organization_contract_id: int | None = None,
    payment_contract_item_id: int | None = None,
    status_code: str | None = None,
    source_status: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    search: str | None = None,
) -> dict[str, Any]:
    return {
        "project_code": project_code,
        "discipline_code": discipline_code,
        "organization_id": organization_id,
        "organization_ids": organization_ids,
        "organization_contract_id": organization_contract_id,
        "payment_contract_item_id": payment_contract_item_id,
        "status_code": status_code,
        "source_status": source_status,
        "date_from": date_from,
        "date_to": date_to,
        "search": search,
    }


@router.get("/hub")
def payment_statement_hub(
    project_code: Optional[str] = Query(default=None),
    organization_id: Optional[int] = Query(default=None, ge=1),
    organization_contract_id: Optional[int] = Query(default=None, ge=1),
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("payment_statements:read")),
):
    return contract_hub_payload(
        db,
        user,
        filters=_filters(
            project_code=project_code,
            organization_id=organization_id,
            organization_contract_id=organization_contract_id,
        ),
    )


@router.get("/eligible-lines")
def payment_statement_eligible_lines(
    project_code: Optional[str] = Query(default=None),
    discipline_code: Optional[str] = Query(default=None),
    organization_id: Optional[int] = Query(default=None, ge=1),
    organization_ids: Optional[str] = Query(default=None),
    organization_contract_id: Optional[int] = Query(default=None, ge=1),
    payment_contract_item_id: Optional[int] = Query(default=None, ge=1),
    source_status: Optional[str] = Query(default=None),
    date_from: Optional[date] = Query(default=None),
    date_to: Optional[date] = Query(default=None),
    search: Optional[str] = Query(default=None),
    include_reserved: bool = Query(default=False),
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("payment_statements:read")),
):
    return list_eligible_lines(
        db,
        user,
        filters=_filters(
            project_code=project_code,
            discipline_code=discipline_code,
            organization_id=organization_id,
            organization_ids=organization_ids,
            organization_contract_id=organization_contract_id,
            payment_contract_item_id=payment_contract_item_id,
            source_status=source_status,
            date_from=date_from,
            date_to=date_to,
            search=search,
        ),
        include_reserved=include_reserved,
    )


@router.get("")
def payment_statement_list(
    project_code: Optional[str] = Query(default=None),
    organization_id: Optional[int] = Query(default=None, ge=1),
    organization_contract_id: Optional[int] = Query(default=None, ge=1),
    status_code: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("payment_statements:read")),
):
    return list_statements(
        db,
        user,
        filters=_filters(
            project_code=project_code,
            organization_id=organization_id,
            organization_contract_id=organization_contract_id,
            status_code=status_code,
        ),
    )


@router.post("")
def payment_statement_create(
    payload: PaymentStatementCreateIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("payment_statements:create")),
):
    return create_statement(db, user, payload=payload.model_dump())


@router.get("/{statement_id}.csv")
def payment_statement_csv(
    statement_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("payment_statements:read")),
):
    text = statement_csv_text(db, user, statement_id)
    filename = f"payment-statement-{statement_id}-{datetime.utcnow().strftime('%Y%m%d-%H%M%S')}.csv"
    return StreamingResponse(
        BytesIO(text.encode("utf-8-sig")),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f"attachment; filename=\"{filename}\"; filename*=UTF-8''{quote(filename)}",
            "Cache-Control": "no-store",
        },
    )


@router.post("/{statement_id}/transition")
def payment_statement_transition(
    statement_id: int,
    payload: PaymentStatementTransitionIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_any_permission("payment_statements:submit", "payment_statements:approve", "payment_statements:cancel")),
):
    _require_transition_permission(db, user, payload.target)
    return transition_statement(db, user, statement_id, payload.target)


@router.get("/{statement_id}")
def payment_statement_detail(
    statement_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("payment_statements:read")),
):
    return get_statement(db, user, statement_id)
