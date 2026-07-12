from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.dependencies import get_db, require_permission
from app.db.models import User
from app.schemas.auth import UserCreate, UserListResponse, UserResponse, UserUpdate
from app.services import user_management

router = APIRouter(prefix="/users", tags=["Users"])


@router.get("/", response_model=list[UserResponse])
def list_users(
    skip: int = 0,
    limit: int = 100,
    q: Optional[str] = Query(default=None),
    role: Optional[str] = Query(default=None),
    organization_id: Optional[int] = Query(default=None),
    organization_type: Optional[str] = Query(default=None),
    is_active: Optional[bool] = Query(default=None),
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("users:read")),
):
    return user_management.list_users(
        db,
        skip=skip,
        limit=limit,
        q=q,
        role=role,
        organization_id=organization_id,
        organization_type=organization_type,
        is_active=is_active,
    )


@router.get("/paged", response_model=UserListResponse)
def list_users_paged(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=10, ge=1, le=100),
    q: Optional[str] = Query(default=None),
    role: Optional[str] = Query(default=None),
    organization_id: Optional[int] = Query(default=None),
    organization_type: Optional[str] = Query(default=None),
    is_active: Optional[bool] = Query(default=None),
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("users:read")),
):
    return user_management.list_users_paged(
        db,
        page=page,
        page_size=page_size,
        q=q,
        role=role,
        organization_id=organization_id,
        organization_type=organization_type,
        is_active=is_active,
    )


@router.get("/organizations/catalog")
def list_organizations_catalog(
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("organizations:read")),
):
    return user_management.list_organizations_catalog(db)


@router.post("/", response_model=UserResponse)
def create_user(
    user: UserCreate,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("users:create")),
):
    return user_management.create_user(db, user)


@router.get("/{user_id}", response_model=UserResponse)
def get_user(
    user_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("users:read")),
):
    return user_management.get_user(db, user_id)


@router.put("/{user_id}", response_model=UserResponse)
def update_user(
    user_id: int,
    user_update: UserUpdate,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("users:update")),
):
    return user_management.update_user(db, user_id, user_update)


@router.delete("/{user_id}")
def delete_user(
    user_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("users:delete")),
):
    return user_management.delete_user(db, user_id, current_user_id=int(current_user.id))
