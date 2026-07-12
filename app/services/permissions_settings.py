from __future__ import annotations

import csv
import io
import json
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional

from fastapi import HTTPException
from sqlalchemy.orm import Session, joinedload

from app.core.access_matrix import (
    CANONICAL_MATRIX_ROLES,
    CANONICAL_PERMISSION_CATEGORIES,
    build_navigation_diagnostics,
    build_navigation_state,
    default_permission_matrix_for_category,
)
from app.core.organizations import (
    ALL_ORG_TYPES,
    DEFAULT_PERMISSION_CATEGORY,
    PERMISSION_CATEGORIES,
    normalize_permission_category,
)
from app.core.permission_catalog import feature_catalog, permission_keys, permission_meta_list
from app.core.redaction import redact_secrets
from app.core.roles import MATRIX_ROLES
from app.db.models import (
    Discipline,
    OrganizationProject,
    Project,
    RoleCategoryDisciplineScope,
    RoleCategoryPermission,
    RoleCategoryProjectScope,
    RoleDisciplineScope,
    RolePermission,
    RoleProjectScope,
    SettingsAuditLog,
    User as DbUser,
    UserDisciplineScope,
    UserProjectScope,
)
from app.services.access_control import resolve_effective_access

AllowedPermissionLoader = Callable[..., set[str]]


def _norm(value: Any) -> str:
    return str(value or "").strip()


def _upper(value: Any) -> str:
    return _norm(value).upper()


def _safe_json_dump(payload: Any) -> str:
    return json.dumps(redact_secrets(payload), ensure_ascii=False, default=str)


def normalize_permission_category_or_400(value: Optional[str]) -> str:
    raw = _norm(value).lower()
    if not raw:
        return DEFAULT_PERMISSION_CATEGORY
    if raw in PERMISSION_CATEGORIES:
        return raw
    if raw in ALL_ORG_TYPES:
        mapped = normalize_permission_category(raw)
        if mapped in PERMISSION_CATEGORIES:
            return mapped
    raise HTTPException(status_code=400, detail=f"Invalid category: {value}")


def matrix_role_labels() -> Dict[str, str]:
    return {
        "manager": "سرپرست",
        "dcc": "کنترل مدارک (DCC)",
        "project_control": "کنترل پروژه",
        "user": "کاربر عادی",
        "viewer": "مشاهده‌گر",
    }


def permission_category_labels() -> Dict[str, str]:
    return {
        "consultant": "مشاور",
        "contractor": "پیمانکار",
        "employer": "کارفرما",
        "dcc": "DCC",
        "system": "سیستم",
    }


def default_permission_matrix(category: Optional[str] = None) -> Dict[str, Dict[str, bool]]:
    return default_permission_matrix_for_category(category)


def normalize_permission_matrix(raw: Any, category: Optional[str] = None) -> Dict[str, Dict[str, bool]]:
    normalized = default_permission_matrix(category)
    perms = permission_keys()
    if not isinstance(raw, dict):
        return normalized

    for role in MATRIX_ROLES:
        role_data = raw.get(role)
        if not isinstance(role_data, dict):
            continue
        for perm in perms:
            if perm in role_data:
                normalized[role][perm] = bool(role_data.get(perm))
    return normalized


def load_permission_matrix(
    db: Session,
    *,
    category: Optional[str] = None,
) -> Dict[str, Dict[str, bool]]:
    if category is not None:
        category_key = normalize_permission_category_or_400(category)
        matrix = default_permission_matrix(category_key)
        rows = (
            db.query(
                RoleCategoryPermission.role,
                RoleCategoryPermission.permission,
                RoleCategoryPermission.allowed,
            )
            .filter(RoleCategoryPermission.category == category_key)
            .all()
        )
    else:
        matrix = default_permission_matrix()
        rows = db.query(RolePermission.role, RolePermission.permission, RolePermission.allowed).all()

    perms = set(permission_keys())
    for role, permission, allowed in rows:
        role_key = _norm(role).lower()
        perm_key = _norm(permission)
        if role_key not in MATRIX_ROLES or perm_key not in perms:
            continue
        matrix[role_key][perm_key] = bool(allowed)
    return matrix


def permission_matrix_payload(db: Session, *, category: Optional[str]) -> Dict[str, Any]:
    category_key = normalize_permission_category_or_400(category)
    return {
        "ok": True,
        "category": category_key,
        "category_label": permission_category_labels().get(category_key, category_key),
        "categories": list(CANONICAL_PERMISSION_CATEGORIES),
        "read_only": False,
        "roles": list(CANONICAL_MATRIX_ROLES),
        "role_labels": matrix_role_labels(),
        "permissions": permission_keys(),
        "permissions_meta": permission_meta_list(),
        "feature_catalog": feature_catalog(),
        "baseline_matrix": default_permission_matrix(category_key),
        "matrix": load_permission_matrix(db, category=category_key),
    }


def _audit_log(
    db: Session,
    *,
    actor: DbUser,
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


def save_permission_matrix(
    db: Session,
    *,
    category: Optional[str],
    raw_matrix: Any,
    actor: DbUser,
) -> Dict[str, Any]:
    category_key = normalize_permission_category_or_400(category)
    before = load_permission_matrix(db, category=category_key)
    matrix = normalize_permission_matrix(raw_matrix, category_key)
    perms = permission_keys()

    db.query(RoleCategoryPermission).filter(
        RoleCategoryPermission.category == category_key
    ).delete(synchronize_session=False)
    rows = [
        RoleCategoryPermission(
            category=category_key,
            role=role,
            permission=perm,
            allowed=bool(matrix[role][perm]),
        )
        for role in MATRIX_ROLES
        for perm in perms
    ]
    db.add_all(rows)
    _audit_log(
        db,
        actor=actor,
        action="permissions.matrix.save",
        target_type="permissions_matrix_category",
        target_key=category_key,
        before={"category": category_key, "matrix": before},
        after={"category": category_key, "matrix": matrix},
    )
    db.commit()
    return {
        "ok": True,
        "message": "Permissions matrix saved",
        "category": category_key,
        "matrix": matrix,
    }


def default_scope_rules() -> Dict[str, Dict[str, List[str]]]:
    return {role: {"projects": [], "disciplines": []} for role in MATRIX_ROLES}


def normalize_scope_values(values: Any, *, upper: bool = True) -> List[str]:
    if not isinstance(values, list):
        return []
    normalized: List[str] = []
    for raw in values:
        value = _norm(raw)
        if value:
            normalized.append(value.upper() if upper else value)
    return sorted(set(normalized))


def normalize_scope_rules(raw: Any) -> Dict[str, Dict[str, List[str]]]:
    normalized = default_scope_rules()
    if not isinstance(raw, dict):
        return normalized

    for role in MATRIX_ROLES:
        role_data = raw.get(role)
        if not isinstance(role_data, dict):
            continue
        normalized[role]["projects"] = normalize_scope_values(role_data.get("projects"))
        normalized[role]["disciplines"] = normalize_scope_values(role_data.get("disciplines"))
    return normalized


def load_scope_rules(
    db: Session,
    *,
    category: Optional[str] = None,
) -> Dict[str, Dict[str, List[str]]]:
    normalized = default_scope_rules()
    role_projects: List[tuple[str, str]] = []
    role_disciplines: List[tuple[str, str]] = []

    if category is not None:
        if _norm(category).lower() == "system":
            return normalized
        category_key = normalize_permission_category_or_400(category)
        has_category_context = (
            db.query(RoleCategoryPermission.id)
            .filter(RoleCategoryPermission.category == category_key)
            .first()
            is not None
        )
        if has_category_context:
            role_projects = (
                db.query(RoleCategoryProjectScope.role, RoleCategoryProjectScope.project_code)
                .filter(RoleCategoryProjectScope.category == category_key)
                .all()
            )
            role_disciplines = (
                db.query(RoleCategoryDisciplineScope.role, RoleCategoryDisciplineScope.discipline_code)
                .filter(RoleCategoryDisciplineScope.category == category_key)
                .all()
            )

    if not role_projects and not role_disciplines:
        role_projects = db.query(RoleProjectScope.role, RoleProjectScope.project_code).all()
        role_disciplines = db.query(RoleDisciplineScope.role, RoleDisciplineScope.discipline_code).all()

    for role, project_code in role_projects:
        role_key = _norm(role).lower()
        if role_key in normalized and project_code:
            normalized[role_key]["projects"].append(_upper(project_code))

    for role, discipline_code in role_disciplines:
        role_key = _norm(role).lower()
        if role_key in normalized and discipline_code:
            normalized[role_key]["disciplines"].append(_upper(discipline_code))

    for role in MATRIX_ROLES:
        normalized[role]["projects"] = sorted(set(normalized[role]["projects"]))
        normalized[role]["disciplines"] = sorted(set(normalized[role]["disciplines"]))
    return normalized


def permission_scope_payload(db: Session, *, category: Optional[str]) -> Dict[str, Any]:
    category_key = normalize_permission_category_or_400(category)
    projects = [
        {"code": code, "name": name_e or name_p or code}
        for code, name_e, name_p in (
            db.query(Project.code, Project.name_e, Project.name_p)
            .filter(Project.is_active == True)
            .order_by(Project.code)
            .all()
        )
    ]
    disciplines = [
        {"code": code, "name": name_e or name_p or code}
        for code, name_e, name_p in (
            db.query(Discipline.code, Discipline.name_e, Discipline.name_p)
            .order_by(Discipline.code)
            .all()
        )
    ]
    return {
        "ok": True,
        "category": category_key,
        "category_label": permission_category_labels().get(category_key, category_key),
        "categories": list(CANONICAL_PERMISSION_CATEGORIES),
        "roles": list(CANONICAL_MATRIX_ROLES),
        "role_labels": matrix_role_labels(),
        "scope_read_only": False,
        "scope": load_scope_rules(db, category=category_key),
        "projects": projects,
        "disciplines": disciplines,
    }


def save_permission_scope(
    db: Session,
    *,
    category: Optional[str],
    raw_scope: Any,
    actor: DbUser,
) -> Dict[str, Any]:
    category_key = normalize_permission_category_or_400(category)
    before = load_scope_rules(db, category=category_key)
    scope = normalize_scope_rules(raw_scope)
    project_codes = {code for (code,) in db.query(Project.code).all()}
    discipline_codes = {code for (code,) in db.query(Discipline.code).all()}

    db.query(RoleCategoryProjectScope).filter(
        RoleCategoryProjectScope.category == category_key
    ).delete(synchronize_session=False)
    db.query(RoleCategoryDisciplineScope).filter(
        RoleCategoryDisciplineScope.category == category_key
    ).delete(synchronize_session=False)

    project_rows: List[RoleCategoryProjectScope] = []
    discipline_rows: List[RoleCategoryDisciplineScope] = []
    for role in MATRIX_ROLES:
        for code in scope.get(role, {}).get("projects", []):
            if code in project_codes:
                project_rows.append(
                    RoleCategoryProjectScope(category=category_key, role=role, project_code=code)
                )
        for code in scope.get(role, {}).get("disciplines", []):
            if code in discipline_codes:
                discipline_rows.append(
                    RoleCategoryDisciplineScope(category=category_key, role=role, discipline_code=code)
                )
    if project_rows:
        db.add_all(project_rows)
    if discipline_rows:
        db.add_all(discipline_rows)

    _audit_log(
        db,
        actor=actor,
        action="permissions.scope.save",
        target_type="role_scope_category",
        target_key=category_key,
        before={"category": category_key, "scope": before},
        after={"category": category_key, "scope": scope},
    )
    db.commit()
    return {
        "ok": True,
        "message": "Permission scope saved",
        "category": category_key,
        "scope": scope,
    }


def load_user_scope_rules(db: Session) -> Dict[str, Dict[str, List[str]]]:
    normalized: Dict[str, Dict[str, List[str]]] = {}

    project_rows = db.query(UserProjectScope.user_id, UserProjectScope.project_code).all()
    for user_id, project_code in project_rows:
        key = str(user_id)
        normalized.setdefault(key, {"projects": [], "disciplines": []})
        if project_code:
            normalized[key]["projects"].append(_upper(project_code))

    discipline_rows = db.query(UserDisciplineScope.user_id, UserDisciplineScope.discipline_code).all()
    for user_id, discipline_code in discipline_rows:
        key = str(user_id)
        normalized.setdefault(key, {"projects": [], "disciplines": []})
        if discipline_code:
            normalized[key]["disciplines"].append(_upper(discipline_code))

    for values in normalized.values():
        values["projects"] = sorted(set(values["projects"]))
        values["disciplines"] = sorted(set(values["disciplines"]))
    return normalized


def user_scope_payload(db: Session) -> Dict[str, Any]:
    users = (
        db.query(DbUser.id, DbUser.email, DbUser.full_name, DbUser.role, DbUser.is_active)
        .order_by(DbUser.id)
        .all()
    )
    return {
        "ok": True,
        "users": [
            {
                "id": user_id,
                "email": email,
                "full_name": full_name,
                "role": role,
                "is_active": is_active,
            }
            for user_id, email, full_name, role, is_active in users
        ],
        "scope": load_user_scope_rules(db),
    }


def upsert_user_scope(
    db: Session,
    *,
    user_id: int,
    projects: Any,
    disciplines: Any,
    actor: DbUser,
) -> Dict[str, Any]:
    user = db.query(DbUser.id).filter(DbUser.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    before_user_scope = load_user_scope_rules(db).get(str(user_id), {"projects": [], "disciplines": []})
    normalized_projects = normalize_scope_values(projects)
    normalized_disciplines = normalize_scope_values(disciplines)
    project_codes = {code for (code,) in db.query(Project.code).all()}
    discipline_codes = {code for (code,) in db.query(Discipline.code).all()}

    db.query(UserProjectScope).filter(UserProjectScope.user_id == user_id).delete(synchronize_session=False)
    db.query(UserDisciplineScope).filter(UserDisciplineScope.user_id == user_id).delete(synchronize_session=False)

    saved_projects = sorted(code for code in normalized_projects if code in project_codes)
    saved_disciplines = sorted(code for code in normalized_disciplines if code in discipline_codes)
    db.add_all([UserProjectScope(user_id=user_id, project_code=code) for code in saved_projects])
    db.add_all([UserDisciplineScope(user_id=user_id, discipline_code=code) for code in saved_disciplines])

    after_user_scope = {"projects": saved_projects, "disciplines": saved_disciplines}
    _audit_log(
        db,
        actor=actor,
        action="permissions.user_scope.upsert",
        target_type="user_scope",
        target_key=str(user_id),
        before=before_user_scope,
        after=after_user_scope,
    )
    db.commit()
    return {
        "ok": True,
        "message": "User scope saved",
        "user_id": user_id,
        "scope": after_user_scope,
    }


def organization_project_scope(db: Session, user: DbUser) -> List[str]:
    organization_id = int(getattr(user, "organization_id", 0) or 0)
    if organization_id <= 0:
        return []
    rows = (
        db.query(OrganizationProject.project_code)
        .filter(OrganizationProject.organization_id == organization_id)
        .order_by(OrganizationProject.sort_order.asc(), OrganizationProject.project_code.asc())
        .all()
    )
    return sorted({str(project_code or "").strip().upper() for (project_code,) in rows if str(project_code or "").strip()})


def effective_scope_values(*scope_values: List[str]) -> tuple[List[str], bool]:
    scoped_sets = [set(values) for values in scope_values if values]
    if scoped_sets:
        effective = set(scoped_sets[0])
        for values in scoped_sets[1:]:
            effective &= values
        return sorted(effective), True
    return [], False


def build_access_report_items(
    db: Session,
    *,
    project_code: Optional[str],
    discipline_code: Optional[str],
    include_inactive: bool,
    include_denied: bool,
) -> List[Dict[str, Any]]:
    project = _upper(project_code)
    discipline = _upper(discipline_code)
    user_scope = load_user_scope_rules(db)
    role_scope_cache: Dict[str, Dict[str, Dict[str, List[str]]]] = {}

    def scope_for_category(category_key: str) -> Dict[str, Dict[str, List[str]]]:
        cache_key = normalize_permission_category_or_400(category_key)
        if cache_key not in role_scope_cache:
            role_scope_cache[cache_key] = load_scope_rules(db, category=cache_key)
        return role_scope_cache[cache_key]

    q = db.query(DbUser).options(joinedload(DbUser.organization)).order_by(DbUser.id)
    if not include_inactive:
        q = q.filter(DbUser.is_active == True)

    items: List[Dict[str, Any]] = []
    for user in q.all():
        access = resolve_effective_access(user)
        role = access.effective_role
        category = access.permission_category
        project_allowed = True
        discipline_allowed = True
        has_access = True
        effective_projects: List[str] = []
        effective_disciplines: List[str] = []
        project_restricted = False
        discipline_restricted = False

        if not access.full_access:
            role_scope = scope_for_category(category)
            role_projects = role_scope.get(role, {}).get("projects", [])
            role_disciplines = role_scope.get(role, {}).get("disciplines", [])
            organization_projects = organization_project_scope(db, user)
            user_projects = user_scope.get(str(user.id), {}).get("projects", [])
            user_disciplines = user_scope.get(str(user.id), {}).get("disciplines", [])

            effective_projects, project_restricted = effective_scope_values(role_projects, organization_projects, user_projects)
            effective_disciplines, discipline_restricted = effective_scope_values(role_disciplines, user_disciplines)

            if project and project_restricted:
                project_allowed = project in effective_projects
            if discipline and discipline_restricted:
                discipline_allowed = discipline in effective_disciplines
            has_access = bool(project_allowed and discipline_allowed)

        if has_access or include_denied:
            items.append(
                {
                    "user_id": user.id,
                    "email": user.email,
                    "full_name": user.full_name,
                    "role": role,
                    "organization_role": getattr(user, "organization_role", None),
                    "category": category,
                    "is_system_admin": access.is_system_admin,
                    "is_active": user.is_active,
                    "has_access": has_access,
                    "project_allowed": project_allowed,
                    "discipline_allowed": discipline_allowed,
                    "projects_restricted": project_restricted,
                    "disciplines_restricted": discipline_restricted,
                    "effective_projects": effective_projects,
                    "effective_disciplines": effective_disciplines,
                }
            )
    return items


def access_report_payload(
    db: Session,
    *,
    project_code: Optional[str],
    discipline_code: Optional[str],
    include_inactive: bool,
    include_denied: bool,
) -> Dict[str, Any]:
    project = _upper(project_code)
    discipline = _upper(discipline_code)
    if not project and not discipline:
        raise HTTPException(
            status_code=400,
            detail="At least one filter is required: project_code or discipline_code",
        )
    items = build_access_report_items(
        db,
        project_code=project,
        discipline_code=discipline,
        include_inactive=include_inactive,
        include_denied=include_denied,
    )
    return {
        "ok": True,
        "filters": {"project_code": project or None, "discipline_code": discipline or None},
        "count": len(items),
        "items": items,
    }


def access_report_csv(
    db: Session,
    *,
    project_code: Optional[str],
    discipline_code: Optional[str],
    include_inactive: bool,
    include_denied: bool,
) -> tuple[str, str]:
    project = _upper(project_code)
    discipline = _upper(discipline_code)
    if not project and not discipline:
        raise HTTPException(
            status_code=400,
            detail="At least one filter is required: project_code or discipline_code",
        )
    items = build_access_report_items(
        db,
        project_code=project,
        discipline_code=discipline,
        include_inactive=include_inactive,
        include_denied=include_denied,
    )
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(
        [
            "user_id",
            "email",
            "full_name",
            "role",
            "category",
            "is_active",
            "has_access",
            "project_allowed",
            "discipline_allowed",
            "projects_restricted",
            "disciplines_restricted",
            "effective_projects",
            "effective_disciplines",
            "project_filter",
            "discipline_filter",
        ]
    )
    for item in items:
        writer.writerow(
            [
                item.get("user_id"),
                item.get("email"),
                item.get("full_name"),
                item.get("role"),
                item.get("category"),
                item.get("is_active"),
                item.get("has_access"),
                item.get("project_allowed"),
                item.get("discipline_allowed"),
                item.get("projects_restricted"),
                item.get("disciplines_restricted"),
                ",".join(item.get("effective_projects", [])),
                ",".join(item.get("effective_disciplines", [])),
                project or "",
                discipline or "",
            ]
        )
    return buffer.getvalue(), f"permissions_access_report_{project or 'ALL'}_{discipline or 'ALL'}.csv"


def user_access_report_payload(
    db: Session,
    *,
    user_id: int,
    include_catalog: bool,
    allowed_permissions_loader: AllowedPermissionLoader,
) -> Dict[str, Any]:
    user = (
        db.query(DbUser)
        .options(joinedload(DbUser.organization))
        .filter(DbUser.id == user_id)
        .first()
    )
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    access = resolve_effective_access(user)
    role = access.effective_role
    category = access.permission_category
    permission_source = "full_access"
    if not access.full_access:
        has_category_rows = (
            db.query(RoleCategoryPermission.id)
            .filter(RoleCategoryPermission.category == category, RoleCategoryPermission.role == role)
            .first()
            is not None
        )
        if has_category_rows:
            permission_source = "category_matrix"
        else:
            has_role_rows = db.query(RolePermission.id).filter(RolePermission.role == role).first() is not None
            permission_source = "role_matrix" if has_role_rows else "static_fallback"

    allowed = allowed_permissions_loader(db, role, category=category)
    capabilities = {
        permission: ("*" in allowed or permission in allowed)
        for permission in permission_keys()
    }
    navigation = build_navigation_state(capabilities, category=category, effective_role=role)
    role_scope = load_scope_rules(db, category=category).get(role, {"projects": [], "disciplines": []})
    organization_scope = {"projects": organization_project_scope(db, user), "disciplines": []}
    user_scope = load_user_scope_rules(db).get(str(user_id), {"projects": [], "disciplines": []})
    projects, projects_restricted = effective_scope_values(
        role_scope.get("projects", []),
        organization_scope.get("projects", []),
        user_scope.get("projects", []),
    )
    disciplines, disciplines_restricted = effective_scope_values(
        role_scope.get("disciplines", []),
        user_scope.get("disciplines", []),
    )

    payload: Dict[str, Any] = {
        "ok": True,
        "category": category,
        "user": {
            "id": user.id,
            "email": user.email,
            "full_name": user.full_name,
            "role": role,
            "organization_role": user.organization_role,
            "effective_role": role,
            "category": category,
            "organization_type": access.organization_type,
            "is_system_admin": access.is_system_admin,
            "is_active": user.is_active,
            "permission_source": permission_source,
        },
        "capabilities": capabilities,
        "granted_permissions": sorted(
            permission for permission, is_allowed in capabilities.items() if is_allowed
        ),
        "denied_permissions_sample": sorted(
            permission for permission, is_allowed in capabilities.items() if not is_allowed
        )[:25],
        "navigation": navigation,
        "navigation_diagnostics": build_navigation_diagnostics(navigation, category=category),
        "role_scope": role_scope,
        "organization_scope": organization_scope,
        "user_scope": user_scope,
        "effective_scope": {
            "projects": projects,
            "disciplines": disciplines,
            "projects_restricted": projects_restricted,
            "disciplines_restricted": disciplines_restricted,
        },
    }

    if include_catalog:
        all_projects = {
            code: (name_e or name_p or code)
            for code, name_e, name_p in db.query(Project.code, Project.name_e, Project.name_p).all()
        }
        all_disciplines = {
            code: (name_e or name_p or code)
            for code, name_e, name_p in db.query(Discipline.code, Discipline.name_e, Discipline.name_p).all()
        }
        payload["effective_scope_catalog"] = {
            "projects": [{"code": code, "name": all_projects.get(code, code)} for code in projects],
            "disciplines": [{"code": code, "name": all_disciplines.get(code, code)} for code in disciplines],
        }
    return payload


def audit_logs_payload(
    db: Session,
    *,
    limit: Optional[int],
    page: int,
    page_size: int,
    offset: Optional[int],
    action: Optional[str],
    target_type: Optional[str],
    target_key: Optional[str],
) -> Dict[str, Any]:
    q = db.query(SettingsAuditLog)
    if action:
        q = q.filter(SettingsAuditLog.action == _norm(action))
    if target_type:
        q = q.filter(SettingsAuditLog.target_type == _norm(target_type))
    if target_key:
        q = q.filter(SettingsAuditLog.target_key == _norm(target_key))

    effective_page_size = int(limit) if limit is not None else int(page_size)
    effective_offset = int(offset) if offset is not None else (int(page) - 1) * effective_page_size
    total = q.count()
    rows = (
        q.order_by(SettingsAuditLog.created_at.desc())
        .offset(effective_offset)
        .limit(effective_page_size)
        .all()
    )

    total_pages = max(1, (total + effective_page_size - 1) // effective_page_size)
    current_page = (effective_offset // effective_page_size) + 1
    return {
        "ok": True,
        "pagination": {
            "total": total,
            "page": current_page,
            "page_size": effective_page_size,
            "offset": effective_offset,
            "count": len(rows),
            "total_pages": total_pages,
        },
        "items": [
            {
                "id": row.id,
                "action": row.action,
                "target_type": row.target_type,
                "target_key": row.target_key,
                "actor_user_id": row.actor_user_id,
                "actor_email": row.actor_email,
                "actor_name": row.actor_name,
                "before_json": row.before_json,
                "after_json": row.after_json,
                "created_at": row.created_at.isoformat() if row.created_at else None,
            }
            for row in rows
        ],
    }
