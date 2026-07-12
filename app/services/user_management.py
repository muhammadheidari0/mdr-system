from __future__ import annotations

from typing import Optional

from fastapi import HTTPException, status
from sqlalchemy import and_, func, or_
from sqlalchemy.orm import Session, joinedload

from app.api.dependencies import _effective_scope_values, _load_scope_rules
from app.core.organizations import (
    ALL_ORG_TYPES,
    OrganizationRole,
    OrganizationType,
    normalize_org_role,
    normalize_org_type,
)
from app.core.security import get_password_hash
from app.db.models import Organization, OrganizationProject, User, UserDisciplineScope, UserProjectScope
from app.schemas.auth import UserCreate, UserUpdate
from app.services.access_control import resolve_effective_access, sync_legacy_role_from_access


def _normalize_text(value: Optional[str]) -> str:
    return str(value or "").strip()


def _base_users_query(
    db: Session,
    *,
    search: Optional[str] = None,
    role: Optional[str] = None,
    organization_id: Optional[int] = None,
    organization_type: Optional[str] = None,
    is_active: Optional[bool] = None,
):
    q = db.query(User).options(
        joinedload(User.organization),
        joinedload(User.project_scopes),
        joinedload(User.discipline_scopes),
    )
    search_value = _normalize_text(search)
    if search_value:
        pattern = f"%{search_value}%"
        q = q.filter(
            or_(
                User.email.ilike(pattern),
                User.full_name.ilike(pattern),
            )
        )

    role_value = _normalize_text(role).lower()
    if role_value:
        if role_value not in {item.value for item in OrganizationRole}:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid role filter: {role_value}",
            )
        if role_value == OrganizationRole.ADMIN.value:
            q = q.filter(
                or_(
                    User.role == OrganizationRole.ADMIN.value,
                    User.organization.has(Organization.org_type == OrganizationType.SYSTEM.value),
                )
            )
        else:
            q = q.filter(
                or_(
                    and_(
                        User.organization_id.isnot(None),
                        User.organization.has(Organization.org_type != OrganizationType.SYSTEM.value),
                        User.organization_role == role_value,
                    ),
                    and_(
                        User.organization_id.is_(None),
                        User.role == role_value,
                    ),
                )
            )

    if organization_id is not None:
        q = q.filter(User.organization_id == int(organization_id))

    organization_type_value = normalize_org_type(organization_type)
    if organization_type_value:
        if organization_type_value not in ALL_ORG_TYPES:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid organization_type: {organization_type_value}",
            )
        q = q.join(Organization, User.organization_id == Organization.id).filter(
            Organization.org_type == organization_type_value
        )

    if is_active is not None:
        q = q.filter(User.is_active == is_active)
    return q


def _validate_organization_or_400(
    db: Session,
    organization_id: Optional[int],
) -> Optional[Organization]:
    if organization_id is None:
        return None
    org = db.query(Organization).filter(Organization.id == int(organization_id)).first()
    if not org:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Organization not found: {organization_id}",
        )
    return org


def _default_organization(db: Session) -> Optional[Organization]:
    root = db.query(Organization).filter(Organization.code == "SYSTEM_ROOT").first()
    if root:
        return root
    return db.query(Organization).filter(Organization.is_active == True).order_by(Organization.id.asc()).first()


def _normalize_user_org_role_or_400(org: Optional[Organization], requested_role: Optional[str]) -> str:
    org_type = normalize_org_type(getattr(org, "org_type", None))
    role_value = normalize_org_role(requested_role) or OrganizationRole.VIEWER.value
    if org_type == OrganizationType.SYSTEM.value:
        return OrganizationRole.ADMIN.value
    if role_value == OrganizationRole.ADMIN.value:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="organization_role=admin is only allowed for system organizations.",
        )
    if role_value not in {item.value for item in OrganizationRole if item.value != OrganizationRole.ADMIN.value}:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid organization_role: {requested_role}",
        )
    return role_value


def _scope_counts_map(db: Session, users: list[User]) -> dict[int, dict]:
    if not users:
        return {}

    user_ids = [int(user.id) for user in users]

    project_counts = {
        int(row.user_id): int(row.count)
        for row in (
            db.query(
                UserProjectScope.user_id.label("user_id"),
                func.count(UserProjectScope.id).label("count"),
            )
            .filter(UserProjectScope.user_id.in_(user_ids))
            .group_by(UserProjectScope.user_id)
            .all()
        )
    }
    discipline_counts = {
        int(row.user_id): int(row.count)
        for row in (
            db.query(
                UserDisciplineScope.user_id.label("user_id"),
                func.count(UserDisciplineScope.id).label("count"),
            )
            .filter(UserDisciplineScope.user_id.in_(user_ids))
            .group_by(UserDisciplineScope.user_id)
            .all()
        )
    }

    categories = {
        str(resolve_effective_access(user).permission_category or "").strip().lower()
        for user in users
        if not resolve_effective_access(user).full_access
    }
    role_scope_by_category: dict[str, dict[str, dict]] = {
        category: _load_scope_rules(db, category=category)
        for category in categories
        if category
    }
    organization_ids = sorted(
        {
            int(user.organization_id)
            for user in users
            if getattr(user, "organization_id", None) is not None and int(user.organization_id or 0) > 0
        }
    )
    organization_project_map: dict[int, list[str]] = {organization_id: [] for organization_id in organization_ids}
    if organization_ids:
        for organization_id, project_code in (
            db.query(OrganizationProject.organization_id, OrganizationProject.project_code)
            .filter(OrganizationProject.organization_id.in_(organization_ids))
            .order_by(OrganizationProject.organization_id.asc(), OrganizationProject.sort_order.asc())
            .all()
        ):
            code = str(project_code or "").strip().upper()
            if code:
                organization_project_map.setdefault(int(organization_id), []).append(code)

    result: dict[int, dict] = {}
    for user in users:
        user_id = int(user.id)
        access = resolve_effective_access(user)
        if access.full_access:
            result[user_id] = {
                "projects_count": 0,
                "disciplines_count": 0,
                "has_custom_scope": False,
                "status": "admin",
                "source": "admin",
                "role_projects_count": 0,
                "role_disciplines_count": 0,
                "organization_projects_count": 0,
                "user_projects_count": 0,
                "user_disciplines_count": 0,
                "effective_projects_count": 0,
                "effective_disciplines_count": 0,
            }
            continue

        category = str(access.permission_category or "").strip().lower()
        role = str(access.effective_role or "").strip().lower()
        role_scope = (role_scope_by_category.get(category, {}) or {}).get(role, {"projects": [], "disciplines": []})
        role_projects = [str(item or "").strip().upper() for item in (role_scope.get("projects") or []) if str(item or "").strip()]
        role_disciplines = [str(item or "").strip().upper() for item in (role_scope.get("disciplines") or []) if str(item or "").strip()]
        organization_projects = sorted(set(organization_project_map.get(int(user.organization_id or 0), [])))
        user_projects_count = int(project_counts.get(user_id, 0))
        user_disciplines_count = int(discipline_counts.get(user_id, 0))
        user_projects = [
            str(row.project_code or "").strip().upper()
            for row in user.project_scopes
            if str(row.project_code or "").strip()
        ]
        user_disciplines = [
            str(row.discipline_code or "").strip().upper()
            for row in user.discipline_scopes
            if str(row.discipline_code or "").strip()
        ]
        effective_projects, projects_restricted = _effective_scope_values(role_projects, organization_projects, user_projects)
        effective_disciplines, disciplines_restricted = _effective_scope_values(role_disciplines, user_disciplines)
        has_custom_scope = bool(user_projects_count > 0 or user_disciplines_count > 0)

        source = "full"
        active_sources = [
            name
            for name, active in [
                ("role", bool(role_projects or role_disciplines)),
                ("organization", bool(organization_projects)),
                ("user", bool(user_projects or user_disciplines)),
            ]
            if active
        ]
        if len(active_sources) > 1:
            source = "intersection"
            if projects_restricted and not effective_projects and (role_projects or organization_projects or user_projects):
                source = "empty_intersection"
            if disciplines_restricted and not effective_disciplines and role_disciplines:
                source = "empty_intersection"
        elif active_sources:
            source = active_sources[0]

        result[user_id] = {
            "projects_count": user_projects_count,
            "disciplines_count": user_disciplines_count,
            "has_custom_scope": has_custom_scope,
            "status": "restricted" if (projects_restricted or disciplines_restricted) else "full",
            "source": source,
            "role_projects_count": len(role_projects),
            "role_disciplines_count": len(role_disciplines),
            "organization_projects_count": len(organization_projects),
            "user_projects_count": user_projects_count,
            "user_disciplines_count": user_disciplines_count,
            "effective_projects_count": len(effective_projects),
            "effective_disciplines_count": len(effective_disciplines),
        }
    return result


def _serialize_user_with_scope(user: User, scope_map: dict[int, dict]) -> dict:
    access = resolve_effective_access(user)
    scope_summary = scope_map.get(int(user.id), {
        "projects_count": 0,
        "disciplines_count": 0,
        "has_custom_scope": False,
        "status": "full",
        "source": "full",
        "role_projects_count": 0,
        "role_disciplines_count": 0,
        "organization_projects_count": 0,
        "user_projects_count": 0,
        "user_disciplines_count": 0,
        "effective_projects_count": 0,
        "effective_disciplines_count": 0,
    })
    if access.full_access:
        scope_summary = {
            "projects_count": 0,
            "disciplines_count": 0,
            "has_custom_scope": False,
            "status": "admin",
            "source": "admin",
            "role_projects_count": 0,
            "role_disciplines_count": 0,
            "organization_projects_count": 0,
            "user_projects_count": 0,
            "user_disciplines_count": 0,
            "effective_projects_count": 0,
            "effective_disciplines_count": 0,
        }

    return {
        "id": user.id,
        "email": user.email,
        "full_name": user.full_name,
        "role": user.role,
        "organization_id": user.organization_id,
        "organization_role": user.organization_role,
        "effective_role": access.effective_role,
        "permission_category": access.permission_category,
        "is_system_admin": access.is_system_admin,
        "organization_type": access.organization_type,
        "organization": (
            {
                "id": user.organization.id,
                "code": user.organization.code,
                "name": user.organization.name,
                "org_type": user.organization.org_type,
                "parent_id": user.organization.parent_id,
            }
            if user.organization
            else None
        ),
        "is_active": user.is_active,
        "created_at": user.created_at,
        "scope_summary": scope_summary,
    }


def list_users(
    db: Session,
    *,
    skip: int = 0,
    limit: int = 100,
    q: Optional[str] = None,
    role: Optional[str] = None,
    organization_id: Optional[int] = None,
    organization_type: Optional[str] = None,
    is_active: Optional[bool] = None,
) -> list[dict]:
    users = (
        _base_users_query(
            db,
            search=q,
            role=role,
            organization_id=organization_id,
            organization_type=organization_type,
            is_active=is_active,
        )
        .order_by(User.created_at.desc(), User.id.desc())
        .offset(skip)
        .limit(limit)
        .all()
    )
    scope_map = _scope_counts_map(db, users)
    return [_serialize_user_with_scope(user, scope_map) for user in users]


def list_users_paged(
    db: Session,
    *,
    page: int = 1,
    page_size: int = 10,
    q: Optional[str] = None,
    role: Optional[str] = None,
    organization_id: Optional[int] = None,
    organization_type: Optional[str] = None,
    is_active: Optional[bool] = None,
) -> dict:
    base_query = _base_users_query(
        db,
        search=q,
        role=role,
        organization_id=organization_id,
        organization_type=organization_type,
        is_active=is_active,
    )
    total = base_query.count()
    total_pages = max(1, (total + page_size - 1) // page_size)
    effective_page = min(page, total_pages) if total else 1
    offset = (effective_page - 1) * page_size

    users = (
        base_query
        .order_by(User.created_at.desc(), User.id.desc())
        .offset(offset)
        .limit(page_size)
        .all()
    )
    scope_map = _scope_counts_map(db, users)
    items = [_serialize_user_with_scope(user, scope_map) for user in users]

    return {
        "ok": True,
        "items": items,
        "pagination": {
            "total": total,
            "page": effective_page,
            "page_size": page_size,
            "total_pages": total_pages,
            "count": len(items),
            "has_prev": effective_page > 1,
            "has_next": effective_page < total_pages,
        },
    }


def create_user(db: Session, payload: UserCreate) -> dict:
    existing = db.query(User).filter(User.email == payload.email).first()
    if existing:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Email is already registered",
        )

    org = (
        _validate_organization_or_400(db, payload.organization_id)
        if payload.organization_id is not None
        else _default_organization(db)
    )
    try:
        hashed_password = get_password_hash(payload.password)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    organization_role = _normalize_user_org_role_or_400(org, payload.organization_role.value)
    user = User(
        email=payload.email,
        hashed_password=hashed_password,
        full_name=payload.full_name,
        role=payload.role.value,
        organization_id=(org.id if org else None),
        organization_role=organization_role,
        is_active=payload.is_active,
    )
    sync_legacy_role_from_access(user)

    db.add(user)
    db.commit()
    db.refresh(user)
    loaded = (
        db.query(User)
        .options(joinedload(User.organization), joinedload(User.project_scopes), joinedload(User.discipline_scopes))
        .filter(User.id == user.id)
        .first()
    )
    scope_map = _scope_counts_map(db, [loaded])
    return _serialize_user_with_scope(loaded, scope_map)


def get_user(db: Session, user_id: int) -> dict:
    user = (
        db.query(User)
        .options(joinedload(User.organization), joinedload(User.project_scopes), joinedload(User.discipline_scopes))
        .filter(User.id == user_id)
        .first()
    )
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    scope_map = _scope_counts_map(db, [user])
    return _serialize_user_with_scope(user, scope_map)


def update_user(db: Session, user_id: int, payload: UserUpdate) -> dict:
    user = (
        db.query(User)
        .options(joinedload(User.organization), joinedload(User.project_scopes), joinedload(User.discipline_scopes))
        .filter(User.id == user_id)
        .first()
    )
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

    if payload.full_name is not None:
        user.full_name = payload.full_name
    if payload.role is not None:
        user.role = payload.role.value
    if payload.organization_id is not None:
        org = _validate_organization_or_400(db, payload.organization_id)
        user.organization_id = org.id if org else None
    else:
        org = user.organization
    if payload.organization_role is not None:
        user.organization_role = _normalize_user_org_role_or_400(org, payload.organization_role.value)
    else:
        user.organization_role = _normalize_user_org_role_or_400(org, user.organization_role)
    if payload.is_active is not None:
        user.is_active = payload.is_active

    new_password = str(payload.password or "")
    if new_password.strip():
        try:
            user.hashed_password = get_password_hash(new_password)
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    sync_legacy_role_from_access(user)

    db.commit()
    db.refresh(user)
    loaded = (
        db.query(User)
        .options(joinedload(User.organization), joinedload(User.project_scopes), joinedload(User.discipline_scopes))
        .filter(User.id == user_id)
        .first()
    )
    scope_map = _scope_counts_map(db, [loaded])
    return _serialize_user_with_scope(loaded, scope_map)


def delete_user(db: Session, user_id: int, *, current_user_id: int) -> dict:
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    if int(user.id) == int(current_user_id):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="You cannot delete your own account",
        )

    db.delete(user)
    db.commit()
    return {"message": "User deleted successfully"}


def list_organizations_catalog(db: Session) -> dict:
    rows = (
        db.query(Organization)
        .order_by(Organization.parent_id.is_(None).desc(), Organization.parent_id.asc(), Organization.name.asc())
        .all()
    )
    return {
        "ok": True,
        "items": [
            {
                "id": row.id,
                "code": row.code,
                "name": row.name,
                "org_type": row.org_type,
                "parent_id": row.parent_id,
                "is_active": bool(row.is_active),
            }
            for row in rows
        ],
    }
