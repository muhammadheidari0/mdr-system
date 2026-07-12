from __future__ import annotations

from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.dependencies import User, get_db, require_permission
from app.services.edms_forms_query_service import list_edms_forms_payload


router = APIRouter(prefix="/edms/forms", tags=["EDMS Forms"])


@router.get("/list")
def list_edms_forms(
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=500),
    search: Optional[str] = Query(default=None),
    form_type: Optional[str] = Query(default=None),
    organization_name: Optional[str] = Query(default=None),
    project_code: Optional[str] = Query(default=None),
    discipline_code: Optional[str] = Query(default=None),
    status_code: Optional[str] = Query(default=None),
    owner_scope: str = Query(default="all"),
    overdue_only: bool = Query(default=False),
    date_from: Optional[datetime] = Query(default=None),
    date_to: Optional[datetime] = Query(default=None),
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("edms_forms:read")),
):
    return list_edms_forms_payload(
        db=db,
        user=user,
        skip=skip,
        limit=limit,
        search=search,
        form_type=form_type,
        organization_name=organization_name,
        project_code=project_code,
        discipline_code=discipline_code,
        status_code=status_code,
        owner_scope=owner_scope,
        overdue_only=overdue_only,
        date_from=date_from,
        date_to=date_to,
    )
