# app/api/v1/routers/settings.py
from __future__ import annotations

import io
import json
import re
from urllib.parse import urlparse
from datetime import datetime
from typing import Optional, List, Dict, Any
import traceback  # ✅ برای لاگ خطاهای دقیق

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Response, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import func, inspect, or_
from sqlalchemy.orm import Session, joinedload, load_only, selectinload
from sqlalchemy.exc import IntegrityError

from app.api.dependencies import _load_allowed_permissions, get_db, require_permission
from app.core.config import settings
from app.core.redaction import redact_secrets
from app.core.organizations import (
    ALL_ORG_TYPES,
    DEFAULT_PERMISSION_CATEGORY,
    PERMISSION_CATEGORIES,
    normalize_permission_category,
)
from app.db.models import (
    Project, Phase, Discipline, Package, Level,
    SettingsKV, Block, MdrCategory, DocStatus, User as DbUser, Organization, WorkboardItem,
    OrganizationApprovalRoute, OrganizationContract,
    RoleCategoryDisciplineScope, RoleCategoryPermission, RoleCategoryProjectScope,
    RolePermission, RoleProjectScope, RoleDisciplineScope,
    UserProjectScope, UserDisciplineScope,
    SettingsAuditLog,
    PowerBiApiToken,
    Correspondence, CorrespondenceAction, CorrespondenceAttachment,
    CorrespondenceCategory, CorrespondenceDepartment, DocumentTag, IssuingEntity,
    WorkflowStatus, WorkflowTransition, TechSubtype, ReviewResult,
    SiteLogActivityCatalog, SiteLogRoleCatalog, SiteLogWorkSectionCatalog, SiteLogLocationCatalog, SiteLogEquipmentCatalog, SiteLogMaterialCatalog, SiteLogUnitCatalog, SiteLogEquipmentStatusCatalog,
    SiteLogAttachmentTypeCatalog, SiteLogIssueTypeCatalog, SiteLogShiftCatalog, SiteLogWeatherCatalog,
    SiteLogActivityPaymentItem, SiteLogActivityPmsMapping, SiteLogActivityPmsStep, SiteLogPmsTemplate, SiteLogPmsTemplateStep,
    PaymentContractItem, PaymentContractItemPmsRule,
)

# ✅ استفاده از سرویس Seed
from app.services import seed_service
from app.services import site_log_activity_catalog as activity_catalog_service
from app.services import organizations_settings as organizations_settings_service
from app.services import permissions_settings as permissions_settings_service
from app.services import settings_storage as settings_storage_service
from app.services.storage_policy import (
    DEFAULT_BIM_REVIT_INTEGRATION,
    get_bim_revit_integration,
    set_bim_revit_integration,
)
from app.services.bim_revit_security import encrypt_plugin_secret, generate_plugin_secret
from app.services.power_bi_tokens import (
    POWER_BI_DEFAULT_SCOPES,
    create_power_bi_token,
    serialize_power_bi_token,
)
from app.services import tag_service
from app.services.transmittal_options import (
    get_transmittal_parties,
    set_transmittal_parties,
)

router = APIRouter(
    prefix="/settings",
    tags=["settings"],
    dependencies=[Depends(require_permission("settings:read"))],
)

KV_RESERVED_KEYS = {
    "transmittal.state.v1",
    "rbac.matrix.v1",
    "rbac.scope.v1",
    "rbac.user_scope.v1",
}
KV_ALLOWED_WRITE_PREFIXES = ("ui.", "feature.", "custom.")
# -----------------------------
# Helpers
# -----------------------------
def _db_overview_payload() -> dict[str, str]:
    masked = settings.masked_database_url()
    return {
        "url": masked,
        "env": str(settings.APP_ENV or ""),
    }


# -----------------------------
# Pydantic Schemas
# -----------------------------
class ProjectIn(BaseModel):
    code: str = Field(..., min_length=1, max_length=50)
    name_e: Optional[str] = Field(default=None, max_length=255)
    name_p: Optional[str] = Field(default=None, max_length=255)
    project_name: Optional[str] = Field(default=None, max_length=255)
    root_path: Optional[str] = Field(default=None, max_length=1024)
    is_active: Optional[bool] = None
    docnum_template: Optional[str] = Field(default=None, max_length=2000)

class PhaseIn(BaseModel):
    ph_code: str = Field(..., min_length=1, max_length=10)
    name_e: str = Field(..., min_length=1, max_length=255)
    name_p: str = Field(..., min_length=1, max_length=255)

class DisciplineIn(BaseModel):
    code: str = Field(..., min_length=1, max_length=20)
    name_e: str = Field(..., min_length=1, max_length=255)
    name_p: Optional[str] = Field(default=None, max_length=255)

class PackageIn(BaseModel):
    discipline_code: str = Field(..., min_length=1, max_length=20)
    package_code: Optional[str] = Field(default=None, max_length=30)
    name_e: str = Field(..., min_length=1, max_length=255)
    name_p: Optional[str] = Field(default=None, max_length=255)

class LevelIn(BaseModel):
    code: str = Field(..., min_length=1, max_length=20)
    name_e: Optional[str] = Field(default=None, max_length=255)
    name_p: Optional[str] = Field(default=None, max_length=255)
    sort_order: int = 0

class LevelDeleteIn(BaseModel):
    code: str

class KvIn(BaseModel):
    key: str = Field(..., min_length=1, max_length=120)
    value: str = Field(..., min_length=0, max_length=5000)

class StoragePathsIn(BaseModel):
    mdr_storage_path: str = Field(..., min_length=1, max_length=1024)
    correspondence_storage_path: str = Field(..., min_length=1, max_length=1024)
    site_log_storage_path: Optional[str] = Field(default=None, max_length=1024)
    network_username: Optional[str] = Field(default=None, max_length=255)
    network_password: Optional[str] = Field(default=None, max_length=255)

class StoragePolicyIn(BaseModel):
    enforcement_mode: Optional[str] = Field(default=None, max_length=20)
    allowed_mimes: Optional[List[str]] = None
    allowed_mimes_by_kind: Optional[Dict[str, List[str]]] = None
    blocked_extensions: Optional[List[str]] = None
    dangerous_mimes: Optional[List[str]] = None
    max_size_mb: Optional[Dict[str, int]] = None


class StorageIntegrationsIn(BaseModel):
    primary: Optional[Dict[str, Any]] = None
    mirror: Optional[Dict[str, Any]] = None
    google_drive: Optional[Dict[str, Any]] = None
    openproject: Optional[Dict[str, Any]] = None
    nextcloud: Optional[Dict[str, Any]] = None
    local_cache: Optional[Dict[str, Any]] = None


class BimRevitSettingsIn(BaseModel):
    enabled: Optional[bool] = None
    api_endpoint_url: Optional[str] = Field(default=None, max_length=1024)
    require_plugin_signature: Optional[bool] = None
    plugin_key_id: Optional[str] = Field(default=None, max_length=128)
    plugin_secret: Optional[str] = Field(default=None, max_length=512)
    default_category_id: Optional[int] = Field(default=None, ge=1)
    default_folder_id: Optional[int] = Field(default=None, ge=1)
    allowed_mime: Optional[List[str]] = None
    max_batch_size: Optional[int] = Field(default=None, ge=1, le=5000)


class PowerBiTokenMintIn(BaseModel):
    name: str = Field(default="Power BI Dashboard", min_length=1, max_length=255)
    expires_at: Optional[datetime] = None
    allowed_project_codes: Optional[List[str]] = None
    allowed_report_sections: Optional[List[str]] = None
    allowed_ip_ranges: Optional[List[str]] = None


class BlockIn(BaseModel):
    project_code: str = Field(..., min_length=1, max_length=50)
    code: str = Field(..., min_length=1, max_length=10)
    name_e: Optional[str] = Field(default=None, max_length=255)
    name_p: Optional[str] = Field(default=None, max_length=255)
    sort_order: int = 0
    is_active: bool = True

class BlockDeleteIn(BaseModel):
    project_code: str
    code: str
    hard_delete: bool = False

class MdrCategoryIn(BaseModel):
    code: str = Field(..., min_length=1, max_length=10)
    name_e: str = Field(..., min_length=1, max_length=255)
    name_p: Optional[str] = Field(default=None, max_length=255)
    folder_name: Optional[str] = Field(default=None, max_length=255)
    sort_order: int = 0
    is_active: bool = True

class MdrCategoryDeleteIn(BaseModel):
    code: str
    hard_delete: bool = False

class ProjectDeleteIn(BaseModel):
    code: str
    hard_delete: bool = False

class PhaseDeleteIn(BaseModel):
    ph_code: str

class DisciplineDeleteIn(BaseModel):
    code: str

class PackageDeleteIn(BaseModel):
    discipline_code: str
    package_code: str

class DocStatusIn(BaseModel):
    code: str = Field(..., min_length=1, max_length=20)
    name: str = Field(..., min_length=1, max_length=100)
    description: Optional[str] = Field(default=None, max_length=255)
    sort_order: int = 0

class DocStatusDeleteIn(BaseModel):
    code: str

class CorrespondenceIssuingIn(BaseModel):
    code: str = Field(..., min_length=1, max_length=20)
    name_e: str = Field(..., min_length=1, max_length=255)
    name_p: Optional[str] = Field(default=None, max_length=255)
    project_code: Optional[str] = Field(default=None, max_length=50)
    is_active: bool = True
    sort_order: int = 0

class CorrespondenceIssuingDeleteIn(BaseModel):
    code: str
    hard_delete: bool = False

class CorrespondenceCategoryIn(BaseModel):
    code: str = Field(..., min_length=1, max_length=20)
    name_e: str = Field(..., min_length=1, max_length=255)
    name_p: Optional[str] = Field(default=None, max_length=255)
    is_active: bool = True
    sort_order: int = 0

class CorrespondenceCategoryDeleteIn(BaseModel):
    code: str
    hard_delete: bool = False


class CorrespondenceDepartmentIn(BaseModel):
    code: str = Field(..., min_length=1, max_length=32)
    name_e: str = Field(..., min_length=1, max_length=255)
    name_p: Optional[str] = Field(default=None, max_length=255)
    is_active: bool = True
    sort_order: int = 0


class CorrespondenceDepartmentDeleteIn(BaseModel):
    code: str
    hard_delete: bool = False


class DocumentTagSettingIn(BaseModel):
    id: Optional[int] = Field(default=None, ge=1)
    name: str = Field(..., min_length=1, max_length=64)
    color: Optional[str] = Field(default=None, max_length=16)


class DocumentTagSettingDeleteIn(BaseModel):
    id: int = Field(..., ge=1)


class CorrespondenceTagIn(BaseModel):
    id: Optional[int] = Field(default=None, ge=1)
    name: str = Field(..., min_length=1, max_length=64)
    color: Optional[str] = Field(default=None, max_length=16)


class CorrespondenceTagDeleteIn(BaseModel):
    id: int = Field(..., ge=1)


class TransmittalPartyOptionIn(BaseModel):
    code: str = Field(..., min_length=1, max_length=20)
    label: str = Field(..., min_length=1, max_length=100)
    is_active: bool = True
    sort_order: int = 0


class TransmittalPartiesIn(BaseModel):
    direction_options: List[TransmittalPartyOptionIn] = Field(default_factory=list)
    recipient_options: List[TransmittalPartyOptionIn] = Field(default_factory=list)


class WorkflowStatusIn(BaseModel):
    id: Optional[int] = Field(default=None, ge=1)
    item_type: str = Field(..., min_length=1, max_length=16)
    code: str = Field(..., min_length=1, max_length=64)
    label: str = Field(..., min_length=1, max_length=128)
    is_terminal: bool = False
    sort_order: int = 0
    is_active: bool = True


class WorkflowTransitionIn(BaseModel):
    id: Optional[int] = Field(default=None, ge=1)
    item_type: str = Field(..., min_length=1, max_length=16)
    from_status_code: str = Field(..., min_length=1, max_length=64)
    to_status_code: str = Field(..., min_length=1, max_length=64)
    requires_note: bool = False
    is_active: bool = True


class TechSubtypeIn(BaseModel):
    code: str = Field(..., min_length=1, max_length=32)
    label: str = Field(..., min_length=1, max_length=128)
    sort_order: int = 0
    is_active: bool = True


class ReviewResultIn(BaseModel):
    code: str = Field(..., min_length=1, max_length=32)
    label: str = Field(..., min_length=1, max_length=128)
    sort_order: int = 0
    is_active: bool = True


class OrganizationContractIn(BaseModel):
    id: Optional[int] = Field(default=None, ge=1)
    contract_number: Optional[str] = Field(default=None, max_length=128)
    subject: Optional[str] = Field(default=None, max_length=500)
    project_code: Optional[str] = Field(default=None, max_length=50)
    block_id: Optional[int] = Field(default=None, ge=1)
    block_ids: Optional[List[int]] = None


class OrganizationApprovalRouteIn(BaseModel):
    id: Optional[int] = Field(default=None, ge=1)
    approver_org_id: int = Field(..., ge=1)
    project_code: Optional[str] = Field(default=None, max_length=50)
    organization_contract_id: Optional[int] = Field(default=None, ge=1)
    applies_to_permit_qc: bool = True
    applies_to_site_log: bool = True
    applies_to_comm_items: bool = True
    is_default: bool = False
    is_active: bool = True
    sort_order: int = 0


class OrganizationIn(BaseModel):
    id: Optional[int] = Field(default=None, ge=1)
    code: str = Field(..., min_length=1, max_length=64)
    name: str = Field(..., min_length=1, max_length=255)
    org_type: str = Field(default="contractor", min_length=1, max_length=32)
    parent_id: Optional[int] = Field(default=None, ge=1)
    is_active: bool = True
    project_codes: Optional[List[str]] = None
    contracts: Optional[List[OrganizationContractIn]] = None
    approval_routes: Optional[List[OrganizationApprovalRouteIn]] = None


class OrganizationDeleteIn(BaseModel):
    id: Optional[int] = Field(default=None, ge=1)
    code: Optional[str] = Field(default=None, max_length=64)
    hard_delete: bool = False


class PermissionMatrixIn(BaseModel):
    matrix: Dict[str, Dict[str, bool]]


class PermissionScopeIn(BaseModel):
    scope: Dict[str, Dict[str, List[str]]]


class UserPermissionScopeIn(BaseModel):
    user_id: int
    projects: List[str] = Field(default_factory=list)
    disciplines: List[str] = Field(default_factory=list)


class SiteLogCatalogUpsertIn(BaseModel):
    catalog_type: str = Field(..., min_length=1, max_length=32)
    id: Optional[int] = Field(default=None, ge=1)
    project_code: Optional[str] = Field(default=None, max_length=50)
    code: Optional[str] = Field(default=None, max_length=32)
    label: str = Field(..., min_length=1, max_length=255)
    floor_code: Optional[str] = Field(default=None, max_length=20)
    category: Optional[str] = Field(default=None, max_length=128)
    main_group: Optional[str] = Field(default=None, max_length=255)
    subgroup: Optional[str] = Field(default=None, max_length=255)
    unit: Optional[str] = Field(default=None, max_length=64)
    sort_order: int = 0
    is_active: bool = True


class SiteLogCatalogBulkItemIn(BaseModel):
    project_code: Optional[str] = Field(default=None, max_length=50)
    code: Optional[str] = Field(default=None, max_length=128)
    label: str = Field(..., min_length=1, max_length=255)
    floor_code: Optional[str] = Field(default=None, max_length=20)
    category: Optional[str] = Field(default=None, max_length=128)
    main_group: Optional[str] = Field(default=None, max_length=255)
    subgroup: Optional[str] = Field(default=None, max_length=255)
    unit: Optional[str] = Field(default=None, max_length=64)
    sort_order: Optional[int] = None
    is_active: bool = True


class SiteLogCatalogBulkUpsertIn(BaseModel):
    catalog_type: str = Field(..., min_length=1, max_length=32)
    items: List[SiteLogCatalogBulkItemIn] = Field(..., min_length=1, max_length=500)
    overwrite_existing: bool = False


class SiteLogCatalogDeleteIn(BaseModel):
    catalog_type: str = Field(..., min_length=1, max_length=32)
    id: int = Field(..., ge=1)


class SiteLogActivityCatalogUpsertIn(BaseModel):
    id: Optional[int] = Field(default=None, ge=1)
    project_code: str = Field(..., min_length=1, max_length=50)
    organization_id: Optional[int] = Field(default=None, ge=1)
    organization_contract_id: Optional[int] = Field(default=None, ge=1)
    payment_contract_item_id: Optional[int] = Field(default=None, ge=1)
    activity_code: str = Field(..., min_length=1, max_length=64)
    activity_title: str = Field(..., min_length=1, max_length=255)
    activity_type: Optional[str] = Field(default=None, max_length=128)
    activity_type_code: Optional[str] = Field(default=None, max_length=64)
    floor: Optional[str] = Field(default=None, max_length=64)
    wbs_code: Optional[str] = Field(default=None, max_length=64)
    work_package: Optional[str] = Field(default=None, max_length=64)
    default_quantity: Optional[float] = Field(default=None, ge=0)
    default_location: Optional[str] = Field(default=None, max_length=255)
    direction_location: Optional[str] = Field(default=None, max_length=255)
    default_unit: Optional[str] = Field(default=None, max_length=64)
    sort_order: int = 0
    is_active: bool = True


class SiteLogActivityCatalogDeleteIn(BaseModel):
    id: int = Field(..., ge=1)


class PaymentContractItemUpsertIn(BaseModel):
    id: Optional[int] = Field(default=None, ge=1)
    project_code: str = Field(..., min_length=1, max_length=50)
    organization_id: Optional[int] = Field(default=None, ge=1)
    organization_contract_id: Optional[int] = Field(default=None, ge=1)
    item_code: str = Field(..., min_length=1, max_length=64)
    title: str = Field(..., min_length=1)
    description: Optional[str] = None
    unit: Optional[str] = Field(default=None, max_length=64)
    contract_quantity: Optional[float] = Field(default=None, ge=0)
    unit_rate: Optional[float] = Field(default=None, ge=0)
    sort_order: int = 0
    is_active: bool = True


class PaymentContractItemDeleteIn(BaseModel):
    id: int = Field(..., ge=1)


class PaymentContractItemPmsRuleIn(BaseModel):
    id: Optional[int] = Field(default=None, ge=1)
    pms_template_id: int = Field(..., ge=1)
    unlock_step_code: str = Field(..., min_length=1, max_length=64)


class PaymentContractItemPmsRulesIn(BaseModel):
    rules: List[PaymentContractItemPmsRuleIn] = Field(default_factory=list)


class SiteLogActivityCatalogBulkUpdateIn(BaseModel):
    activity_ids: List[int] = Field(..., min_length=1)
    organization_id: Optional[int] = Field(default=None, ge=1)
    organization_contract_id: Optional[int] = Field(default=None, ge=1)
    payment_contract_item_id: Optional[int] = Field(default=None, ge=1)
    payment_contract_item_ids: Optional[List[int]] = None
    work_package: Optional[str] = Field(default=None, max_length=64)


class SiteLogActivityBoqDeleteIn(BaseModel):
    activity_id: int = Field(..., ge=1)
    payment_contract_item_id: int = Field(..., ge=1)


class SiteLogPmsStepIn(BaseModel):
    id: Optional[int] = Field(default=None, ge=1)
    step_code: str = Field(..., min_length=1, max_length=64)
    step_title: str = Field(..., min_length=1, max_length=255)
    weight_pct: float = Field(default=0, ge=0, le=100)
    sort_order: int = 0
    is_active: bool = True


class SiteLogPmsTemplateUpsertIn(BaseModel):
    id: Optional[int] = Field(default=None, ge=1)
    code: str = Field(..., min_length=1, max_length=64)
    title: str = Field(..., min_length=1, max_length=255)
    description: Optional[str] = None
    sort_order: int = 0
    is_active: bool = True
    steps: List[SiteLogPmsStepIn] = Field(default_factory=list)


class SiteLogPmsTemplateDeleteIn(BaseModel):
    id: int = Field(..., ge=1)


class SiteLogPmsMappingApplyIn(BaseModel):
    activity_ids: List[int] = Field(..., min_length=1)
    template_id: Optional[int] = Field(default=None, ge=1)
    template_code: Optional[str] = Field(default=None, max_length=64)
    overwrite: bool = False


class SiteLogPmsMappingDeleteIn(BaseModel):
    activity_id: Optional[int] = Field(default=None, ge=1)
    activity_ids: List[int] = Field(default_factory=list)


class SiteLogPmsMappingReapplyIn(BaseModel):
    activity_ids: List[int] = Field(..., min_length=1)


# -----------------------------
# Helpers
# -----------------------------
def _norm(s: Any) -> str:
    if s is None: return ""
    return str(s).strip()

def _upper(s: Any) -> str:
    return _norm(s).upper()


def _to_iso(value: Any) -> str | None:
    if isinstance(value, datetime):
        return value.isoformat()
    return None


def _db_has_table(db: Session, table_name: str) -> bool:
    try:
        return bool(inspect(db.get_bind()).has_table(table_name))
    except Exception:
        return False


SITE_LOG_CATALOG_MODELS: Dict[str, Any] = {
    "role": SiteLogRoleCatalog,
    "work_section": SiteLogWorkSectionCatalog,
    "location": SiteLogLocationCatalog,
    "equipment": SiteLogEquipmentCatalog,
    "material": SiteLogMaterialCatalog,
    "unit": SiteLogUnitCatalog,
    "equipment_status": SiteLogEquipmentStatusCatalog,
    "attachment_type": SiteLogAttachmentTypeCatalog,
    "issue_type": SiteLogIssueTypeCatalog,
    "shift": SiteLogShiftCatalog,
    "weather": SiteLogWeatherCatalog,
}

SITE_LOG_CATALOG_TITLES: Dict[str, str] = {
    "role": "فهرست نقش‌ها",
    "equipment": "فهرست تجهیزات",
    "material": "فهرست مصالح",
    "unit": "فهرست واحدها",
    "equipment_status": "فهرست وضعیت تجهیزات",
    "attachment_type": "فهرست نوع پیوست گزارش",
    "issue_type": "فهرست نوع موانع",
}
SITE_LOG_CATALOG_TITLES.update(
    {
        "shift": "فهرست شیفت‌های گزارش",
        "weather": "فهرست وضعیت‌های جوی",
    }
)


SITE_LOG_CATALOG_TITLES["work_section"] = "فهرست واحد / بخش کاری نفرات"
SITE_LOG_CATALOG_TITLES["location"] = "فهرست محل‌های پروژه"


SITE_LOG_BULK_CATALOG_PREFIXES: Dict[str, str] = {
    "equipment": "EQP",
    "material": "MAT",
}


def _normalize_site_log_catalog_type_or_400(value: Optional[str]) -> str:
    key = _norm(value).lower()
    if key not in SITE_LOG_CATALOG_MODELS:
        raise HTTPException(status_code=400, detail=f"Invalid catalog_type: {value}")
    return key


def _site_log_catalog_model(catalog_type: str):
    return SITE_LOG_CATALOG_MODELS[_normalize_site_log_catalog_type_or_400(catalog_type)]


SITE_LOG_MATERIAL_EXTRA_COLUMNS = ("category", "main_group", "subgroup", "unit")
SITE_LOG_LOCATION_EXTRA_COLUMNS = ("floor_code",)


def _site_log_catalog_column_names(db: Session, catalog_type: str) -> set[str]:
    model = _site_log_catalog_model(catalog_type)
    try:
        return {column["name"] for column in inspect(db.get_bind()).get_columns(model.__tablename__)}
    except Exception:
        return set()


def _site_log_catalog_supports_material_meta(db: Session, catalog_type: str) -> bool:
    if _normalize_site_log_catalog_type_or_400(catalog_type) != "material":
        return False
    column_names = _site_log_catalog_column_names(db, "material")
    return all(name in column_names for name in SITE_LOG_MATERIAL_EXTRA_COLUMNS)


def _site_log_catalog_supports_location_floor(db: Session, catalog_type: str) -> bool:
    if _normalize_site_log_catalog_type_or_400(catalog_type) != "location":
        return False
    column_names = _site_log_catalog_column_names(db, "location")
    return all(name in column_names for name in SITE_LOG_LOCATION_EXTRA_COLUMNS)


def _site_log_catalog_query(db: Session, catalog_type: str):
    model = _site_log_catalog_model(catalog_type)
    if catalog_type == "material" and not _site_log_catalog_supports_material_meta(db, catalog_type):
        return db.query(model).options(
            load_only(model.id, model.code, model.label, model.sort_order, model.is_active)
        )
    if catalog_type == "location" and not _site_log_catalog_supports_location_floor(db, catalog_type):
        return db.query(model).options(
            load_only(model.id, model.project_code, model.code, model.label, model.sort_order, model.is_active)
        )
    return db.query(model)


def _apply_material_catalog_meta(row: Any, payload: Any, *, enabled: bool) -> None:
    if not enabled:
        return
    raw_fields = payload.model_fields_set if hasattr(payload, "model_fields_set") else getattr(payload, "__fields_set__", set())
    provided_fields = set(raw_fields or set())
    for field_name in SITE_LOG_MATERIAL_EXTRA_COLUMNS:
        if field_name not in provided_fields:
            continue
        setattr(row, field_name, _norm(getattr(payload, field_name, None)) or None)


def _level_label(row: Any) -> str:
    if not row:
        return ""
    code = _upper(getattr(row, "code", None))
    label = _norm(getattr(row, "name_p", None)) or _norm(getattr(row, "name_e", None))
    return " - ".join(part for part in (code, label) if part)


def _serialize_level_option(row: Level) -> Dict[str, Any]:
    return {
        "code": _upper(row.code),
        "value": _upper(row.code),
        "label": _level_label(row) or _upper(row.code),
        "name_e": _norm(row.name_e) or None,
        "name_p": _norm(row.name_p) or None,
        "sort_order": int(row.sort_order or 0),
    }


def _normalize_location_floor_or_400(db: Session, floor_code: str | None) -> str | None:
    code = _upper(floor_code)
    if not code:
        return None
    level = db.query(Level).filter(func.upper(Level.code) == code).first()
    if not level:
        raise HTTPException(status_code=400, detail=f"طبقه {code} در فهرست طبقات سیستم ثبت نشده است.")
    return _upper(level.code)


def _new_site_log_catalog_row(db: Session, catalog_type: str, code: str, *, project_code: str | None = None):
    model = _site_log_catalog_model(catalog_type)
    if catalog_type == "material" and not _site_log_catalog_supports_material_meta(db, catalog_type):
        db.execute(
            model.__table__.insert().values(
                code=code,
                label=code,
                sort_order=0,
                is_active=True,
            )
        )
        db.flush()
        return _site_log_catalog_query(db, catalog_type).filter(func.upper(model.code) == code).order_by(model.id.desc()).first()
    row = model(code=code, **({"project_code": project_code} if catalog_type == "location" else {}))
    db.add(row)
    return row


def _next_site_log_bulk_code(db: Session, model: Any, prefix: str, used_codes: set[str]) -> str:
    prefix_value = _upper(prefix) or "CAT"
    max_number = 0
    for (raw_code,) in db.query(model.code).filter(func.upper(model.code).like(f"{prefix_value}%")).all():
        code = _upper(raw_code)
        suffix = code[len(prefix_value):]
        if suffix.isdigit():
            max_number = max(max_number, int(suffix))

    next_number = max_number + 1
    while True:
        code = f"{prefix_value}{next_number:04d}"
        if code not in used_codes:
            used_codes.add(code)
            return code
        next_number += 1


def _serialize_site_log_catalog_row(row: Any) -> Dict[str, Any]:
    loaded = getattr(row, "__dict__", {}) or {}
    floor_code = _upper(loaded.get("floor_code")) if "floor_code" in loaded else None
    floor_row = loaded.get("floor")
    return {
        "id": int(getattr(row, "id", 0) or 0),
        "project_code": _upper(getattr(row, "project_code", None)) or None,
        "code": _upper(getattr(row, "code", None)),
        "label": _norm(getattr(row, "label", None)),
        "floor_code": floor_code,
        "floor_label": _level_label(floor_row) if floor_row else floor_code,
        "category": _norm(loaded.get("category")) or None,
        "main_group": _norm(loaded.get("main_group")) or None,
        "subgroup": _norm(loaded.get("subgroup")) or None,
        "unit": _norm(loaded.get("unit")) or None,
        "sort_order": int(getattr(row, "sort_order", 0) or 0),
        "is_active": bool(getattr(row, "is_active", False)),
    }


def _load_site_log_catalog_items(db: Session, catalog_type: str) -> List[Dict[str, Any]]:
    model = _site_log_catalog_model(catalog_type)
    if not _db_has_table(db, model.__tablename__):
        return []
    order_columns = [model.sort_order.asc(), model.code.asc(), model.id.asc()]
    if catalog_type == "location":
        order_columns.insert(0, model.project_code.asc())
    query = _site_log_catalog_query(db, catalog_type)
    if catalog_type == "location" and _site_log_catalog_supports_location_floor(db, catalog_type):
        query = query.options(joinedload(model.floor))
    rows = query.order_by(*order_columns).all()
    return [_serialize_site_log_catalog_row(row) for row in rows]


def _load_site_log_catalogs_payload(db: Session) -> Dict[str, List[Dict[str, Any]]]:
    return {
        catalog_type: _load_site_log_catalog_items(db, catalog_type)
        for catalog_type in SITE_LOG_CATALOG_MODELS.keys()
    }


def _activity_scope_code(organization_id: int | None, organization_contract_id: int | None) -> str:
    if organization_contract_id:
        return "contract"
    if organization_id:
        return "organization"
    return "project"


def _serialize_activity_payment_item(item: PaymentContractItem | None) -> Dict[str, Any] | None:
    if not item:
        return None
    contract = getattr(item, "organization_contract", None)
    organization = getattr(item, "organization", None)
    return {
        "id": int(item.id or 0),
        "payment_contract_item_id": int(item.id or 0),
        "payment_item_code": _norm(getattr(item, "item_code", None)) or None,
        "payment_item_title": _norm(getattr(item, "title", None)) or None,
        "payment_unit": _norm(getattr(item, "unit", None)) or None,
        "payment_unit_rate": float(getattr(item, "unit_rate", 0)) if getattr(item, "unit_rate", None) is not None else None,
        "payment_contract_quantity": (
            float(getattr(item, "contract_quantity", 0))
            if getattr(item, "contract_quantity", None) is not None
            else None
        ),
        "payment_item_is_active": bool(getattr(item, "is_active", False)),
        "project_code": _upper(getattr(item, "project_code", None)),
        "organization_id": int(getattr(item, "organization_id", 0) or 0) or None,
        "organization_name": _norm(getattr(organization, "name", None)) or None,
        "organization_contract_id": int(getattr(item, "organization_contract_id", 0) or 0) or None,
        "contract_number": _norm(getattr(contract, "contract_number", None)) or None,
        "contract_subject": _norm(getattr(contract, "subject", None)) or None,
    }


def _activity_payment_items(row: SiteLogActivityCatalog) -> List[Dict[str, Any]]:
    links = sorted(
        list(getattr(row, "payment_item_links", []) or []),
        key=lambda link: int(getattr(link, "id", 0) or 0),
    )
    items = [
        item
        for item in (_serialize_activity_payment_item(getattr(link, "payment_contract_item", None)) for link in links)
        if item
    ]
    if not items:
        legacy = _serialize_activity_payment_item(getattr(row, "payment_contract_item", None))
        if legacy:
            items.append(legacy)
    return items


def _serialize_site_log_activity_catalog_row(row: SiteLogActivityCatalog) -> Dict[str, Any]:
    contract = row.organization_contract
    payment_item = getattr(row, "payment_contract_item", None)
    payment_items = _activity_payment_items(row)
    primary_payment = payment_items[0] if payment_items else None
    scope_code = _activity_scope_code(row.organization_id, row.organization_contract_id)
    pms_payload = _serialize_activity_pms_summary(getattr(row, "pms_mapping", None))
    return {
        "id": int(row.id or 0),
        "project_code": _upper(row.project_code),
        "project_name": _norm(getattr(getattr(row, "project", None), "name_e", None))
        or _norm(getattr(getattr(row, "project", None), "name_p", None))
        or _upper(row.project_code),
        "organization_id": int(row.organization_id or 0) or None,
        "organization_name": _norm(getattr(getattr(row, "organization", None), "name", None)) or None,
        "organization_contract_id": int(row.organization_contract_id or 0) or None,
        "contract_number": _norm(getattr(contract, "contract_number", None)) or None,
        "contract_subject": _norm(getattr(contract, "subject", None)) or None,
        "payment_contract_item_id": int((primary_payment or {}).get("payment_contract_item_id") or row.payment_contract_item_id or 0) or None,
        "payment_item_code": (primary_payment or {}).get("payment_item_code") or _norm(getattr(payment_item, "item_code", None)) or None,
        "payment_item_title": (primary_payment or {}).get("payment_item_title") or _norm(getattr(payment_item, "title", None)) or None,
        "payment_unit": (primary_payment or {}).get("payment_unit") or _norm(getattr(payment_item, "unit", None)) or None,
        "payment_unit_rate": (primary_payment or {}).get("payment_unit_rate"),
        "payment_contract_items": payment_items,
        "payment_contract_item_count": len(payment_items),
        "activity_code": _upper(row.activity_code),
        "activity_title": _norm(row.activity_title),
        "activity_type": _norm(row.activity_type) or None,
        "activity_type_code": _norm(row.activity_type_code) or None,
        "floor": _norm(row.floor) or None,
        "wbs_code": _norm(row.wbs_code) or None,
        "work_package": _norm(row.work_package) or None,
        "default_quantity": float(row.default_quantity) if row.default_quantity is not None else None,
        "default_location": _norm(row.default_location) or None,
        "direction_location": _norm(row.direction_location) or None,
        "default_unit": _norm(row.default_unit) or None,
        "sort_order": int(row.sort_order or 0),
        "is_active": bool(row.is_active),
        "scope_code": scope_code,
        "scope_label": (
            "سطح قرارداد"
            if scope_code == "contract"
            else "سطح سازمان" if scope_code == "organization" else "سطح پروژه"
        ),
        **pms_payload,
    }


def _serialize_payment_contract_item(row: PaymentContractItem) -> Dict[str, Any]:
    contract = getattr(row, "organization_contract", None)
    organization = getattr(row, "organization", None)
    active_pms_rules = [
        rule
        for rule in (getattr(row, "pms_rules", []) or [])
        if bool(getattr(rule, "is_active", False))
    ]
    pms_template_codes = sorted({_upper(getattr(rule, "pms_template_code", None)) for rule in active_pms_rules if _upper(getattr(rule, "pms_template_code", None))})
    return {
        "id": int(row.id or 0),
        "project_code": _upper(row.project_code),
        "organization_id": int(row.organization_id or 0) or None,
        "organization_name": _norm(getattr(organization, "name", None)) or None,
        "organization_contract_id": int(row.organization_contract_id or 0) or None,
        "contract_number": _norm(getattr(contract, "contract_number", None)) or None,
        "contract_subject": _norm(getattr(contract, "subject", None)) or None,
        "item_code": _upper(row.item_code),
        "title": _norm(row.title),
        "description": _norm(row.description) or None,
        "unit": _norm(row.unit) or None,
        "contract_quantity": float(row.contract_quantity) if row.contract_quantity is not None else None,
        "unit_rate": float(row.unit_rate) if row.unit_rate is not None else None,
        "sort_order": int(row.sort_order or 0),
        "is_active": bool(row.is_active),
        "activity_count": len(
            {
                int(getattr(item, "id", 0) or 0)
                for item in (getattr(row, "activity_catalog_rows", []) or [])
                if int(getattr(item, "id", 0) or 0) > 0
            }
            | {
                int(getattr(link, "activity_catalog_id", 0) or 0)
                for link in (getattr(row, "activity_catalog_links", []) or [])
                if int(getattr(link, "activity_catalog_id", 0) or 0) > 0
            }
        ),
        "pms_rule_count": len(active_pms_rules),
        "pms_template_codes": pms_template_codes,
    }


def _resolve_payment_contract_item_scope(
    db: Session,
    *,
    project_code: str | None,
    organization_id: int | None,
    organization_contract_id: int | None,
) -> tuple[str, int | None, OrganizationContract | None]:
    project_value = _check_optional_project_or_404(db, project_code)
    if not project_value:
        raise HTTPException(status_code=400, detail="project_code is required")
    organization_value = _check_optional_organization_or_404(db, organization_id)
    contract = None
    if organization_contract_id:
        contract = (
            db.query(OrganizationContract)
            .options(joinedload(OrganizationContract.block))
            .filter(OrganizationContract.id == int(organization_contract_id))
            .first()
        )
        if not contract:
            raise HTTPException(status_code=404, detail="Organization contract not found")
        if organization_value and int(contract.organization_id or 0) != int(organization_value):
            raise HTTPException(status_code=400, detail="Selected contract does not belong to the selected organization.")
        if organization_value is None:
            organization_value = int(contract.organization_id or 0) or None
    return project_value, organization_value, contract


def _resolve_activity_payment_contract_item(
    db: Session,
    *,
    payment_contract_item_id: int | None,
    project_code: str,
    organization_id: int | None,
    contract: OrganizationContract | None,
) -> tuple[PaymentContractItem | None, int | None, OrganizationContract | None]:
    if not payment_contract_item_id:
        return None, organization_id, contract
    item = (
        db.query(PaymentContractItem)
        .options(joinedload(PaymentContractItem.organization_contract))
        .filter(PaymentContractItem.id == int(payment_contract_item_id))
        .first()
    )
    if not item:
        raise HTTPException(status_code=404, detail="Payment contract item not found")
    if _upper(item.project_code) != _upper(project_code):
        raise HTTPException(status_code=400, detail="Selected payment contract item belongs to another project.")

    item_org_id = int(item.organization_id or 0) or None
    item_contract = getattr(item, "organization_contract", None)
    item_contract_id = int(item.organization_contract_id or 0) or None
    contract_id = int(getattr(contract, "id", 0) or 0) or None

    if item_org_id and organization_id and item_org_id != organization_id:
        raise HTTPException(status_code=400, detail="Selected payment contract item belongs to another organization.")
    if item_contract_id and contract_id and item_contract_id != contract_id:
        raise HTTPException(status_code=400, detail="Selected payment contract item belongs to another contract.")
    if item_contract_id and not contract:
        contract = item_contract
        organization_id = int(getattr(item_contract, "organization_id", 0) or 0) or item_org_id
    elif item_org_id and not organization_id:
        organization_id = item_org_id
    return item, organization_id, contract


def _ensure_activity_payment_item_link(
    db: Session,
    activity: SiteLogActivityCatalog,
    payment_item: PaymentContractItem,
) -> None:
    activity_id = int(activity.id or 0)
    payment_item_id = int(payment_item.id or 0)
    if activity_id <= 0 or payment_item_id <= 0:
        return
    exists = (
        db.query(SiteLogActivityPaymentItem.id)
        .filter(
            SiteLogActivityPaymentItem.activity_catalog_id == activity_id,
            SiteLogActivityPaymentItem.payment_contract_item_id == payment_item_id,
        )
        .first()
    )
    if not exists:
        db.add(
            SiteLogActivityPaymentItem(
                activity_catalog_id=activity_id,
                payment_contract_item_id=payment_item_id,
            )
        )
    if not activity.payment_contract_item_id:
        activity.payment_contract_item_id = payment_item_id


def _clear_activity_payment_item_links(db: Session, activity: SiteLogActivityCatalog) -> None:
    activity_id = int(activity.id or 0)
    if activity_id <= 0:
        return
    db.query(SiteLogActivityPaymentItem).filter(
        SiteLogActivityPaymentItem.activity_catalog_id == activity_id
    ).delete(synchronize_session=False)
    activity.payment_contract_item_id = None


def _reset_activity_payment_item_links(
    db: Session,
    activity: SiteLogActivityCatalog,
    payment_item: PaymentContractItem | None,
) -> None:
    _clear_activity_payment_item_links(db, activity)
    if payment_item:
        _ensure_activity_payment_item_link(db, activity, payment_item)
        activity.payment_contract_item_id = int(payment_item.id)


def _activity_payment_item_link_ids(db: Session, activity: SiteLogActivityCatalog) -> set[int]:
    activity_id = int(activity.id or 0)
    if activity_id <= 0:
        return set()
    return {
        int(item_id or 0)
        for (item_id,) in db.query(SiteLogActivityPaymentItem.payment_contract_item_id)
        .filter(SiteLogActivityPaymentItem.activity_catalog_id == activity_id)
        .all()
        if int(item_id or 0) > 0
    }


def _apply_activity_payment_item_form_value(
    db: Session,
    activity: SiteLogActivityCatalog,
    payment_item: PaymentContractItem | None,
) -> None:
    selected_id = int(getattr(payment_item, "id", 0) or 0)
    existing_ids = _activity_payment_item_link_ids(db, activity)
    if selected_id <= 0:
        _clear_activity_payment_item_links(db, activity)
        return
    if existing_ids and selected_id in existing_ids:
        activity.payment_contract_item_id = selected_id
        return
    _reset_activity_payment_item_links(db, activity, payment_item)


def _load_payment_contract_item_or_404(db: Session, item_id: int) -> PaymentContractItem:
    row = (
        db.query(PaymentContractItem)
        .options(
            joinedload(PaymentContractItem.organization),
            joinedload(PaymentContractItem.organization_contract),
            selectinload(PaymentContractItem.activity_catalog_rows),
            selectinload(PaymentContractItem.activity_catalog_links),
            selectinload(PaymentContractItem.pms_rules),
        )
        .filter(PaymentContractItem.id == int(item_id))
        .first()
    )
    if not row:
        raise HTTPException(status_code=404, detail="Payment contract item not found")
    return row


def _serialize_pms_step(row: SiteLogPmsTemplateStep | SiteLogActivityPmsStep) -> Dict[str, Any]:
    return {
        "id": int(getattr(row, "id", 0) or 0),
        "step_code": _upper(getattr(row, "step_code", None)),
        "step_title": _norm(getattr(row, "step_title", None)),
        "weight_pct": float(getattr(row, "weight_pct", 0) or 0),
        "sort_order": int(getattr(row, "sort_order", 0) or 0),
        "is_active": bool(getattr(row, "is_active", False)),
    }


def _active_template_steps(template: SiteLogPmsTemplate) -> List[SiteLogPmsTemplateStep]:
    return [
        step
        for step in sorted(template.steps or [], key=lambda item: (int(item.sort_order or 0), int(item.id or 0)))
        if bool(step.is_active)
    ]


def _template_weight_total(template: SiteLogPmsTemplate) -> float:
    return round(sum(float(step.weight_pct or 0) for step in _active_template_steps(template)), 6)


def _serialize_pms_template(row: SiteLogPmsTemplate, *, include_steps: bool = True) -> Dict[str, Any]:
    steps = sorted(row.steps or [], key=lambda item: (int(item.sort_order or 0), int(item.id or 0)))
    active_steps = [step for step in steps if bool(step.is_active)]
    payload: Dict[str, Any] = {
        "id": int(row.id or 0),
        "code": _upper(row.code),
        "title": _norm(row.title),
        "description": _norm(row.description) or None,
        "version": int(row.version or 1),
        "sort_order": int(row.sort_order or 0),
        "is_active": bool(row.is_active),
        "active_step_count": len(active_steps),
        "weight_total": _template_weight_total(row),
    }
    if include_steps:
        payload["steps"] = [_serialize_pms_step(step) for step in steps]
    return payload


def _serialize_activity_pms_summary(mapping: SiteLogActivityPmsMapping | None) -> Dict[str, Any]:
    if not mapping:
        return {
            "pms_mapping_id": None,
            "pms_template_id": None,
            "pms_template_code": None,
            "pms_template_title": None,
            "pms_snapshot_version": None,
            "pms_template_version": None,
            "pms_status": "none",
            "pms_status_label": "بدون PMS",
            "pms_steps": [],
        }
    template = mapping.template
    template_version = int(getattr(template, "version", None) or mapping.snapshot_version or 1)
    snapshot_version = int(mapping.snapshot_version or 1)
    status = "stale" if template_version != snapshot_version else "mapped"
    steps = [
        _serialize_pms_step(step)
        for step in sorted(mapping.steps or [], key=lambda item: (int(item.sort_order or 0), int(item.id or 0)))
        if bool(step.is_active)
    ]
    return {
        "pms_mapping_id": int(mapping.id or 0),
        "pms_template_id": int(mapping.template_id or 0),
        "pms_template_code": _upper(mapping.template_code),
        "pms_template_title": _norm(mapping.template_title),
        "pms_snapshot_version": snapshot_version,
        "pms_template_version": template_version,
        "pms_status": status,
        "pms_status_label": "قدیمی شده" if status == "stale" else "دارای PMS",
        "pms_steps": steps,
    }


def _payment_boq_pms_activity_rows(db: Session, item_id: int) -> List[SiteLogActivityCatalog]:
    return (
        db.query(SiteLogActivityCatalog)
        .options(
            joinedload(SiteLogActivityCatalog.pms_mapping).joinedload(SiteLogActivityPmsMapping.template),
            joinedload(SiteLogActivityCatalog.pms_mapping).selectinload(SiteLogActivityPmsMapping.steps),
            selectinload(SiteLogActivityCatalog.payment_item_links),
        )
        .outerjoin(
            SiteLogActivityPaymentItem,
            SiteLogActivityPaymentItem.activity_catalog_id == SiteLogActivityCatalog.id,
        )
        .filter(
            SiteLogActivityCatalog.is_active == True,
            or_(
                SiteLogActivityCatalog.payment_contract_item_id == int(item_id),
                SiteLogActivityPaymentItem.payment_contract_item_id == int(item_id),
            ),
        )
        .order_by(SiteLogActivityCatalog.project_code.asc(), SiteLogActivityCatalog.activity_code.asc())
        .distinct()
        .all()
    )


def _serialize_payment_boq_pms_rule(rule: PaymentContractItemPmsRule) -> Dict[str, Any]:
    return {
        "id": int(rule.id or 0),
        "payment_contract_item_id": int(rule.payment_contract_item_id or 0),
        "pms_template_id": int(rule.pms_template_id or 0) or None,
        "pms_template_code": _upper(rule.pms_template_code),
        "pms_template_title": _norm(rule.pms_template_title) or None,
        "pms_template_version": int(rule.pms_template_version or 0) or None,
        "unlock_step_code": _upper(rule.unlock_step_code),
        "unlock_step_title": _norm(rule.unlock_step_title) or None,
        "unlock_step_sort_order": int(rule.unlock_step_sort_order or 0),
        "is_active": bool(rule.is_active),
        "created_at": _to_iso(rule.created_at),
        "updated_at": _to_iso(rule.updated_at),
    }


def _payment_boq_pms_options_payload(db: Session, item: PaymentContractItem) -> Dict[str, Any]:
    rows = _payment_boq_pms_activity_rows(db, int(item.id or 0))
    templates: Dict[int, Dict[str, Any]] = {}
    for row in rows:
        mapping = getattr(row, "pms_mapping", None)
        if not mapping:
            continue
        template_id = int(getattr(mapping, "template_id", 0) or 0)
        if template_id <= 0:
            continue
        template = getattr(mapping, "template", None)
        entry = templates.setdefault(
            template_id,
            {
                "pms_template_id": template_id,
                "pms_template_code": _upper(getattr(mapping, "template_code", None)),
                "pms_template_title": _norm(getattr(mapping, "template_title", None)) or None,
                "pms_template_version": int(getattr(mapping, "snapshot_version", 0) or getattr(template, "version", 0) or 0) or None,
                "pms_mapping_ids": set(),
                "activities": [],
                "steps": {},
            },
        )
        entry["pms_mapping_ids"].add(int(mapping.id or 0))
        entry["activities"].append(
            {
                "id": int(row.id or 0),
                "project_code": _upper(row.project_code),
                "activity_code": _upper(row.activity_code),
                "activity_title": _norm(row.activity_title),
                "pms_mapping_id": int(mapping.id or 0),
            }
        )
        for step in sorted(getattr(mapping, "steps", []) or [], key=lambda item: (int(getattr(item, "sort_order", 0) or 0), int(getattr(item, "id", 0) or 0))):
            if not bool(getattr(step, "is_active", False)):
                continue
            step_code = _upper(getattr(step, "step_code", None))
            if not step_code:
                continue
            entry["steps"].setdefault(
                step_code,
                {
                    "step_code": step_code,
                    "step_title": _norm(getattr(step, "step_title", None)) or None,
                    "sort_order": int(getattr(step, "sort_order", 0) or 0),
                },
            )
    rules = sorted(getattr(item, "pms_rules", []) or [], key=lambda rule: int(rule.id or 0))
    template_items: List[Dict[str, Any]] = []
    for template in templates.values():
        steps = sorted(template["steps"].values(), key=lambda step: (int(step.get("sort_order") or 0), str(step.get("step_code") or "")))
        template_items.append(
            {
                **{key: value for key, value in template.items() if key not in {"steps", "pms_mapping_ids"}},
                "pms_mapping_ids": sorted(template["pms_mapping_ids"]),
                "steps": steps,
            }
        )
    template_items.sort(key=lambda item: (_upper(item.get("pms_template_code")), int(item.get("pms_template_id") or 0)))
    return {
        "ok": True,
        "item": _serialize_payment_contract_item(item),
        "templates": template_items,
        "rules": [_serialize_payment_boq_pms_rule(rule) for rule in rules],
        "active_rules": [_serialize_payment_boq_pms_rule(rule) for rule in rules if bool(rule.is_active)],
    }


def _load_pms_templates(db: Session, *, active_only: bool = False) -> List[SiteLogPmsTemplate]:
    query = db.query(SiteLogPmsTemplate).options(selectinload(SiteLogPmsTemplate.steps))
    if active_only:
        query = query.filter(SiteLogPmsTemplate.is_active == True)
    return query.order_by(
        SiteLogPmsTemplate.sort_order.asc(),
        SiteLogPmsTemplate.code.asc(),
        SiteLogPmsTemplate.id.asc(),
    ).all()


def _load_pms_template_or_404(
    db: Session,
    template_id: int | None = None,
    template_code: str | None = None,
) -> SiteLogPmsTemplate:
    query = db.query(SiteLogPmsTemplate).options(selectinload(SiteLogPmsTemplate.steps))
    if template_id:
        query = query.filter(SiteLogPmsTemplate.id == int(template_id))
    else:
        code = _upper(template_code)
        if not code:
            raise HTTPException(status_code=400, detail="template_id or template_code is required")
        query = query.filter(func.upper(SiteLogPmsTemplate.code) == code)
    row = query.first()
    if not row:
        raise HTTPException(status_code=404, detail="PMS Template not found")
    return row


def _ensure_pms_template_ready(template: SiteLogPmsTemplate) -> None:
    if not bool(template.is_active):
        raise HTTPException(status_code=400, detail="PMS Template is inactive")
    active_steps = _active_template_steps(template)
    if not active_steps:
        raise HTTPException(status_code=400, detail="PMS Template must have at least one active step")
    if abs(_template_weight_total(template) - 100.0) > 0.001:
        raise HTTPException(status_code=400, detail="Active PMS Step weights must sum to 100")


def _copy_template_to_activity_mapping(
    db: Session,
    *,
    activity: SiteLogActivityCatalog,
    template: SiteLogPmsTemplate,
    overwrite: bool,
) -> SiteLogActivityPmsMapping:
    _ensure_pms_template_ready(template)
    mapping = activity.pms_mapping
    if mapping and not overwrite:
        raise HTTPException(status_code=409, detail=f"Activity already has PMS: {activity.activity_code}")
    if not mapping:
        mapping = SiteLogActivityPmsMapping(activity_catalog=activity)
        db.add(mapping)
    mapping.template = template
    mapping.template_id = int(template.id or 0)
    mapping.template_code = _upper(template.code)
    mapping.template_title = _norm(template.title)
    mapping.snapshot_version = int(template.version or 1)
    mapping.updated_at = datetime.utcnow()
    if int(mapping.id or 0) > 0 and mapping.steps:
        mapping.steps[:] = []
        db.flush()
    for step in _active_template_steps(template):
        mapping.steps.append(
            SiteLogActivityPmsStep(
                source_template_step_id=int(step.id or 0) or None,
                step_code=_upper(step.step_code),
                step_title=_norm(step.step_title),
                weight_pct=float(step.weight_pct or 0),
                sort_order=int(step.sort_order or 0),
                is_active=True,
            )
        )
    return mapping


def _check_optional_project_or_404(db: Session, project_code: str | None) -> str | None:
    value = _upper(project_code)
    if not value:
        return None
    if not db.query(Project.code).filter(Project.code == value).first():
        raise HTTPException(status_code=404, detail=f"Project not found: {project_code}")
    return value


def _check_optional_organization_or_404(db: Session, organization_id: int | None) -> int | None:
    if not organization_id:
        return None
    if not db.query(Organization.id).filter(Organization.id == int(organization_id)).first():
        raise HTTPException(status_code=404, detail=f"Organization not found: {organization_id}")
    return int(organization_id)


def _load_site_log_activity_catalog_row_or_404(db: Session, item_id: int) -> SiteLogActivityCatalog:
    return activity_catalog_service.activity_catalog_row_or_404(db, item_id)


def _activity_catalog_scope_query(
    db: Session,
    *,
    project_code: str | None,
    organization_id: int | None,
    organization_contract_id: int | None,
):
    query = db.query(SiteLogActivityCatalog).options(
        joinedload(SiteLogActivityCatalog.project),
        joinedload(SiteLogActivityCatalog.organization),
        joinedload(SiteLogActivityCatalog.organization_contract).joinedload(OrganizationContract.block),
        joinedload(SiteLogActivityCatalog.payment_contract_item),
        selectinload(SiteLogActivityCatalog.payment_item_links).joinedload(
            SiteLogActivityPaymentItem.payment_contract_item
        ),
        joinedload(SiteLogActivityCatalog.pms_mapping).joinedload(SiteLogActivityPmsMapping.template),
        joinedload(SiteLogActivityCatalog.pms_mapping).selectinload(SiteLogActivityPmsMapping.steps),
    )
    if project_code:
        query = query.filter(SiteLogActivityCatalog.project_code == project_code)
    if organization_id is not None:
        query = query.filter(SiteLogActivityCatalog.organization_id == organization_id)
    if organization_contract_id is not None:
        query = query.filter(SiteLogActivityCatalog.organization_contract_id == organization_contract_id)
    return query


def _find_activity_catalog_duplicates(
    db: Session,
    *,
    project_code: str,
    activity_code: str,
    exclude_id: int | None = None,
) -> List[SiteLogActivityCatalog]:
    query = db.query(SiteLogActivityCatalog).filter(
        SiteLogActivityCatalog.project_code == project_code,
        func.upper(SiteLogActivityCatalog.activity_code) == _upper(activity_code),
    )
    if exclude_id:
        query = query.filter(SiteLogActivityCatalog.id != int(exclude_id))
    return query.order_by(SiteLogActivityCatalog.id.asc()).limit(25).all()


def _activity_duplicate_message(
    *,
    project_code: str,
    activity_code: str,
    duplicates: List[SiteLogActivityCatalog],
) -> str:
    duplicate_ids = ", ".join(str(int(row.id or 0)) for row in duplicates if row.id) or "-"
    return f"کد فعالیت {activity_code} در پروژه {project_code} قبلاً ثبت شده است. شناسه رکوردهای موجود: {duplicate_ids}"


def _load_activity_catalog_duplicate_codes(
    db: Session,
    *,
    project_code: str | None = None,
) -> List[Dict[str, Any]]:
    query = db.query(SiteLogActivityCatalog).options(
        joinedload(SiteLogActivityCatalog.organization),
        joinedload(SiteLogActivityCatalog.organization_contract),
    )
    if project_code:
        query = query.filter(SiteLogActivityCatalog.project_code == project_code)
    groups: Dict[tuple[str, str], List[SiteLogActivityCatalog]] = {}
    for row in query.order_by(
        SiteLogActivityCatalog.project_code.asc(),
        SiteLogActivityCatalog.activity_code.asc(),
        SiteLogActivityCatalog.id.asc(),
    ).all():
        code = _upper(row.activity_code)
        project = _upper(row.project_code)
        if not project or not code:
            continue
        groups.setdefault((project, code), []).append(row)

    duplicate_groups: List[Dict[str, Any]] = []
    for (group_project, group_code), rows in groups.items():
        if len(rows) < 2:
            continue
        duplicate_groups.append(
            {
                "project_code": group_project,
                "activity_code": group_code,
                "count": len(rows),
                "ids": [int(row.id or 0) for row in rows if row.id],
                "items": [
                    {
                        "id": int(row.id or 0),
                        "activity_title": row.activity_title,
                        "scope_code": _activity_scope_code(row.organization_id, row.organization_contract_id),
                        "organization_id": row.organization_id,
                        "organization_name": getattr(getattr(row, "organization", None), "name", None),
                        "organization_contract_id": row.organization_contract_id,
                        "contract_number": getattr(getattr(row, "organization_contract", None), "contract_number", None),
                        "is_active": bool(row.is_active),
                    }
                    for row in rows
                ],
            }
        )
    return duplicate_groups


def _load_site_log_activity_catalog_payload(
    db: Session,
    *,
    project_code: str | None = None,
    organization_id: int | None = None,
    organization_contract_id: int | None = None,
    pms_status: str | None = None,
    pms_template_id: int | None = None,
    boq_status: str | None = None,
    default_unit: str | None = None,
    default_location: str | None = None,
    direction_location: str | None = None,
    floor: str | None = None,
    reference_search: str | None = None,
    work_package: str | None = None,
    search: str | None = None,
    status: str | None = None,
    page: int | None = None,
    page_size: int | None = None,
    sort_by: str | None = None,
    sort_dir: str | None = None,
) -> Dict[str, Any]:
    return activity_catalog_service.load_activity_catalog_payload(
        db,
        activity_catalog_service.ActivityCatalogFilters(
            project_code=project_code,
            organization_id=organization_id,
            organization_contract_id=organization_contract_id,
            pms_status=pms_status,
            pms_template_id=pms_template_id,
            boq_status=boq_status,
            default_unit=default_unit,
            default_location=default_location,
            direction_location=direction_location,
            floor=floor,
            reference_search=reference_search,
            work_package=work_package,
            search=search,
            status=status,
            page=page,
            page_size=page_size,
            sort_by=sort_by,
            sort_dir=sort_dir,
        ),
    )


def _resolve_activity_catalog_filter_scope(
    db: Session,
    project_code: str | None,
    organization_id: int | None,
    organization_contract_id: int | None,
) -> tuple[str | None, int | None, OrganizationContract | None]:
    project_value = _check_optional_project_or_404(db, project_code)
    organization_value = _check_optional_organization_or_404(db, organization_id)
    contract = None
    if organization_contract_id:
        contract = (
            db.query(OrganizationContract)
            .options(joinedload(OrganizationContract.block))
            .filter(OrganizationContract.id == int(organization_contract_id))
            .first()
        )
        if not contract:
            raise HTTPException(status_code=404, detail="Organization contract not found")
        if organization_value and int(contract.organization_id or 0) != int(organization_value):
            raise HTTPException(status_code=400, detail="Selected contract does not belong to the selected organization.")
        if organization_value is None:
            organization_value = int(contract.organization_id or 0) or None
    return project_value, organization_value, contract


_ACTIVITY_IMPORT_HEADER_ALIASES: Dict[str, str] = {
    "activitycode": "activity_code",
    "code": "activity_code",
    "کد": "activity_code",
    "کدفعالیت": "activity_code",
    "activitytitle": "activity_title",
    "title": "activity_title",
    "name": "activity_title",
    "شرح": "activity_title",
    "عنوان": "activity_title",
    "عنوانفعالیت": "activity_title",
    "activitytype": "activity_type",
    "type": "activity_type",
    "تیپ": "activity_type",
    "نوع": "activity_type",
    "activitytypecode": "activity_type_code",
    "typecode": "activity_type_code",
    "کدتیپ": "activity_type_code",
    "کدنوع": "activity_type_code",
    "floor": "floor",
    "level": "floor",
    "طبقه": "floor",
    "wbs": "wbs_code",
    "wbscode": "wbs_code",
    "کدwbs": "wbs_code",
    "کدساختارشکستکار": "wbs_code",
    "workpackage": "work_package",
    "workpkg": "work_package",
    "package": "work_package",
    "pkg": "work_package",
    "پکیجکاری": "work_package",
    "پکیچکاری": "work_package",
    "پکیج": "work_package",
    "پکیجکار": "work_package",
    "پکیچ": "work_package",
    "defaultquantity": "default_quantity",
    "quantity": "default_quantity",
    "qty": "default_quantity",
    "مقدار": "default_quantity",
    "حجم": "default_quantity",
    "defaultlocation": "default_location",
    "location": "default_location",
    "block": "default_location",
    "بلوک": "default_location",
    "محل": "default_location",
    "محلپیشفرض": "default_location",
    "جبههکاری": "default_location",
    "directionlocation": "direction_location",
    "activitylocation": "direction_location",
    "sitelocation": "direction_location",
    "جهتمحل": "direction_location",
    "جهتومحل": "direction_location",
    "جهت": "direction_location",
    "defaultunit": "default_unit",
    "unit": "default_unit",
    "واحد": "default_unit",
    "واحدپیشفرض": "default_unit",
    "sortorder": "sort_order",
    "order": "sort_order",
    "sort": "sort_order",
    "ترتیب": "sort_order",
    "ردیف": "sort_order",
    "isactive": "is_active",
    "active": "is_active",
    "status": "is_active",
    "وضعیت": "is_active",
    "فعال": "is_active",
}


def _activity_import_header_key(value: Any) -> str:
    raw = _norm(value).lower().replace("ي", "ی").replace("ك", "ک")
    raw = raw.replace("\u200c", "").replace("\u200f", "").replace("\u200e", "")
    return re.sub(r"[\s_\-‐‑‒–—./()]+", "", raw)


def _activity_import_cell_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return _norm(value)


def _activity_import_bool(value: Any, default: bool = True) -> bool:
    text = _activity_import_cell_text(value).lower().replace("ي", "ی").replace("ك", "ک")
    compact = re.sub(r"\s+", "", text)
    if not compact:
        return default
    if compact in {"0", "false", "no", "n", "inactive", "disabled", "غیرفعال", "غيرفعال", "نه", "خیر"}:
        return False
    if compact in {"1", "true", "yes", "y", "active", "enabled", "فعال", "بله"}:
        return True
    return default


def _activity_import_int(value: Any, default: int) -> int:
    text = _activity_import_cell_text(value)
    if not text:
        return default
    try:
        return int(float(text))
    except (TypeError, ValueError):
        return default


def _activity_import_float(value: Any) -> float | None:
    text = _activity_import_cell_text(value)
    if not text:
        return None
    try:
        return float(text)
    except (TypeError, ValueError):
        return None


def _resolve_activity_catalog_scope(
    db: Session,
    *,
    project_code: str | None,
    organization_id: int | None,
    organization_contract_id: int | None,
) -> tuple[str, int | None, OrganizationContract | None]:
    project_value = _check_optional_project_or_404(db, project_code)
    if not project_value:
        raise HTTPException(status_code=400, detail="project_code is required")
    organization_value = _check_optional_organization_or_404(db, organization_id)
    contract = None
    if organization_contract_id:
        contract = (
            db.query(OrganizationContract)
            .options(joinedload(OrganizationContract.block))
            .filter(OrganizationContract.id == int(organization_contract_id))
            .first()
        )
        if not contract:
            raise HTTPException(status_code=404, detail="Organization contract not found")
        if organization_value and int(contract.organization_id or 0) != int(organization_value):
            raise HTTPException(status_code=400, detail="Selected contract does not belong to the selected organization.")
        if organization_value is None:
            organization_value = int(contract.organization_id or 0) or None
    return project_value, organization_value, contract


def _find_activity_catalog_by_scope_code(
    db: Session,
    *,
    project_code: str,
    organization_id: int | None,
    organization_contract_id: int | None,
    activity_code: str,
) -> SiteLogActivityCatalog | None:
    del organization_id, organization_contract_id
    return db.query(SiteLogActivityCatalog).filter(
        SiteLogActivityCatalog.project_code == project_code,
        func.upper(SiteLogActivityCatalog.activity_code) == _upper(activity_code),
    ).order_by(SiteLogActivityCatalog.id.asc()).first()


def _parse_site_log_activity_catalog_import(content: bytes, filename: str) -> List[Dict[str, Any]]:
    if not content:
        raise HTTPException(status_code=400, detail="Import file is empty")
    name = _norm(filename).lower()
    if not name.endswith(".xlsx"):
        raise HTTPException(status_code=400, detail="Only .xlsx files are supported for activity catalog import")
    try:
        from openpyxl import load_workbook
    except ImportError as exc:  # pragma: no cover - dependency is expected in the app image
        raise HTTPException(status_code=500, detail="Excel parser dependency is not installed") from exc

    try:
        workbook = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Invalid Excel file: {exc}") from exc
    try:
        sheet = workbook.active
        header_map: Dict[int, str] = {}
        header_row_no = 0
        buffered_rows = list(sheet.iter_rows(values_only=True))
        for row_no, row in enumerate(buffered_rows, start=1):
            candidate: Dict[int, str] = {}
            for index, cell in enumerate(row):
                alias = _ACTIVITY_IMPORT_HEADER_ALIASES.get(_activity_import_header_key(cell))
                if alias:
                    candidate[index] = alias
            if "activity_code" in candidate.values() and "activity_title" in candidate.values():
                header_map = candidate
                header_row_no = row_no
                break
        if not header_map:
            raise HTTPException(
                status_code=400,
                detail="Excel header must include activity code and activity title columns.",
            )

        parsed: List[Dict[str, Any]] = []
        for row_no, row in enumerate(buffered_rows[header_row_no:], start=header_row_no + 1):
            if not any(_activity_import_cell_text(cell) for cell in row):
                continue
            item: Dict[str, Any] = {"row_no": row_no}
            for index, key in header_map.items():
                item[key] = _activity_import_cell_text(row[index] if index < len(row) else None)
            parsed.append(item)
        return parsed
    finally:
        workbook.close()


def _site_log_activity_catalog_template_bytes() -> bytes:
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Font, PatternFill
    except ImportError as exc:  # pragma: no cover - dependency is expected in the app image
        raise HTTPException(status_code=500, detail="Excel writer dependency is not installed") from exc

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Activity Catalog"
    headers = [
        "کد فعالیت",
        "عنوان فعالیت",
        "تیپ",
        "کد تیپ",
        "طبقه",
        "WBS",
        "پکیج کاری",
        "مقدار",
        "بلوک",
        "جهت / محل",
        "واحد",
        "ترتیب",
        "وضعیت",
    ]
    sheet.append(headers)
    sheet.append(["CV-101", "آرماتوربندی فونداسیون", "Concrete", "CONC", "B1", "1.2.3", "T202-PKG0001", 120, "بلوک B", "محور 1", "تن", 10, "فعال"])
    sheet.append(["CV-118", "قالب بندی دیوار حائل", "Formwork", "FORM", "GF", "1.2.4", "T202-PKG0001", 85, "بلوک B", "ضلع شمالی", "مترمربع", 20, "فعال"])
    sheet.freeze_panes = "A2"
    widths = [18, 34, 18, 16, 14, 18, 18, 14, 18, 24, 14, 12, 14]
    header_fill = PatternFill("solid", fgColor="EAF2FF")
    header_font = Font(bold=True, color="0B3A7A")
    for col_index, width in enumerate(widths, start=1):
        sheet.column_dimensions[sheet.cell(row=1, column=col_index).column_letter].width = width
        cell = sheet.cell(row=1, column=col_index)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center")
    for row in sheet.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = Alignment(horizontal="right", vertical="center")

    buffer = io.BytesIO()
    workbook.save(buffer)
    workbook.close()
    return buffer.getvalue()


_MATERIAL_IMPORT_HEADER_ALIASES: Dict[str, str] = {
    _activity_import_header_key(raw): key
    for key, aliases in {
        "sort_order": ["sort_order", "row", "no", "#", "ردیف", "ترتیب"],
        "code": ["code", "material_code", "material code", "کد", "کد مصالح"],
        "category": ["category", "class", "رسته"],
        "main_group": ["main_group", "main group", "group", "گروه اصلی"],
        "subgroup": ["subgroup", "sub group", "زیرگروه", "زیر گروه"],
        "label": ["label", "title", "description", "material description", "شرح مصالح", "عنوان", "عنوان مصالح"],
        "unit": ["unit", "واحد"],
        "is_active": ["is_active", "active", "status", "وضعیت", "فعال"],
    }.items()
    for raw in aliases
}


def _parse_site_log_material_catalog_import(content: bytes, filename: str) -> List[Dict[str, Any]]:
    if not content:
        raise HTTPException(status_code=400, detail="Import file is empty")
    name = _norm(filename).lower()
    if not name.endswith(".xlsx"):
        raise HTTPException(status_code=400, detail="Only .xlsx files are supported for material catalog import")
    try:
        from openpyxl import load_workbook
    except ImportError as exc:  # pragma: no cover - dependency is expected in the app image
        raise HTTPException(status_code=500, detail="Excel parser dependency is not installed") from exc

    try:
        workbook = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Invalid Excel file: {exc}") from exc
    try:
        sheet = workbook.active
        buffered_rows = list(sheet.iter_rows(values_only=True))
        header_map: Dict[int, str] = {}
        header_row_no = 0
        for row_no, row in enumerate(buffered_rows, start=1):
            candidate: Dict[int, str] = {}
            for index, cell in enumerate(row):
                alias = _MATERIAL_IMPORT_HEADER_ALIASES.get(_activity_import_header_key(cell))
                if alias:
                    candidate[index] = alias
            if "code" in candidate.values() and "label" in candidate.values():
                header_map = candidate
                header_row_no = row_no
                break
        if not header_map:
            raise HTTPException(status_code=400, detail="Excel header must include material code and material description columns.")

        parsed: List[Dict[str, Any]] = []
        for row_no, row in enumerate(buffered_rows[header_row_no:], start=header_row_no + 1):
            if not any(_activity_import_cell_text(cell) for cell in row):
                continue
            item: Dict[str, Any] = {"row_no": row_no}
            for index, key in header_map.items():
                item[key] = _activity_import_cell_text(row[index] if index < len(row) else None)
            parsed.append(item)
        return parsed
    finally:
        workbook.close()


def _site_log_material_catalog_template_bytes() -> bytes:
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Font, PatternFill
    except ImportError as exc:  # pragma: no cover - dependency is expected in the app image
        raise HTTPException(status_code=500, detail="Excel writer dependency is not installed") from exc

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Material Catalog"
    sheet.sheet_view.rightToLeft = True
    headers = ["ردیف", "کد", "رسته", "گروه اصلی", "زیرگروه", "شرح مصالح", "واحد", "وضعیت"]
    sample_rows = [
        [1, "ABN-01-001", "ابنیه", "سیمان، آهک، گچ و پودرها", "سیمان", "سیمان پرتلند تیپ 1", "تن", "فعال"],
        [2, "ABN-01-002", "ابنیه", "سیمان، آهک، گچ و پودرها", "سیمان", "سیمان پرتلند تیپ 2", "تن", "فعال"],
        [3, "ABN-01-011", "ابنیه", "سیمان، آهک، گچ و پودرها", "گچ", "گچ ساختمانی معمولی", "کیلوگرم", "فعال"],
    ]
    sheet.append(headers)
    for row in sample_rows:
        sheet.append(row)
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = f"A1:H{len(sample_rows) + 1}"
    widths = [10, 18, 18, 32, 22, 36, 14, 14]
    header_fill = PatternFill("solid", fgColor="0F766E")
    header_font = Font(bold=True, color="FFFFFF")
    for col_index, width in enumerate(widths, start=1):
        sheet.column_dimensions[sheet.cell(row=1, column=col_index).column_letter].width = width
        cell = sheet.cell(row=1, column=col_index)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center")
    for row in sheet.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = Alignment(horizontal="right", vertical="center")

    buffer = io.BytesIO()
    workbook.save(buffer)
    workbook.close()
    return buffer.getvalue()


_LOCATION_IMPORT_HEADER_ALIASES: Dict[str, str] = {
    _activity_import_header_key(raw): key
    for key, aliases in {
        "sort_order": ["sort_order", "row", "no", "#", "ردیف", "ترتیب"],
        "project_code": ["project_code", "project", "project code", "کد پروژه", "پروژه"],
        "code": ["code", "location_code", "location code", "کد", "کد محل"],
        "floor_code": ["floor_code", "floor", "level", "level_code", "کد طبقه", "طبقه"],
        "label": ["label", "title", "name", "location", "location title", "عنوان", "عنوان محل", "محل"],
        "is_active": ["is_active", "active", "status", "وضعیت", "فعال"],
    }.items()
    for raw in aliases
}


def _parse_site_log_location_catalog_import(content: bytes, filename: str) -> List[Dict[str, Any]]:
    if not content:
        raise HTTPException(status_code=400, detail="Import file is empty")
    name = _norm(filename).lower()
    if not name.endswith(".xlsx"):
        raise HTTPException(status_code=400, detail="Only .xlsx files are supported for location catalog import")
    try:
        from openpyxl import load_workbook
    except ImportError as exc:  # pragma: no cover - dependency is expected in the app image
        raise HTTPException(status_code=500, detail="Excel parser dependency is not installed") from exc

    try:
        workbook = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Invalid Excel file: {exc}") from exc
    try:
        sheet = workbook.active
        buffered_rows = list(sheet.iter_rows(values_only=True))
        header_map: Dict[int, str] = {}
        header_row_no = 0
        for row_no, row in enumerate(buffered_rows, start=1):
            candidate: Dict[int, str] = {}
            for index, cell in enumerate(row):
                alias = _LOCATION_IMPORT_HEADER_ALIASES.get(_activity_import_header_key(cell))
                if alias:
                    candidate[index] = alias
            if "project_code" in candidate.values() and "code" in candidate.values() and "label" in candidate.values():
                header_map = candidate
                header_row_no = row_no
                break
        if not header_map:
            raise HTTPException(
                status_code=400,
                detail="Excel header must include project_code, location code and location title columns.",
            )

        parsed: List[Dict[str, Any]] = []
        for row_no, row in enumerate(buffered_rows[header_row_no:], start=header_row_no + 1):
            if not any(_activity_import_cell_text(cell) for cell in row):
                continue
            item: Dict[str, Any] = {"row_no": row_no}
            for index, key in header_map.items():
                item[key] = _activity_import_cell_text(row[index] if index < len(row) else None)
            parsed.append(item)
        return parsed
    finally:
        workbook.close()


def _site_log_location_catalog_template_bytes() -> bytes:
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Font, PatternFill
    except ImportError as exc:  # pragma: no cover - dependency is expected in the app image
        raise HTTPException(status_code=500, detail="Excel writer dependency is not installed") from exc

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Location Catalog"
    sheet.sheet_view.rightToLeft = True
    headers = ["ردیف", "کد پروژه", "کد محل", "طبقه", "عنوان محل", "وضعیت"]
    sample_rows = [
        [1, "T202", "DECK-A-EAST", "L01", "Deck A - East side", "فعال"],
        [2, "T202", "BLOCK-B-SOUTH", "L02", "Block B - South side", "فعال"],
    ]
    sheet.append(headers)
    for row in sample_rows:
        sheet.append(row)
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = f"A1:F{len(sample_rows) + 1}"
    widths = [10, 18, 20, 16, 34, 14]
    header_fill = PatternFill("solid", fgColor="2563EB")
    header_font = Font(bold=True, color="FFFFFF")
    for col_index, width in enumerate(widths, start=1):
        sheet.column_dimensions[sheet.cell(row=1, column=col_index).column_letter].width = width
        cell = sheet.cell(row=1, column=col_index)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center")
    for row in sheet.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = Alignment(horizontal="right", vertical="center")

    buffer = io.BytesIO()
    workbook.save(buffer)
    workbook.close()
    return buffer.getvalue()


_PMS_MAPPING_IMPORT_HEADER_ALIASES: Dict[str, str] = {
    "activitycode": "activity_code",
    "code": "activity_code",
    "pmsactivitycode": "activity_code",
    "activitytitle": "activity_title",
    "title": "activity_title",
    "pmstemplatecode": "pms_template_code",
    "templatecode": "pms_template_code",
    "pmscode": "pms_template_code",
}


def _parse_site_log_pms_mapping_import(content: bytes, filename: str) -> List[Dict[str, Any]]:
    if not content:
        raise HTTPException(status_code=400, detail="Import file is empty")
    name = _norm(filename).lower()
    if not name.endswith(".xlsx"):
        raise HTTPException(status_code=400, detail="Only .xlsx files are supported for PMS mapping import")
    try:
        from openpyxl import load_workbook
    except ImportError as exc:  # pragma: no cover
        raise HTTPException(status_code=500, detail="Excel parser dependency is not installed") from exc

    try:
        workbook = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Invalid Excel file: {exc}") from exc
    try:
        sheet = workbook.active
        buffered_rows = list(sheet.iter_rows(values_only=True))
        header_map: Dict[int, str] = {}
        header_row_no = 0
        for row_no, row in enumerate(buffered_rows, start=1):
            candidate: Dict[int, str] = {}
            for index, cell in enumerate(row):
                alias = _PMS_MAPPING_IMPORT_HEADER_ALIASES.get(_activity_import_header_key(cell))
                if alias:
                    candidate[index] = alias
            if "activity_code" in candidate.values() and "pms_template_code" in candidate.values():
                header_map = candidate
                header_row_no = row_no
                break
        if not header_map:
            raise HTTPException(
                status_code=400,
                detail="Excel header must include activity_code and pms_template_code columns.",
            )
        parsed: List[Dict[str, Any]] = []
        for row_no, row in enumerate(buffered_rows[header_row_no:], start=header_row_no + 1):
            if not any(_activity_import_cell_text(cell) for cell in row):
                continue
            item: Dict[str, Any] = {"row_no": row_no}
            for index, key in header_map.items():
                item[key] = _activity_import_cell_text(row[index] if index < len(row) else None)
            parsed.append(item)
        return parsed
    finally:
        workbook.close()


def _site_log_pms_mapping_workbook_bytes(rows: List[Dict[str, Any]] | None = None) -> bytes:
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Font, PatternFill
    except ImportError as exc:  # pragma: no cover
        raise HTTPException(status_code=500, detail="Excel writer dependency is not installed") from exc

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Activity PMS Mapping"
    headers = [
        "activity_code",
        "activity_title",
        "activity_type",
        "activity_type_code",
        "floor",
        "wbs_code",
        "work_package",
        "default_quantity",
        "block",
        "direction_location",
        "default_unit",
        "reference",
        "pms_template_code",
        "pms_template_title",
        "pms_status",
        "pms_version",
    ]
    sheet.append(headers)
    if rows:
        for row in rows:
            sheet.append(
                [
                    row.get("activity_code") or "",
                    row.get("activity_title") or "",
                    row.get("activity_type") or "",
                    row.get("activity_type_code") or "",
                    row.get("floor") or "",
                    row.get("wbs_code") or "",
                    row.get("work_package") or "",
                    row.get("default_quantity") if row.get("default_quantity") is not None else "",
                    row.get("default_location") or "",
                    row.get("direction_location") or "",
                    row.get("default_unit") or "",
                    row.get("organization_name") or row.get("contract_subject") or row.get("project_code") or "",
                    row.get("pms_template_code") or "",
                    row.get("pms_template_title") or "",
                    row.get("pms_status") or "none",
                    row.get("pms_snapshot_version") or "",
                ]
            )
    else:
        sheet.append(["CV-101", "Concrete work", "Concrete", "CONC", "B1", "1.2.3", "T202-PKG0001", 120, "Block A", "Axis 1", "m3", "Contract A", "CONC", "Concrete PMS", "", ""])
    sheet.freeze_panes = "A2"
    header_fill = PatternFill("solid", fgColor="EAF2FF")
    header_font = Font(bold=True, color="0B3A7A")
    widths = [18, 34, 18, 16, 14, 18, 18, 14, 18, 24, 14, 24, 22, 32, 16, 14]
    for col_index, width in enumerate(widths, start=1):
        sheet.column_dimensions[sheet.cell(row=1, column=col_index).column_letter].width = width
        cell = sheet.cell(row=1, column=col_index)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center")
    for row in sheet.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = Alignment(horizontal="right", vertical="center")
    buffer = io.BytesIO()
    workbook.save(buffer)
    workbook.close()
    return buffer.getvalue()


VALID_WORKFLOW_ITEM_TYPES = {"RFI", "NCR", "WORK_INSTRUCTION"}


def _normalize_workflow_item_type_or_400(value: Optional[str]) -> str:
    item_type = _upper(value)
    if item_type not in VALID_WORKFLOW_ITEM_TYPES:
        raise HTTPException(status_code=400, detail=f"Invalid workflow item_type: {value}")
    return item_type


_PKG_SEQ_RE = re.compile(r"(\d{1,3})$")


def _extract_package_sequence(code: Any, discipline_code: Any = "") -> Optional[int]:
    raw = _upper(code)
    if not raw:
        return None
    dcode = _upper(discipline_code)
    candidate = raw
    if dcode and candidate.startswith(dcode):
        candidate = candidate[len(dcode):]

    if candidate.isdigit():
        seq = int(candidate)
    else:
        match = _PKG_SEQ_RE.search(candidate)
        if not match:
            return None
        seq = int(match.group(1))

    if seq < 1 or seq > 99:
        return None
    return seq


def _normalize_package_code_by_discipline(code: Any, discipline_code: Any = "") -> str:
    seq = _extract_package_sequence(code, discipline_code)
    if seq is None:
        return _upper(code)
    return f"{seq:02d}"


def _next_package_code_for_discipline(db: Session, discipline_code: str) -> str:
    dcode = _upper(discipline_code)
    used: set[int] = set()
    rows = db.query(Package.package_code).filter(Package.discipline_code == dcode).all()
    for (pkg_code,) in rows:
        seq = _extract_package_sequence(pkg_code, dcode)
        if seq is not None:
            used.add(seq)

    for seq in range(1, 100):
        if seq not in used:
            return f"{seq:02d}"

    raise HTTPException(
        status_code=400,
        detail=f"No available 2-digit package code left for discipline {dcode}.",
    )


def _normalize_permission_category_or_400(value: Optional[str]) -> str:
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


def _normalize_org_type_or_400(value: Optional[str]) -> str:
    key = _norm(value).lower()
    if not key:
        raise HTTPException(status_code=400, detail="org_type is required")
    if key not in ALL_ORG_TYPES:
        raise HTTPException(status_code=400, detail=f"Invalid org_type: {value}")
    return key


def _count(db: Session, model) -> int:
    return db.query(model).count()


def _safe_json_dump(payload: Any) -> str:
    return json.dumps(redact_secrets(payload), ensure_ascii=False, default=str)


def _is_valid_http_url(value: str) -> bool:
    raw = _norm(value)
    if not raw:
        return False
    if raw.startswith("/"):
        return True
    try:
        parsed = urlparse(raw)
    except Exception:
        return False
    if parsed.scheme not in {"http", "https"}:
        return False
    return bool(parsed.netloc)


def _runtime_secret_key_or_500() -> str:
    value = _norm(settings.SECRET_KEY)
    if not value:
        raise HTTPException(status_code=500, detail="SECRET_KEY is not configured.")
    return value


def _masked_bim_revit_payload(payload: Dict[str, Any]) -> Dict[str, Any]:
    raw = dict(payload or {})
    secret = _norm(raw.get("plugin_secret_encrypted"))
    raw.pop("plugin_secret_encrypted", None)
    masked = redact_secrets(raw)
    masked["has_secret"] = bool(secret)
    return masked


def _as_dict(obj: Any, fields: List[str]) -> Dict[str, Any] | None:
    if obj is None:
        return None
    return {field: getattr(obj, field, None) for field in fields}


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
    normalized_target_key = _norm(target_key)
    if len(normalized_target_key) > 128:
        normalized_target_key = f"{normalized_target_key[:96]}... len={len(normalized_target_key)}"
    db.add(
        SettingsAuditLog(
            action=action,
            target_type=target_type,
            target_key=normalized_target_key or None,
            actor_user_id=actor.id,
            actor_email=actor.email,
            actor_name=actor.full_name,
            before_json=_safe_json_dump(before),
            after_json=_safe_json_dump(after),
            created_at=datetime.utcnow(),
        )
    )


def _audit_key_for_ids(ids: List[int]) -> str:
    normalized_ids = [int(item) for item in ids if int(item or 0) > 0]
    if len(normalized_ids) <= 12:
        return ",".join(str(item) for item in normalized_ids)
    return f"count={len(normalized_ids)};first={normalized_ids[0]};last={normalized_ids[-1]}"


# -----------------------------
# KV Helpers
# -----------------------------
def _kv_set(db: Session, key: str, value: str) -> None:
    kv = db.query(SettingsKV).filter(SettingsKV.key == key).first()
    if kv:
        kv.value = value
        kv.updated_at = datetime.utcnow()
    else:
        kv = SettingsKV(key=key, value=value, updated_at=datetime.utcnow())
        db.add(kv)

def _kv_get_all(db: Session, *, include_legacy: bool = False) -> List[Dict[str, Any]]:
    rows = db.query(SettingsKV).order_by(SettingsKV.key).all()
    if not include_legacy:
        rows = [
            r for r in rows
            if r.key not in KV_RESERVED_KEYS and not str(r.key or "").startswith("legacy.")
        ]
    return [{"key": r.key, "value": r.value, "updated_at": r.updated_at.isoformat()} for r in rows]


def _kv_get_value(db: Session, key: str, default: str = "") -> str:
    row = db.query(SettingsKV).filter(SettingsKV.key == key).first()
    if not row:
        return default
    value = _norm(row.value)
    return value if value else default


def _is_allowed_kv_write_key(key: str) -> bool:
    if key in KV_RESERVED_KEYS:
        return False
    if key.startswith("legacy."):
        return False
    return any(key.startswith(prefix) for prefix in KV_ALLOWED_WRITE_PREFIXES)



def _organization_sort_key(row: Organization) -> tuple[str, str, int]:
    return (_norm(row.name).lower(), _norm(row.code).lower(), int(row.id))


def _flatten_organizations(rows: List[Organization]) -> List[tuple[Organization, int]]:
    rows_by_id: Dict[int, Organization] = {int(row.id): row for row in rows}
    children_map: Dict[Optional[int], List[Organization]] = {}
    for row in rows:
        parent_id = int(row.parent_id) if row.parent_id is not None and int(row.parent_id) in rows_by_id else None
        children_map.setdefault(parent_id, []).append(row)

    for items in children_map.values():
        items.sort(key=_organization_sort_key)

    ordered: List[tuple[Organization, int]] = []

    def _walk(parent_id: Optional[int], depth: int, trail: set[int]) -> None:
        for item in children_map.get(parent_id, []):
            item_id = int(item.id)
            if item_id in trail:
                continue
            ordered.append((item, depth))
            _walk(item_id, depth + 1, trail | {item_id})

    _walk(None, 0, set())

    if len(ordered) < len(rows):
        visited = {int(row.id) for row, _ in ordered}
        leftovers = [row for row in rows if int(row.id) not in visited]
        leftovers.sort(key=_organization_sort_key)
        for row in leftovers:
            ordered.append((row, 0))

    return ordered


def _build_organization_tree(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    nodes = {
        int(item["id"]): {
            **item,
            "children": [],
        }
        for item in items
    }
    roots: List[Dict[str, Any]] = []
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


def _serialize_organization_contract(row: OrganizationContract) -> Dict[str, Any]:
    block = row.block
    return {
        "id": row.id,
        "contract_number": row.contract_number,
        "subject": row.subject,
        "block_id": row.block_id,
        "block_code": block.code if block else None,
        "block_project_code": block.project_code if block else None,
        "block_label": _organization_contract_block_label(block),
        "sort_order": row.sort_order,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


def _serialize_organization_approval_route(row: OrganizationApprovalRoute) -> Dict[str, Any]:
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


def _serialize_organization_snapshot(row: Organization | None) -> Dict[str, Any] | None:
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
    return {
        "id": row.id,
        "code": row.code,
        "name": row.name,
        "org_type": row.org_type,
        "parent_id": row.parent_id,
        "is_active": bool(row.is_active),
        "contracts": contracts,
        "contracts_count": len(contracts),
        "approval_routes": approval_routes,
        "approval_routes_count": len(approval_routes),
    }


def _serialize_organization_list_item(
    row: Organization,
    *,
    parent: Organization | None,
    depth: int,
    users_count: Dict[int, int],
    children_count: Dict[int, int],
) -> Dict[str, Any]:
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


def _normalize_organization_contracts_or_400(
    payload_contracts: Optional[List[OrganizationContractIn]],
    db: Session,
) -> tuple[List[Dict[str, Any]], Dict[int, Block]]:
    normalized: List[Dict[str, Any]] = []
    block_ids: set[int] = set()

    for index, item in enumerate(payload_contracts or []):
        contract_number = _norm(item.contract_number)
        subject = _norm(item.subject)
        block_id = int(item.block_id) if item.block_id is not None else None

        if not contract_number and not subject and block_id is None:
            continue
        if not contract_number:
            raise HTTPException(
                status_code=400,
                detail=f"Contract #{index + 1}: contract_number is required",
            )
        if not subject:
            raise HTTPException(
                status_code=400,
                detail=f"Contract #{index + 1}: subject is required",
            )

        normalized.append(
            {
                "id": int(item.id) if item.id is not None else None,
                "contract_number": contract_number,
                "subject": subject,
                "block_id": block_id,
                "sort_order": index,
            }
        )
        if block_id is not None:
            block_ids.add(block_id)

    block_lookup: Dict[int, Block] = {}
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

    return normalized, block_lookup


def _sync_organization_contracts(
    row: Organization,
    *,
    contracts_payload: List[Dict[str, Any]],
    block_lookup: Dict[int, Block],
) -> None:
    existing_by_id = {
        int(contract.id): contract
        for contract in list(row.contracts or [])
        if contract.id is not None
    }
    next_contracts: List[OrganizationContract] = []

    for item in contracts_payload:
        contract_id = item.get("id")
        contract = existing_by_id.get(int(contract_id)) if contract_id is not None else None
        if contract_id is not None and contract is None:
            raise HTTPException(
                status_code=400,
                detail=f"Organization contract not found: {contract_id}",
            )
        if contract is None:
            contract = OrganizationContract()

        contract.contract_number = item["contract_number"]
        contract.subject = item["subject"]
        contract.block_id = item["block_id"]
        contract.block = block_lookup.get(item["block_id"]) if item["block_id"] is not None else None
        contract.sort_order = int(item["sort_order"])
        next_contracts.append(contract)

    row.contracts[:] = next_contracts


def _normalize_organization_approval_routes_or_400(
    payload_routes: Optional[List[OrganizationApprovalRouteIn]],
    db: Session,
) -> List[Dict[str, Any]]:
    normalized: List[Dict[str, Any]] = []
    project_codes: set[str] = set()
    approver_ids: set[int] = set()
    contract_ids: set[int] = set()

    for index, item in enumerate(payload_routes or []):
        approver_org_id = int(item.approver_org_id or 0)
        if approver_org_id <= 0:
            raise HTTPException(status_code=400, detail=f"Approval route #{index + 1}: approver_org_id is required")
        project_code = _upper(item.project_code) or None
        contract_id = int(item.organization_contract_id or 0) or None
        if project_code:
            project_codes.add(project_code)
        if contract_id:
            contract_ids.add(contract_id)
        approver_ids.add(approver_org_id)
        normalized.append(
            {
                "id": int(item.id) if item.id is not None else None,
                "approver_org_id": approver_org_id,
                "project_code": project_code,
                "organization_contract_id": contract_id,
                "applies_to_permit_qc": bool(item.applies_to_permit_qc),
                "applies_to_site_log": bool(item.applies_to_site_log),
                "applies_to_comm_items": bool(item.applies_to_comm_items),
                "is_default": bool(item.is_default),
                "is_active": bool(item.is_active),
                "sort_order": int(item.sort_order or index),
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


def _sync_organization_approval_routes(
    row: Organization,
    *,
    routes_payload: List[Dict[str, Any]],
) -> None:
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
    next_routes: List[OrganizationApprovalRoute] = []
    seen_scope: set[tuple[int, str, int]] = set()

    for item in routes_payload:
        contract_id = int(item.get("organization_contract_id") or 0) or None
        if contract_id is not None and contract_id not in contract_ids_for_org:
            raise HTTPException(
                status_code=400,
                detail=f"Approval route contract does not belong to organization: {contract_id}",
            )
        scope = (
            int(item["approver_org_id"]),
            _upper(item.get("project_code")) or "",
            int(contract_id or 0),
        )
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


# -----------------------------
# Endpoints
# -----------------------------

@router.get("/overview")
def overview(db: Session = Depends(get_db)):
    """
    نمایش آمار کلی سیستم
    """
    return {
        "ok": True,
        "app": settings.APP_NAME,
        "db": _db_overview_payload(),
        "counts": {
            "projects": _count(db, Project),
            "organizations": _count(db, Organization),
            "phases": _count(db, Phase),
            "disciplines": _count(db, Discipline),
            "packages": _count(db, Package),
            "levels": _count(db, Level),
            "blocks": _count(db, Block),
            "mdr_categories": _count(db, MdrCategory),
            "settings_kv": _count(db, SettingsKV),
            "statuses": _count(db, DocStatus),
            "role_permissions": _count(db, RolePermission),
            "role_category_permissions": _count(db, RoleCategoryPermission),
            "role_project_scopes": _count(db, RoleProjectScope),
            "role_category_project_scopes": _count(db, RoleCategoryProjectScope),
            "role_discipline_scopes": _count(db, RoleDisciplineScope),
            "role_category_discipline_scopes": _count(db, RoleCategoryDisciplineScope),
            "user_project_scopes": _count(db, UserProjectScope),
            "user_discipline_scopes": _count(db, UserDisciplineScope),
            "settings_audit_logs": _count(db, SettingsAuditLog),
            "correspondences": _count(db, Correspondence),
            "correspondence_actions": _count(db, CorrespondenceAction),
            "correspondence_attachments": _count(db, CorrespondenceAttachment),
            "issuing_entities": _count(db, IssuingEntity),
            "correspondence_categories": _count(db, CorrespondenceCategory),
            "correspondence_departments": _count(db, CorrespondenceDepartment),
            "document_tags": db.query(func.count(DocumentTag.id))
            .filter(DocumentTag.scope == tag_service.TAG_SCOPE_DOCUMENT)
            .scalar()
            or 0,
            "correspondence_tags": db.query(func.count(DocumentTag.id))
            .filter(DocumentTag.scope == tag_service.TAG_SCOPE_CORRESPONDENCE)
            .scalar()
            or 0,
        },
    }

@router.post("/seed")
def seed_all(
    db: Session = Depends(get_db),
    _: DbUser = Depends(require_permission("settings:update")),
):
    """
    فراخوانی سرویس Seed برای خواندن اکسل Master Data و آپدیت دیتابیس.
    همراه با لاگ‌گیری دقیق خطاها.
    """
    print(f"[INFO] Seeding triggered via API")
    
    try:
        # بررسی وجود فایل قبل از اجرا
        excel_path = settings.BASE_DIR / "data_sources" / "master_data.xlsx"
        if not excel_path.exists():
            print(f"[ERROR] Excel file not found at: {excel_path}")
            return {"ok": False, "message": f"File not found: {excel_path}"}

        stats = seed_service.seed_from_excel(db)
        
        if "error" in stats:
             print(f"[ERROR] Seed service returned error: {stats['error']}")
             return {"ok": False, "message": stats["error"]}
             
        db.commit()
        print("[SUCCESS] Database seeded successfully.")
        return {"ok": True, "stats": stats, "source": "Excel"}
        
    except Exception as e:
        db.rollback()
        print("!!!!!!!!!!!!!! SEEDING ERROR !!!!!!!!!!!!!!")
        traceback.print_exc()  # چاپ کامل متن خطا در ترمینال
        raise HTTPException(status_code=500, detail=f"Seeding failed: {str(e)}")


# --- Organizations ---
@router.get("/organizations")
def list_organizations_settings(
    include_inactive: bool = Query(default=False),
    tree: bool = Query(default=False),
    page: Optional[int] = Query(default=None, ge=1),
    page_size: Optional[int] = Query(default=None, ge=1, le=200),
    search: Optional[str] = Query(default=None),
    org_type: Optional[str] = Query(default=None),
    status: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    _: DbUser = Depends(require_permission("organizations:read")),
):
    return organizations_settings_service.list_organizations(
        db,
        include_inactive=include_inactive,
        tree=tree,
        page=page,
        page_size=page_size,
        search=search,
        org_type=org_type,
        status=status,
    )


@router.post("/organizations/upsert")
def upsert_organization_settings(
    payload: OrganizationIn,
    db: Session = Depends(get_db),
    current_user: DbUser = Depends(require_permission("organizations:manage")),
):
    return organizations_settings_service.upsert_organization(db, payload, actor=current_user)


@router.post("/organizations/delete")
def delete_organization_settings(
    payload: OrganizationDeleteIn,
    db: Session = Depends(get_db),
    current_user: DbUser = Depends(require_permission("organizations:manage")),
):
    return organizations_settings_service.delete_organization(db, payload, actor=current_user)


# --- Projects ---
@router.get("/projects")
def list_projects(db: Session = Depends(get_db)):
    projects = db.query(Project).order_by(Project.code).all()
    return {"ok": True, "items": [
        {
            "id": p.id, "code": p.code, "project_code": p.code,
            "project_name": p.name_e or p.name_p,
            "root_path": p.root_path, "is_active": p.is_active,
            "docnum_template": p.docnum_template
        } for p in projects
    ]}

@router.post("/projects/upsert")
def upsert_project(
    payload: ProjectIn,
    db: Session = Depends(get_db),
    current_user: DbUser = Depends(require_permission("settings:update")),
):
    code = _upper(payload.code)
    if not code: raise HTTPException(status_code=400, detail="code is required")
    proj = db.query(Project).filter(Project.code == code).first()
    before = _as_dict(proj, ["code", "name_e", "name_p", "root_path", "is_active", "docnum_template"])
    pname = _norm(payload.project_name) or _norm(payload.name_e) or _norm(payload.name_p)
    if proj:
        if pname: proj.name_e = pname
        proj.root_path = _norm(payload.root_path) or proj.root_path
        if payload.is_active is not None: proj.is_active = payload.is_active
        proj.docnum_template = _norm(payload.docnum_template) or proj.docnum_template
    else:
        proj = Project(code=code, name_e=pname, root_path=_norm(payload.root_path),
                       is_active=payload.is_active if payload.is_active is not None else True,
                       docnum_template=_norm(payload.docnum_template) or "{PROJECT}-{MDR}{PKG}-{BLK}{LVL}")
        db.add(proj)
    _audit_log(
        db,
        actor=current_user,
        action="project.upsert",
        target_type="project",
        target_key=code,
        before=before,
        after=_as_dict(proj, ["code", "name_e", "name_p", "root_path", "is_active", "docnum_template"]),
    )
    db.commit()
    return {"ok": True, "message": "Project upserted", "code": code}

@router.post("/projects/delete")
def delete_project(
    payload: ProjectDeleteIn,
    db: Session = Depends(get_db),
    current_user: DbUser = Depends(require_permission("settings:update")),
):
    code = _upper(payload.code)
    row = db.query(Project).filter(Project.code == code).first()
    if not row:
        return {"ok": True, "message": "Project not found (noop)"}
    before = _as_dict(row, ["code", "name_e", "name_p", "root_path", "is_active", "docnum_template"])

    if payload.hard_delete:
        try:
            _audit_log(
                db,
                actor=current_user,
                action="project.delete.hard",
                target_type="project",
                target_key=code,
                before=before,
                after=None,
            )
            db.delete(row)
            db.commit()
            return {"ok": True, "message": "Project deleted", "code": code}
        except IntegrityError:
            db.rollback()
            raise HTTPException(
                status_code=409,
                detail=f"Project {code} is in use and cannot be hard deleted.",
            )

    row.is_active = False
    _audit_log(
        db,
        actor=current_user,
        action="project.delete.soft",
        target_type="project",
        target_key=code,
        before=before,
        after=_as_dict(row, ["code", "name_e", "name_p", "root_path", "is_active", "docnum_template"]),
    )
    db.commit()
    return {"ok": True, "message": "Project disabled", "code": code}


# --- Blocks ---
@router.get("/blocks")
def list_blocks(project_code: Optional[str] = Query(default=None), db: Session = Depends(get_db)):
    q = db.query(Block)
    if project_code: q = q.filter(Block.project_code == _upper(project_code))
    rows = q.order_by(Block.project_code, Block.sort_order, Block.code).all()
    return {"ok": True, "items": [
        {"id": b.id, "project_code": b.project_code, "code": b.code, "name_e": b.name_e, "name_p": b.name_p,
         "sort_order": b.sort_order, "is_active": b.is_active} for b in rows
    ]}

@router.post("/blocks/upsert")
def upsert_block(
    payload: BlockIn,
    db: Session = Depends(get_db),
    current_user: DbUser = Depends(require_permission("settings:update")),
):
    pcode = _upper(payload.project_code)
    bcode = _upper(payload.code)
    proj = db.query(Project).filter(Project.code == pcode).first()
    if not proj: raise HTTPException(status_code=400, detail=f"Project {pcode} not found")
    blk = db.query(Block).filter(Block.project_code == pcode, Block.code == bcode).first()
    before = _as_dict(blk, ["project_code", "code", "name_e", "name_p", "sort_order", "is_active"])
    if blk:
        blk.name_e = _norm(payload.name_e) or blk.name_e
        blk.name_p = _norm(payload.name_p) or blk.name_p
        blk.sort_order = payload.sort_order
        blk.is_active = payload.is_active
    else:
        blk = Block(project_code=pcode, code=bcode, name_e=_norm(payload.name_e) or bcode,
                    name_p=_norm(payload.name_p), sort_order=payload.sort_order, is_active=payload.is_active)
        db.add(blk)
    _audit_log(
        db,
        actor=current_user,
        action="block.upsert",
        target_type="block",
        target_key=f"{pcode}:{bcode}",
        before=before,
        after=_as_dict(blk, ["project_code", "code", "name_e", "name_p", "sort_order", "is_active"]),
    )
    db.commit()
    return {"ok": True, "message": "Block upserted", "project_code": pcode, "code": bcode}

@router.post("/blocks/delete")
def delete_block(
    payload: BlockDeleteIn,
    db: Session = Depends(get_db),
    current_user: DbUser = Depends(require_permission("settings:update")),
):
    pcode = _upper(payload.project_code)
    bcode = _upper(payload.code)
    blk = db.query(Block).filter(Block.project_code == pcode, Block.code == bcode).first()
    if not blk: return {"ok": True, "message": "Block not found (noop)"}
    before = _as_dict(blk, ["project_code", "code", "name_e", "name_p", "sort_order", "is_active"])
    if payload.hard_delete: db.delete(blk)
    else: blk.is_active = False
    _audit_log(
        db,
        actor=current_user,
        action="block.delete.hard" if payload.hard_delete else "block.delete.soft",
        target_type="block",
        target_key=f"{pcode}:{bcode}",
        before=before,
        after=None if payload.hard_delete else _as_dict(blk, ["project_code", "code", "name_e", "name_p", "sort_order", "is_active"]),
    )
    db.commit()
    return {"ok": True, "message": "Block deleted" if payload.hard_delete else "Block disabled"}


# --- MDR Categories ---
@router.get("/mdr-categories")
def list_mdr_categories(db: Session = Depends(get_db)):
    rows = db.query(MdrCategory).order_by(MdrCategory.sort_order, MdrCategory.code).all()
    return {"ok": True, "items": [
        {"code": r.code, "name_e": r.name_e, "name_p": r.name_p, "folder_name": r.folder_name,
         "sort_order": r.sort_order, "is_active": r.is_active} for r in rows
    ]}

@router.post("/mdr-categories/upsert")
def upsert_mdr_category(
    payload: MdrCategoryIn,
    db: Session = Depends(get_db),
    current_user: DbUser = Depends(require_permission("settings:update")),
):
    code = _upper(payload.code)
    if not code: raise HTTPException(status_code=400, detail="code is required")
    row = db.query(MdrCategory).filter(MdrCategory.code == code).first()
    before = _as_dict(row, ["code", "name_e", "name_p", "folder_name", "sort_order", "is_active"])
    if row:
        row.name_e = _norm(payload.name_e) or row.name_e
        row.name_p = _norm(payload.name_p) or row.name_p
        row.folder_name = _norm(payload.folder_name) or row.folder_name
        row.sort_order = payload.sort_order
        row.is_active = payload.is_active
    else:
        row = MdrCategory(code=code, name_e=_norm(payload.name_e), name_p=_norm(payload.name_p),
                          folder_name=_norm(payload.folder_name) or _norm(payload.name_e),
                          sort_order=payload.sort_order, is_active=payload.is_active)
        db.add(row)
    _audit_log(
        db,
        actor=current_user,
        action="mdr_category.upsert",
        target_type="mdr_category",
        target_key=code,
        before=before,
        after=_as_dict(row, ["code", "name_e", "name_p", "folder_name", "sort_order", "is_active"]),
    )
    db.commit()
    from app.api.v1.routers.lookup import invalidate_dictionary_cache

    invalidate_dictionary_cache()
    return {"ok": True, "message": "MDR Category upserted", "code": code}

@router.post("/mdr-categories/delete")
def delete_mdr_category(
    payload: MdrCategoryDeleteIn,
    db: Session = Depends(get_db),
    current_user: DbUser = Depends(require_permission("settings:update")),
):
    code = _upper(payload.code)
    row = db.query(MdrCategory).filter(MdrCategory.code == code).first()
    if not row: return {"ok": True, "message": "MDR Category not found (noop)"}
    before = _as_dict(row, ["code", "name_e", "name_p", "folder_name", "sort_order", "is_active"])
    if payload.hard_delete: db.delete(row)
    else: row.is_active = False
    _audit_log(
        db,
        actor=current_user,
        action="mdr_category.delete.hard" if payload.hard_delete else "mdr_category.delete.soft",
        target_type="mdr_category",
        target_key=code,
        before=before,
        after=None if payload.hard_delete else _as_dict(row, ["code", "name_e", "name_p", "folder_name", "sort_order", "is_active"]),
    )
    db.commit()
    from app.api.v1.routers.lookup import invalidate_dictionary_cache

    invalidate_dictionary_cache()
    return {"ok": True, "message": "MDR Category deleted" if payload.hard_delete else "MDR Category disabled"}


# --- Phases ---
@router.get("/phases")
def list_phases_settings(db: Session = Depends(get_db)):
    phases = db.query(Phase).order_by(Phase.ph_code).all()
    return {"ok": True, "items": [{"ph_code": p.ph_code, "name_e": p.name_e, "name_p": p.name_p} for p in phases]}

@router.post("/phases/upsert")
def upsert_phase_settings(
    payload: PhaseIn,
    db: Session = Depends(get_db),
    current_user: DbUser = Depends(require_permission("settings:update")),
):
    code = _upper(payload.ph_code)
    ph = db.query(Phase).filter(Phase.ph_code == code).first()
    before = _as_dict(ph, ["ph_code", "name_e", "name_p"])
    if ph: ph.name_e = payload.name_e; ph.name_p = payload.name_p
    else:
        ph = Phase(ph_code=code, name_e=payload.name_e, name_p=payload.name_p)
        db.add(ph)
    _audit_log(
        db,
        actor=current_user,
        action="phase.upsert",
        target_type="phase",
        target_key=code,
        before=before,
        after=_as_dict(ph, ["ph_code", "name_e", "name_p"]),
    )
    db.commit()
    return {"ok": True, "message": "Phase upserted"}

@router.post("/phases/delete")
def delete_phase_settings(
    payload: PhaseDeleteIn,
    db: Session = Depends(get_db),
    current_user: DbUser = Depends(require_permission("settings:update")),
):
    code = _upper(payload.ph_code)
    row = db.query(Phase).filter(Phase.ph_code == code).first()
    if not row:
        return {"ok": True, "message": "Phase not found (noop)"}
    before = _as_dict(row, ["ph_code", "name_e", "name_p"])
    try:
        _audit_log(
            db,
            actor=current_user,
            action="phase.delete.hard",
            target_type="phase",
            target_key=code,
            before=before,
            after=None,
        )
        db.delete(row)
        db.commit()
        return {"ok": True, "message": "Phase deleted", "ph_code": code}
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail=f"Phase {code} is in use by documents and cannot be deleted.",
        )


# --- Disciplines ---
@router.get("/disciplines")
def list_disciplines_settings(db: Session = Depends(get_db)):
    discs = db.query(Discipline).order_by(Discipline.code).all()
    return {"ok": True, "items": [{"code": d.code, "discipline_code": d.code, "name_e": d.name_e, "name_p": d.name_p} for d in discs]}

@router.post("/disciplines/upsert")
def upsert_discipline_settings(
    payload: DisciplineIn,
    db: Session = Depends(get_db),
    current_user: DbUser = Depends(require_permission("settings:update")),
):
    code = _upper(payload.code)
    disc = db.query(Discipline).filter(Discipline.code == code).first()
    before = _as_dict(disc, ["code", "name_e", "name_p"])
    if disc:
        disc.name_e = payload.name_e
        if payload.name_p: disc.name_p = payload.name_p
    else:
        disc = Discipline(code=code, name_e=payload.name_e, name_p=payload.name_p)
        db.add(disc)
    _audit_log(
        db,
        actor=current_user,
        action="discipline.upsert",
        target_type="discipline",
        target_key=code,
        before=before,
        after=_as_dict(disc, ["code", "name_e", "name_p"]),
    )
    db.commit()
    return {"ok": True, "message": "Discipline upserted"}

@router.post("/disciplines/delete")
def delete_discipline_settings(
    payload: DisciplineDeleteIn,
    db: Session = Depends(get_db),
    current_user: DbUser = Depends(require_permission("settings:update")),
):
    code = _upper(payload.code)
    row = db.query(Discipline).filter(Discipline.code == code).first()
    if not row:
        return {"ok": True, "message": "Discipline not found (noop)"}
    before = _as_dict(row, ["code", "name_e", "name_p"])
    try:
        _audit_log(
            db,
            actor=current_user,
            action="discipline.delete.hard",
            target_type="discipline",
            target_key=code,
            before=before,
            after=None,
        )
        db.delete(row)
        db.commit()
        return {"ok": True, "message": "Discipline deleted", "code": code}
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail=f"Discipline {code} is in use and cannot be deleted.",
        )


# --- Packages ---
@router.get("/packages")
def list_packages_settings(discipline_code: Optional[str] = Query(default=None), db: Session = Depends(get_db)):
    q = db.query(Package)
    if discipline_code:
        q = q.filter(Package.discipline_code == _upper(discipline_code))
    rows = q.order_by(Package.discipline_code, Package.package_code).all()
    return {"ok": True, "items": [
        {
            "discipline_code": r.discipline_code,
            "package_code": r.package_code,
            "name_e": r.name_e,
            "name_p": r.name_p,
        }
        for r in rows
    ]}

@router.post("/packages/upsert")
def upsert_package_settings(
    payload: PackageIn,
    db: Session = Depends(get_db),
    current_user: DbUser = Depends(require_permission("settings:update")),
):
    dcode = _upper(payload.discipline_code)
    raw_pcode = _upper(payload.package_code)

    disc = db.query(Discipline).filter(Discipline.code == dcode).first()
    if not disc:
        raise HTTPException(status_code=400, detail=f"Discipline {dcode} not found")

    normalized_input_code = _normalize_package_code_by_discipline(raw_pcode, dcode)
    candidate_codes: List[str] = []
    if raw_pcode:
        candidate_codes.append(raw_pcode)
    if normalized_input_code and normalized_input_code not in candidate_codes:
        candidate_codes.append(normalized_input_code)

    row = None
    for code in candidate_codes:
        row = db.query(Package).filter(Package.discipline_code == dcode, Package.package_code == code).first()
        if row:
            break

    before = _as_dict(row, ["discipline_code", "package_code", "name_e", "name_p"])
    if row:
        pcode = row.package_code
        row.name_e = _norm(payload.name_e)
        row.name_p = _norm(payload.name_p) or row.name_p
    else:
        pcode = _next_package_code_for_discipline(db, dcode)
        row = Package(
            discipline_code=dcode,
            package_code=pcode,
            name_e=_norm(payload.name_e),
            name_p=_norm(payload.name_p),
        )
        db.add(row)
    _audit_log(
        db,
        actor=current_user,
        action="package.upsert",
        target_type="package",
        target_key=f"{dcode}:{pcode}",
        before=before,
        after=_as_dict(row, ["discipline_code", "package_code", "name_e", "name_p"]),
    )
    db.commit()
    return {"ok": True, "message": "Package upserted", "discipline_code": dcode, "package_code": pcode}

@router.post("/packages/delete")
def delete_package_settings(
    payload: PackageDeleteIn,
    db: Session = Depends(get_db),
    current_user: DbUser = Depends(require_permission("settings:update")),
):
    dcode = _upper(payload.discipline_code)
    pcode = _upper(payload.package_code)
    row = db.query(Package).filter(Package.discipline_code == dcode, Package.package_code == pcode).first()
    if not row:
        return {"ok": True, "message": "Package not found (noop)"}
    before = _as_dict(row, ["discipline_code", "package_code", "name_e", "name_p"])
    try:
        _audit_log(
            db,
            actor=current_user,
            action="package.delete.hard",
            target_type="package",
            target_key=f"{dcode}:{pcode}",
            before=before,
            after=None,
        )
        db.delete(row)
        db.commit()
        return {"ok": True, "message": "Package deleted", "discipline_code": dcode, "package_code": pcode}
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail=f"Package {pcode} in discipline {dcode} is in use and cannot be deleted.",
        )


# --- Levels ---
@router.get("/levels")
def list_levels_settings(db: Session = Depends(get_db)):
    levels = db.query(Level).order_by(Level.sort_order, Level.code).all()
    return {"ok": True, "items": [{"code": l.code, "name_e": l.name_e, "name_p": l.name_p, "sort_order": l.sort_order} for l in levels]}

@router.post("/levels/upsert")
def upsert_level_settings(
    payload: LevelIn,
    db: Session = Depends(get_db),
    current_user: DbUser = Depends(require_permission("settings:update")),
):
    code = _norm(payload.code)
    lvl = db.query(Level).filter(Level.code == code).first()
    before = _as_dict(lvl, ["code", "name_e", "name_p", "sort_order"])
    if lvl:
        if payload.name_e: lvl.name_e = payload.name_e
        if payload.name_p: lvl.name_p = payload.name_p
        lvl.sort_order = payload.sort_order
    else:
        lvl = Level(code=code, name_e=payload.name_e or code, name_p=payload.name_p, sort_order=payload.sort_order)
        db.add(lvl)
    _audit_log(
        db,
        actor=current_user,
        action="level.upsert",
        target_type="level",
        target_key=code,
        before=before,
        after=_as_dict(lvl, ["code", "name_e", "name_p", "sort_order"]),
    )
    db.commit()
    return {"ok": True, "message": "Level upserted"}

@router.post("/levels/delete")
def delete_level_settings(
    payload: LevelDeleteIn,
    db: Session = Depends(get_db),
    current_user: DbUser = Depends(require_permission("settings:update")),
):
    code = _norm(payload.code)
    row = db.query(Level).filter(Level.code == code).first()
    if not row:
        return {"ok": True, "message": "Level not found (noop)"}
    before = _as_dict(row, ["code", "name_e", "name_p", "sort_order"])
    try:
        _audit_log(
            db,
            actor=current_user,
            action="level.delete.hard",
            target_type="level",
            target_key=code,
            before=before,
            after=None,
        )
        db.delete(row)
        db.commit()
        return {"ok": True, "message": "Level deleted", "code": code}
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail=f"Level {code} is in use by documents and cannot be deleted.",
        )


# --- Statuses (✅ ADDED) ---
@router.get("/statuses")
def list_statuses_settings(db: Session = Depends(get_db)):
    statuses = db.query(DocStatus).order_by(DocStatus.sort_order).all()
    return {"ok": True, "items": [{"code": s.code, "name": s.name, "description": s.description, "sort_order": s.sort_order} for s in statuses]}

@router.post("/statuses/upsert")
def upsert_status_settings(
    payload: DocStatusIn,
    db: Session = Depends(get_db),
    current_user: DbUser = Depends(require_permission("settings:update")),
):
    code = _upper(payload.code)
    st = db.query(DocStatus).filter(DocStatus.code == code).first()
    before = _as_dict(st, ["code", "name", "description", "sort_order"])
    if st:
        st.name = payload.name
        st.description = payload.description
        st.sort_order = payload.sort_order
    else:
        st = DocStatus(code=code, name=payload.name, description=payload.description, sort_order=payload.sort_order)
        db.add(st)
    _audit_log(
        db,
        actor=current_user,
        action="status.upsert",
        target_type="status",
        target_key=code,
        before=before,
        after=_as_dict(st, ["code", "name", "description", "sort_order"]),
    )
    db.commit()
    return {"ok": True, "message": "Status upserted"}

@router.post("/statuses/delete")
def delete_status_settings(
    payload: DocStatusDeleteIn,
    db: Session = Depends(get_db),
    current_user: DbUser = Depends(require_permission("settings:update")),
):
    code = _upper(payload.code)
    row = db.query(DocStatus).filter(DocStatus.code == code).first()
    if not row:
        return {"ok": True, "message": "Status not found (noop)"}
    before = _as_dict(row, ["code", "name", "description", "sort_order"])
    _audit_log(
        db,
        actor=current_user,
        action="status.delete.hard",
        target_type="status",
        target_key=code,
        before=before,
        after=None,
    )
    db.delete(row)
    db.commit()
    return {"ok": True, "message": "Status deleted", "code": code}


# --- Correspondence Parameters ---
@router.get("/correspondence-issuing")
def list_correspondence_issuing_settings(db: Session = Depends(get_db)):
    rows = (
        db.query(IssuingEntity)
        .order_by(IssuingEntity.sort_order.asc(), IssuingEntity.code.asc())
        .all()
    )
    return {
        "ok": True,
        "items": [
            {
                "code": row.code,
                "name_e": row.name_e,
                "name_p": row.name_p,
                "project_code": row.project_code,
                "is_active": bool(row.is_active),
                "sort_order": int(row.sort_order or 0),
            }
            for row in rows
        ],
    }


@router.post("/correspondence-issuing/upsert")
def upsert_correspondence_issuing_settings(
    payload: CorrespondenceIssuingIn,
    db: Session = Depends(get_db),
    current_user: DbUser = Depends(require_permission("settings:update")),
):
    code = _upper(payload.code)
    if not code:
        raise HTTPException(status_code=400, detail="code is required")

    project_code = _upper(payload.project_code) or None
    if project_code:
        project = db.query(Project).filter(Project.code == project_code).first()
        if not project:
            raise HTTPException(status_code=404, detail=f"Project not found: {project_code}")

    name_e = _norm(payload.name_e) or _norm(payload.name_p)
    if not name_e:
        raise HTTPException(status_code=400, detail="name_e is required")

    row = db.query(IssuingEntity).filter(IssuingEntity.code == code).first()
    before = _as_dict(row, ["code", "name_e", "name_p", "project_code", "is_active", "sort_order"])
    if row:
        row.name_e = name_e
        row.name_p = _norm(payload.name_p) or None
        row.project_code = project_code
        row.is_active = bool(payload.is_active)
        row.sort_order = int(payload.sort_order or 0)
    else:
        row = IssuingEntity(
            code=code,
            name_e=name_e,
            name_p=_norm(payload.name_p) or None,
            project_code=project_code,
            is_active=bool(payload.is_active),
            sort_order=int(payload.sort_order or 0),
        )
        db.add(row)

    _audit_log(
        db,
        actor=current_user,
        action="correspondence_issuing.upsert",
        target_type="correspondence_issuing",
        target_key=code,
        before=before,
        after=_as_dict(row, ["code", "name_e", "name_p", "project_code", "is_active", "sort_order"]),
    )
    db.commit()
    return {"ok": True, "message": "Correspondence issuing upserted", "code": code}


@router.post("/correspondence-issuing/delete")
def delete_correspondence_issuing_settings(
    payload: CorrespondenceIssuingDeleteIn,
    db: Session = Depends(get_db),
    current_user: DbUser = Depends(require_permission("settings:update")),
):
    code = _upper(payload.code)
    row = db.query(IssuingEntity).filter(IssuingEntity.code == code).first()
    if not row:
        return {"ok": True, "message": "Issuing entity not found (noop)"}

    before = _as_dict(row, ["code", "name_e", "name_p", "project_code", "is_active", "sort_order"])
    if payload.hard_delete:
        try:
            _audit_log(
                db,
                actor=current_user,
                action="correspondence_issuing.delete.hard",
                target_type="correspondence_issuing",
                target_key=code,
                before=before,
                after=None,
            )
            db.delete(row)
            db.commit()
            return {"ok": True, "message": "Issuing entity deleted", "code": code}
        except IntegrityError:
            db.rollback()
            raise HTTPException(
                status_code=409,
                detail=f"Issuing entity {code} is in use by correspondences and cannot be hard deleted.",
            )

    row.is_active = False
    _audit_log(
        db,
        actor=current_user,
        action="correspondence_issuing.delete.soft",
        target_type="correspondence_issuing",
        target_key=code,
        before=before,
        after=_as_dict(row, ["code", "name_e", "name_p", "project_code", "is_active", "sort_order"]),
    )
    db.commit()
    return {"ok": True, "message": "Issuing entity disabled", "code": code}


@router.get("/correspondence-categories")
def list_correspondence_categories_settings(db: Session = Depends(get_db)):
    rows = (
        db.query(CorrespondenceCategory)
        .order_by(CorrespondenceCategory.sort_order.asc(), CorrespondenceCategory.code.asc())
        .all()
    )
    return {
        "ok": True,
        "items": [
            {
                "code": row.code,
                "name_e": row.name_e,
                "name_p": row.name_p,
                "is_active": bool(row.is_active),
                "sort_order": int(row.sort_order or 0),
            }
            for row in rows
        ],
    }


@router.post("/correspondence-categories/upsert")
def upsert_correspondence_categories_settings(
    payload: CorrespondenceCategoryIn,
    db: Session = Depends(get_db),
    current_user: DbUser = Depends(require_permission("settings:update")),
):
    code = _upper(payload.code)
    if not code:
        raise HTTPException(status_code=400, detail="code is required")

    name_e = _norm(payload.name_e) or _norm(payload.name_p)
    if not name_e:
        raise HTTPException(status_code=400, detail="name_e is required")

    row = db.query(CorrespondenceCategory).filter(CorrespondenceCategory.code == code).first()
    before = _as_dict(row, ["code", "name_e", "name_p", "is_active", "sort_order"])
    if row:
        row.name_e = name_e
        row.name_p = _norm(payload.name_p) or None
        row.is_active = bool(payload.is_active)
        row.sort_order = int(payload.sort_order or 0)
    else:
        row = CorrespondenceCategory(
            code=code,
            name_e=name_e,
            name_p=_norm(payload.name_p) or None,
            is_active=bool(payload.is_active),
            sort_order=int(payload.sort_order or 0),
        )
        db.add(row)

    _audit_log(
        db,
        actor=current_user,
        action="correspondence_category.upsert",
        target_type="correspondence_category",
        target_key=code,
        before=before,
        after=_as_dict(row, ["code", "name_e", "name_p", "is_active", "sort_order"]),
    )
    db.commit()
    return {"ok": True, "message": "Correspondence category upserted", "code": code}


@router.post("/correspondence-categories/delete")
def delete_correspondence_categories_settings(
    payload: CorrespondenceCategoryDeleteIn,
    db: Session = Depends(get_db),
    current_user: DbUser = Depends(require_permission("settings:update")),
):
    code = _upper(payload.code)
    row = db.query(CorrespondenceCategory).filter(CorrespondenceCategory.code == code).first()
    if not row:
        return {"ok": True, "message": "Correspondence category not found (noop)"}

    before = _as_dict(row, ["code", "name_e", "name_p", "is_active", "sort_order"])
    if payload.hard_delete:
        try:
            _audit_log(
                db,
                actor=current_user,
                action="correspondence_category.delete.hard",
                target_type="correspondence_category",
                target_key=code,
                before=before,
                after=None,
            )
            db.delete(row)
            db.commit()
            return {"ok": True, "message": "Correspondence category deleted", "code": code}
        except IntegrityError:
            db.rollback()
            raise HTTPException(
                status_code=409,
                detail=f"Correspondence category {code} is in use and cannot be hard deleted.",
            )

    row.is_active = False
    _audit_log(
        db,
        actor=current_user,
        action="correspondence_category.delete.soft",
        target_type="correspondence_category",
        target_key=code,
        before=before,
        after=_as_dict(row, ["code", "name_e", "name_p", "is_active", "sort_order"]),
    )
    db.commit()
    return {"ok": True, "message": "Correspondence category disabled", "code": code}


def _serialize_correspondence_department(row: CorrespondenceDepartment) -> Dict[str, Any]:
    return {
        "code": row.code,
        "name_e": row.name_e,
        "name_p": row.name_p,
        "is_active": bool(row.is_active),
        "sort_order": int(row.sort_order or 0),
    }


@router.get("/correspondence-departments")
def list_correspondence_departments_settings(db: Session = Depends(get_db)):
    rows = (
        db.query(CorrespondenceDepartment)
        .order_by(CorrespondenceDepartment.sort_order.asc(), CorrespondenceDepartment.code.asc())
        .all()
    )
    return {"ok": True, "items": [_serialize_correspondence_department(row) for row in rows]}


@router.post("/correspondence-departments/upsert")
def upsert_correspondence_departments_settings(
    payload: CorrespondenceDepartmentIn,
    db: Session = Depends(get_db),
    current_user: DbUser = Depends(require_permission("settings:update")),
):
    code = _upper(payload.code)
    if not code:
        raise HTTPException(status_code=400, detail="code is required")

    name_e = _norm(payload.name_e) or _norm(payload.name_p)
    if not name_e:
        raise HTTPException(status_code=400, detail="name_e is required")

    row = db.query(CorrespondenceDepartment).filter(CorrespondenceDepartment.code == code).first()
    before = _as_dict(row, ["code", "name_e", "name_p", "is_active", "sort_order"])
    if row:
        row.name_e = name_e
        row.name_p = _norm(payload.name_p) or None
        row.is_active = bool(payload.is_active)
        row.sort_order = int(payload.sort_order or 0)
    else:
        row = CorrespondenceDepartment(
            code=code,
            name_e=name_e,
            name_p=_norm(payload.name_p) or None,
            is_active=bool(payload.is_active),
            sort_order=int(payload.sort_order or 0),
        )
        db.add(row)

    _audit_log(
        db,
        actor=current_user,
        action="correspondence_department.upsert",
        target_type="correspondence_department",
        target_key=code,
        before=before,
        after=_serialize_correspondence_department(row),
    )
    db.commit()
    return {"ok": True, "message": "Correspondence department upserted", "code": code}


@router.post("/correspondence-departments/delete")
def delete_correspondence_departments_settings(
    payload: CorrespondenceDepartmentDeleteIn,
    db: Session = Depends(get_db),
    current_user: DbUser = Depends(require_permission("settings:update")),
):
    code = _upper(payload.code)
    row = db.query(CorrespondenceDepartment).filter(CorrespondenceDepartment.code == code).first()
    if not row:
        return {"ok": True, "message": "Correspondence department not found (noop)"}

    before = _serialize_correspondence_department(row)
    if payload.hard_delete:
        try:
            _audit_log(
                db,
                actor=current_user,
                action="correspondence_department.delete.hard",
                target_type="correspondence_department",
                target_key=code,
                before=before,
                after=None,
            )
            db.delete(row)
            db.commit()
            return {"ok": True, "message": "Correspondence department deleted", "code": code}
        except IntegrityError:
            db.rollback()
            raise HTTPException(
                status_code=409,
                detail=f"Correspondence department {code} is in use and cannot be hard deleted.",
            )

    row.is_active = False
    _audit_log(
        db,
        actor=current_user,
        action="correspondence_department.delete.soft",
        target_type="correspondence_department",
        target_key=code,
        before=before,
        after=_serialize_correspondence_department(row),
    )
    db.commit()
    return {"ok": True, "message": "Correspondence department disabled", "code": code}


def _serialize_tag_setting(row: DocumentTag) -> Dict[str, Any]:
    return {
        "id": int(row.id or 0),
        "scope": getattr(row, "scope", None) or tag_service.TAG_SCOPE_DOCUMENT,
        "name": row.name,
        "color": row.color,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


def _upsert_tag_setting(
    *,
    payload: DocumentTagSettingIn | CorrespondenceTagIn,
    scope: str,
    target_type: str,
    action_prefix: str,
    db: Session,
    current_user: DbUser,
) -> DocumentTag:
    if payload.id:
        row = tag_service.update_tag(
            db,
            int(payload.id),
            name=payload.name,
            color=payload.color,
            scope=scope,
        )
        action = f"{action_prefix}.update"
    else:
        row = tag_service.create_tag(
            db,
            name=payload.name,
            color=payload.color,
            user=current_user,
            scope=scope,
        )
        action = f"{action_prefix}.create"
    _audit_log(
        db,
        actor=current_user,
        action=action,
        target_type=target_type,
        target_key=str(int(row.id or 0)),
        before=None,
        after=_serialize_tag_setting(row),
    )
    db.commit()
    return row


def _delete_tag_setting(
    *,
    tag_id: int,
    scope: str,
    target_type: str,
    action: str,
    db: Session,
    current_user: DbUser,
) -> None:
    row = tag_service.get_tag_or_404(db, int(tag_id), scope=scope)
    before = _serialize_tag_setting(row)
    tag_service.delete_tag(db, int(tag_id), scope=scope)
    _audit_log(
        db,
        actor=current_user,
        action=action,
        target_type=target_type,
        target_key=str(int(tag_id)),
        before=before,
        after=None,
    )
    db.commit()


@router.get("/document-tags")
def list_document_tags_settings(db: Session = Depends(get_db)):
    rows = tag_service.list_tags(db, scope=tag_service.TAG_SCOPE_DOCUMENT)
    return {"ok": True, "items": [_serialize_tag_setting(row) for row in rows]}


@router.post("/document-tags/upsert")
def upsert_document_tag_settings(
    payload: DocumentTagSettingIn,
    db: Session = Depends(get_db),
    current_user: DbUser = Depends(require_permission("settings:update")),
):
    row = _upsert_tag_setting(
        payload=payload,
        scope=tag_service.TAG_SCOPE_DOCUMENT,
        target_type="document_tag",
        action_prefix="document_tag",
        db=db,
        current_user=current_user,
    )
    return {"ok": True, "message": "Document tag upserted", "id": int(row.id or 0)}


@router.post("/document-tags/delete")
def delete_document_tag_settings(
    payload: DocumentTagSettingDeleteIn,
    db: Session = Depends(get_db),
    current_user: DbUser = Depends(require_permission("settings:update")),
):
    _delete_tag_setting(
        tag_id=int(payload.id),
        scope=tag_service.TAG_SCOPE_DOCUMENT,
        target_type="document_tag",
        action="document_tag.delete",
        db=db,
        current_user=current_user,
    )
    return {"ok": True, "message": "Document tag deleted", "id": int(payload.id)}


@router.get("/correspondence-tags")
def list_correspondence_tags_settings(db: Session = Depends(get_db)):
    rows = tag_service.list_tags(db, scope=tag_service.TAG_SCOPE_CORRESPONDENCE)
    return {"ok": True, "items": [_serialize_tag_setting(row) for row in rows]}


@router.post("/correspondence-tags/upsert")
def upsert_correspondence_tag_settings(
    payload: CorrespondenceTagIn,
    db: Session = Depends(get_db),
    current_user: DbUser = Depends(require_permission("settings:update")),
):
    row = _upsert_tag_setting(
        payload=payload,
        scope=tag_service.TAG_SCOPE_CORRESPONDENCE,
        target_type="correspondence_tag",
        action_prefix="correspondence_tag",
        db=db,
        current_user=current_user,
    )
    return {"ok": True, "message": "Correspondence tag upserted", "id": int(row.id or 0)}


@router.post("/correspondence-tags/delete")
def delete_correspondence_tag_settings(
    payload: CorrespondenceTagDeleteIn,
    db: Session = Depends(get_db),
    current_user: DbUser = Depends(require_permission("settings:update")),
):
    _delete_tag_setting(
        tag_id=int(payload.id),
        scope=tag_service.TAG_SCOPE_CORRESPONDENCE,
        target_type="correspondence_tag",
        action="correspondence_tag.delete",
        db=db,
        current_user=current_user,
    )
    return {"ok": True, "message": "Correspondence tag deleted", "id": int(payload.id)}


@router.get("/transmittal-parties")
def get_transmittal_parties_settings(db: Session = Depends(get_db)):
    return {"ok": True, **get_transmittal_parties(db)}


@router.post("/transmittal-parties")
def save_transmittal_parties_settings(
    payload: TransmittalPartiesIn,
    db: Session = Depends(get_db),
    current_user: DbUser = Depends(require_permission("settings:update")),
):
    before = get_transmittal_parties(db)
    after = set_transmittal_parties(db, payload.model_dump())
    _audit_log(
        db,
        actor=current_user,
        action="transmittal_parties.update",
        target_type="transmittal_parties",
        target_key="custom.transmittal.parties.v1",
        before=before,
        after=after,
    )
    db.commit()
    return {"ok": True, "message": "Transmittal parties saved", **after}


# --- KV ---
@router.get("/kv")
def kv_list(
    include_legacy: bool = Query(default=False),
    db: Session = Depends(get_db),
):
    return {"ok": True, "items": _kv_get_all(db, include_legacy=include_legacy)}

@router.post("/kv/set")
def kv_set(
    payload: KvIn,
    db: Session = Depends(get_db),
    current_user: DbUser = Depends(require_permission("settings:update")),
):
    key = _norm(payload.key)
    if not _is_allowed_kv_write_key(key):
        raise HTTPException(
            status_code=403,
            detail=(
                "KV key is not allowed. "
                f"Allowed prefixes: {', '.join(KV_ALLOWED_WRITE_PREFIXES)}"
            ),
        )

    before_row = db.query(SettingsKV).filter(SettingsKV.key == key).first()
    before_val = before_row.value if before_row else None

    _kv_set(db, key, payload.value)
    _audit_log(
        db,
        actor=current_user,
        action="kv.set",
        target_type="kv",
        target_key=key,
        before={"value": before_val},
        after={"value": payload.value},
    )
    db.commit()
    return {"ok": True, "message": "Setting saved"}


@router.get("/storage-paths")
def get_storage_paths(db: Session = Depends(get_db)):
    return settings_storage_service.get_storage_paths_settings(db)


@router.post("/storage-paths")
def save_storage_paths(
    payload: StoragePathsIn,
    db: Session = Depends(get_db),
    current_user: DbUser = Depends(require_permission("settings:update")),
):
    data = payload.model_dump()
    if payload.site_log_storage_path is None:
        data.pop("site_log_storage_path", None)
    return settings_storage_service.save_storage_paths_settings(db, data, actor=current_user)


@router.get("/storage-policy")
def get_storage_policy_settings(db: Session = Depends(get_db)):
    return settings_storage_service.get_storage_policy_settings(db)


@router.post("/storage-policy")
def save_storage_policy_settings(
    payload: StoragePolicyIn,
    db: Session = Depends(get_db),
    current_user: DbUser = Depends(require_permission("settings:update")),
):
    return settings_storage_service.save_storage_policy_settings(
        db,
        payload.model_dump(exclude_unset=True),
        actor=current_user,
    )


@router.get("/storage-integrations")
def get_storage_integrations_settings(db: Session = Depends(get_db)):
    return settings_storage_service.get_storage_integrations_settings(db)


@router.post("/storage-integrations")
def save_storage_integrations_settings(
    payload: StorageIntegrationsIn,
    db: Session = Depends(get_db),
    current_user: DbUser = Depends(require_permission("settings:update")),
):
    return settings_storage_service.save_storage_integrations_settings(
        db,
        payload.model_dump(exclude_unset=True),
        actor=current_user,
    )


@router.post("/storage-integrations/openproject/clear-token")
def clear_storage_openproject_token(
    db: Session = Depends(get_db),
    current_user: DbUser = Depends(require_permission("settings:update")),
):
    return settings_storage_service.clear_storage_openproject_token_settings(db, actor=current_user)


@router.get("/power-bi/tokens")
def list_power_bi_tokens(
    include_inactive: bool = Query(default=False),
    db: Session = Depends(get_db),
    _: DbUser = Depends(require_permission("settings:update")),
):
    query = db.query(PowerBiApiToken)
    if not include_inactive:
        query = query.filter(PowerBiApiToken.is_active.is_(True), PowerBiApiToken.revoked_at.is_(None))
    rows = query.order_by(PowerBiApiToken.id.desc()).all()
    return {
        "ok": True,
        "items": [serialize_power_bi_token(row) for row in rows],
        "defaults": {"scopes": POWER_BI_DEFAULT_SCOPES},
    }


@router.post("/power-bi/tokens/mint")
def mint_power_bi_token(
    payload: PowerBiTokenMintIn,
    db: Session = Depends(get_db),
    current_user: DbUser = Depends(require_permission("settings:update")),
):
    row, raw_token = create_power_bi_token(
        db,
        name=payload.name,
        created_by_id=int(current_user.id or 0) if getattr(current_user, "id", None) else None,
        expires_at=payload.expires_at,
        allowed_project_codes=payload.allowed_project_codes or [],
        allowed_report_sections=payload.allowed_report_sections or [],
        allowed_ip_ranges=payload.allowed_ip_ranges or [],
    )
    item = serialize_power_bi_token(row)
    _audit_log(
        db,
        actor=current_user,
        action="power_bi_token.mint",
        target_type="power_bi_api_token",
        target_key=str(row.id),
        before=None,
        after=item,
    )
    db.commit()
    db.refresh(row)
    item = serialize_power_bi_token(row)
    return {
        "ok": True,
        "item": item,
        "token": raw_token,
        "warning": "Power BI token is shown once. Save it securely now.",
    }


@router.post("/power-bi/tokens/{token_id}/revoke")
def revoke_power_bi_token(
    token_id: int,
    db: Session = Depends(get_db),
    current_user: DbUser = Depends(require_permission("settings:update")),
):
    row = db.query(PowerBiApiToken).filter(PowerBiApiToken.id == int(token_id)).first()
    if not row:
        raise HTTPException(status_code=404, detail="Power BI token not found")
    before = serialize_power_bi_token(row)
    row.is_active = False
    row.revoked_at = datetime.utcnow()
    after = serialize_power_bi_token(row)
    _audit_log(
        db,
        actor=current_user,
        action="power_bi_token.revoke",
        target_type="power_bi_api_token",
        target_key=str(row.id),
        before=before,
        after=after,
    )
    db.commit()
    return {"ok": True, "item": after}


@router.get("/bim-revit")
def get_bim_revit_settings(
    db: Session = Depends(get_db),
    _: DbUser = Depends(require_permission("settings:update")),
):
    current = get_bim_revit_integration(db)
    return {
        "ok": True,
        "settings": _masked_bim_revit_payload(current),
        "defaults": _masked_bim_revit_payload(DEFAULT_BIM_REVIT_INTEGRATION),
    }


@router.post("/bim-revit")
def save_bim_revit_settings(
    payload: BimRevitSettingsIn,
    db: Session = Depends(get_db),
    current_user: DbUser = Depends(require_permission("settings:update")),
):
    before = get_bim_revit_integration(db)
    incoming = payload.model_dump(exclude_unset=True)
    merged = dict(before)

    endpoint = incoming.get("api_endpoint_url")
    if endpoint is not None:
        endpoint_text = _norm(endpoint)
        if endpoint_text and not _is_valid_http_url(endpoint_text):
            raise HTTPException(status_code=400, detail="api_endpoint_url must be absolute http/https URL or root-relative path.")
        merged["api_endpoint_url"] = endpoint_text

    if "enabled" in incoming:
        merged["enabled"] = bool(incoming.get("enabled"))
    if "require_plugin_signature" in incoming:
        merged["require_plugin_signature"] = bool(incoming.get("require_plugin_signature"))

    key_id = incoming.get("plugin_key_id")
    if key_id is not None:
        merged["plugin_key_id"] = _norm(key_id)

    if "default_category_id" in incoming:
        merged["default_category_id"] = incoming.get("default_category_id")
    if "default_folder_id" in incoming:
        merged["default_folder_id"] = incoming.get("default_folder_id")
    if "allowed_mime" in incoming:
        merged["allowed_mime"] = [str(item or "").strip().lower() for item in (incoming.get("allowed_mime") or [])]
    if "max_batch_size" in incoming and incoming.get("max_batch_size") is not None:
        merged["max_batch_size"] = int(incoming.get("max_batch_size"))

    plugin_secret = incoming.get("plugin_secret")
    if plugin_secret is not None:
        raw_secret = _norm(plugin_secret)
        if raw_secret:
            merged["plugin_secret_encrypted"] = encrypt_plugin_secret(
                raw_secret,
                secret_key=_runtime_secret_key_or_500(),
            )
        else:
            merged["plugin_secret_encrypted"] = str(before.get("plugin_secret_encrypted") or "")

    if bool(merged.get("require_plugin_signature")):
        if not _norm(merged.get("plugin_key_id")):
            raise HTTPException(status_code=400, detail="plugin_key_id is required when signature is enabled.")
        if not _norm(merged.get("plugin_secret_encrypted")):
            raise HTTPException(status_code=400, detail="plugin secret is required when signature is enabled.")

    saved = set_bim_revit_integration(db, merged)
    masked = _masked_bim_revit_payload(saved)
    _audit_log(
        db,
        actor=current_user,
        action="bim_revit_settings.update",
        target_type="bim_revit_settings",
        target_key="bim_revit.v1",
        before=_masked_bim_revit_payload(before),
        after=masked,
    )
    db.commit()
    return {"ok": True, "settings": masked}


@router.post("/bim-revit/rotate-secret")
def rotate_bim_revit_secret(
    db: Session = Depends(get_db),
    current_user: DbUser = Depends(require_permission("settings:update")),
):
    before = get_bim_revit_integration(db)
    merged = dict(before)

    key_id = _norm(merged.get("plugin_key_id"))
    if not key_id:
        key_id = f"BIM-{datetime.utcnow().strftime('%Y%m%d%H%M%S')}"

    plain_secret = generate_plugin_secret(64)
    merged["plugin_key_id"] = key_id
    merged["plugin_secret_encrypted"] = encrypt_plugin_secret(
        plain_secret,
        secret_key=_runtime_secret_key_or_500(),
    )

    saved = set_bim_revit_integration(db, merged)
    masked = _masked_bim_revit_payload(saved)
    _audit_log(
        db,
        actor=current_user,
        action="bim_revit_settings.rotate_secret",
        target_type="bim_revit_settings",
        target_key="bim_revit.v1",
        before=_masked_bim_revit_payload(before),
        after=masked,
    )
    db.commit()
    return {
        "ok": True,
        "plugin_key_id": key_id,
        "plugin_secret": plain_secret,
        "settings": masked,
    }


@router.get("/site-log-catalogs")
def get_site_log_catalogs(
    db: Session = Depends(get_db),
):
    return {
        "ok": True,
        "catalogs": _load_site_log_catalogs_payload(db),
        "catalog_titles": dict(SITE_LOG_CATALOG_TITLES),
        "projects": [
            {"code": row.code, "name": row.name_e or row.name_p or row.code}
            for row in db.query(Project).filter(Project.is_active == True).order_by(Project.code.asc()).all()
        ],
        "levels": [
            _serialize_level_option(row)
            for row in db.query(Level).order_by(Level.sort_order.asc(), Level.code.asc()).all()
        ],
    }


@router.post("/site-log-catalogs/upsert")
def upsert_site_log_catalog(
    payload: SiteLogCatalogUpsertIn,
    db: Session = Depends(get_db),
    current_user: DbUser = Depends(require_permission("settings:update")),
):
    catalog_type = _normalize_site_log_catalog_type_or_400(payload.catalog_type)
    model = _site_log_catalog_model(catalog_type)
    code = _upper(payload.code)
    label = _norm(payload.label)
    project_code = _upper(payload.project_code)
    floor_code = None
    if not code:
        if catalog_type == "material":
            used_codes = {
                _upper(row.code)
                for row in _site_log_catalog_query(db, catalog_type).all()
                if _upper(row.code)
            }
            code = _next_site_log_bulk_code(db, model, SITE_LOG_BULK_CATALOG_PREFIXES["material"], used_codes)
        else:
            raise HTTPException(status_code=400, detail="code is required")
    if not label:
        raise HTTPException(status_code=400, detail="label is required")
    if catalog_type == "location":
        if not project_code:
            raise HTTPException(status_code=400, detail="project_code is required for location catalog")
        if not db.query(Project).filter(Project.code == project_code, Project.is_active == True).first():
            raise HTTPException(status_code=400, detail="Selected project is not active or does not exist")
        if _site_log_catalog_supports_location_floor(db, catalog_type):
            floor_code = _normalize_location_floor_or_400(db, payload.floor_code)

    material_meta_enabled = _site_log_catalog_supports_material_meta(db, catalog_type)
    row = None
    if payload.id:
        row = _site_log_catalog_query(db, catalog_type).filter(model.id == payload.id).first()
        if not row:
            raise HTTPException(status_code=404, detail="Catalog item not found")

    duplicate_query = _site_log_catalog_query(db, catalog_type).filter(func.upper(model.code) == code)
    if catalog_type == "location":
        duplicate_query = duplicate_query.filter(model.project_code == project_code)
    duplicate = duplicate_query.first()
    if duplicate and (not row or int(duplicate.id) != int(row.id)):
        if catalog_type == "material":
            raise HTTPException(status_code=409, detail=f"کد مصالح {code} قبلاً در فهرست مصالح ثبت شده است.")
        if catalog_type == "location":
            raise HTTPException(status_code=409, detail=f"کد محل {code} برای پروژه {project_code} قبلاً ثبت شده است.")
        raise HTTPException(status_code=409, detail="Catalog code already exists")

    before = _serialize_site_log_catalog_row(row) if row else None
    if not row:
        row = _new_site_log_catalog_row(db, catalog_type, code, project_code=project_code)
        if row is None:
            raise HTTPException(status_code=500, detail="Failed to create catalog item")

    row.code = code
    row.label = label
    if catalog_type == "location":
        row.project_code = project_code
        if _site_log_catalog_supports_location_floor(db, catalog_type):
            row.floor_code = floor_code
    _apply_material_catalog_meta(row, payload, enabled=material_meta_enabled)
    row.sort_order = int(payload.sort_order or 0)
    row.is_active = bool(payload.is_active)

    db.flush()
    after = _serialize_site_log_catalog_row(row)
    _audit_log(
        db,
        actor=current_user,
        action="site_log_catalog.upsert",
        target_type=f"site_log_catalog.{catalog_type}",
        target_key=str(after["id"]),
        before=before,
        after=after,
    )
    db.commit()
    return {
        "ok": True,
        "item": after,
        "catalog_type": catalog_type,
        "catalogs": _load_site_log_catalogs_payload(db),
    }


@router.post("/site-log-catalogs/bulk-upsert")
def bulk_upsert_site_log_catalog(
    payload: SiteLogCatalogBulkUpsertIn,
    db: Session = Depends(get_db),
    current_user: DbUser = Depends(require_permission("settings:update")),
):
    catalog_type = _normalize_site_log_catalog_type_or_400(payload.catalog_type)
    if catalog_type not in SITE_LOG_BULK_CATALOG_PREFIXES and catalog_type != "location":
        raise HTTPException(status_code=400, detail="Bulk add is only supported for material, equipment and location catalogs")

    model = _site_log_catalog_model(catalog_type)
    material_meta_enabled = _site_log_catalog_supports_material_meta(db, catalog_type)
    location_floor_enabled = _site_log_catalog_supports_location_floor(db, catalog_type)
    overwrite_existing = bool(payload.overwrite_existing)
    existing_by_key: dict[Any, Any] = {}
    for row in _site_log_catalog_query(db, catalog_type).all():
        code = _upper(row.code)
        if not code:
            continue
        key = (_upper(getattr(row, "project_code", None)), code) if catalog_type == "location" else code
        existing_by_key[key] = row
    used_codes = {key[1] if isinstance(key, tuple) else key for key in existing_by_key.keys()}
    created: List[Dict[str, Any]] = []
    updated: List[Dict[str, Any]] = []
    skipped: List[Dict[str, Any]] = []
    touched_rows: List[Any] = []
    seen_payload_keys: set[Any] = set()

    for index, item in enumerate(payload.items, start=1):
        label = _norm(item.label)
        if not label:
            skipped.append({"row": index, "reason": "label_required"})
            continue

        project_code = _upper(item.project_code)
        if catalog_type == "location":
            if not project_code:
                skipped.append({"row": index, "reason": "project_required", "message": "کد پروژه برای محل الزامی است."})
                continue
            if not db.query(Project).filter(Project.code == project_code, Project.is_active == True).first():
                skipped.append({"row": index, "project_code": project_code, "reason": "invalid_project", "message": "پروژه فعال پیدا نشد."})
                continue

        code = _upper(item.code)
        if not code and catalog_type == "location":
            skipped.append({"row": index, "project_code": project_code, "label": label, "reason": "code_required", "message": "کد محل الزامی است."})
            continue
        if not code:
            code = _next_site_log_bulk_code(db, model, SITE_LOG_BULK_CATALOG_PREFIXES[catalog_type], used_codes)
        item_key = (project_code, code) if catalog_type == "location" else code
        if item_key in seen_payload_keys:
            skipped.append({"row": index, "code": code, "label": label, "reason": "duplicate_in_payload"})
            continue
        elif len(code) > 32:
            skipped.append({"row": index, "code": code, "label": label, "reason": "code_too_long"})
            continue
        else:
            used_codes.add(code)

        seen_payload_keys.add(item_key)
        row = existing_by_key.get(item_key)
        if row and not overwrite_existing:
            skipped.append({"row": index, "code": code, "label": label, "reason": "duplicate_code"})
            continue

        floor_code = None
        if catalog_type == "location" and location_floor_enabled:
            try:
                floor_code = _normalize_location_floor_or_400(db, item.floor_code)
            except HTTPException as exc:
                skipped.append({"row": index, "code": code, "label": label, "reason": "invalid_floor", "message": exc.detail})
                continue

        before = _serialize_site_log_catalog_row(row) if row else None
        if row is None:
            row = _new_site_log_catalog_row(db, catalog_type, code, project_code=project_code if catalog_type == "location" else None)
            if row is None:
                skipped.append({"row": index, "code": code, "label": label, "reason": "create_failed"})
                continue

        row.code = code
        row.label = label
        if catalog_type == "location":
            row.project_code = project_code
            if location_floor_enabled:
                row.floor_code = floor_code
        _apply_material_catalog_meta(row, item, enabled=material_meta_enabled)
        row.sort_order = int(item.sort_order if item.sort_order is not None else index * 10)
        row.is_active = bool(item.is_active)
        db.flush()

        after = _serialize_site_log_catalog_row(row)
        touched_rows.append(row)
        if before:
            updated.append(after)
        else:
            created.append(after)

    after_items = [_serialize_site_log_catalog_row(row) for row in touched_rows]
    _audit_log(
        db,
        actor=current_user,
        action="site_log_catalog.bulk_upsert",
        target_type=f"site_log_catalog.{catalog_type}",
        target_key=None,
        before=None,
        after={
            "created": created,
            "updated": updated,
            "skipped": skipped,
        },
    )
    db.commit()
    return {
        "ok": True,
        "catalog_type": catalog_type,
        "created": len(created),
        "updated": len(updated),
        "skipped": len(skipped),
        "items": after_items,
        "errors": skipped,
        "catalogs": _load_site_log_catalogs_payload(db),
    }


@router.get("/site-log-catalogs/material/template")
def download_site_log_material_catalog_template(
    _: DbUser = Depends(require_permission("settings:read")),
):
    return Response(
        content=_site_log_material_catalog_template_bytes(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="site_log_material_catalog_template.xlsx"'},
    )


@router.post("/site-log-catalogs/material/import")
async def import_site_log_material_catalog(
    file: UploadFile = File(...),
    overwrite_existing: bool = Form(default=False),
    db: Session = Depends(get_db),
    current_user: DbUser = Depends(require_permission("settings:update")),
):
    catalog_type = "material"
    model = _site_log_catalog_model(catalog_type)
    material_meta_enabled = _site_log_catalog_supports_material_meta(db, catalog_type)
    rows = _parse_site_log_material_catalog_import(await file.read(), str(file.filename or "materials.xlsx"))
    if not rows:
        raise HTTPException(status_code=400, detail="No material rows found in the Excel file")

    existing_by_code = {
        _upper(row.code): row
        for row in _site_log_catalog_query(db, catalog_type).all()
        if _upper(row.code)
    }
    used_codes = set(existing_by_code.keys())
    seen_payload_codes: set[str] = set()
    created: List[Dict[str, Any]] = []
    updated: List[Dict[str, Any]] = []
    skipped: List[Dict[str, Any]] = []
    touched_rows: List[Any] = []

    for index, raw_row in enumerate(rows, start=1):
        row_no = int(raw_row.get("row_no") or index)
        label = _norm(raw_row.get("label"))
        code = _upper(raw_row.get("code"))
        if not label:
            skipped.append({"row_no": row_no, "code": code, "message": "Material description is required."})
            continue
        if not code:
            code = _next_site_log_bulk_code(db, model, SITE_LOG_BULK_CATALOG_PREFIXES[catalog_type], used_codes)
        elif code in seen_payload_codes:
            skipped.append({"row_no": row_no, "code": code, "label": label, "message": "Duplicate material code in Excel file; row skipped."})
            continue
        elif len(code) > 32:
            skipped.append({"row_no": row_no, "code": code, "label": label, "message": "Material code is longer than 32 characters."})
            continue
        else:
            used_codes.add(code)

        seen_payload_codes.add(code)
        row = existing_by_code.get(code)
        if row and not overwrite_existing:
            skipped.append({"row_no": row_no, "code": code, "label": label, "duplicate_id": int(row.id or 0), "message": "Material code already exists; row skipped."})
            continue

        before = _serialize_site_log_catalog_row(row) if row else None
        if row is None:
            row = _new_site_log_catalog_row(db, catalog_type, code)
            if row is None:
                skipped.append({"row_no": row_no, "code": code, "label": label, "message": "Failed to create material row."})
                continue

        row.code = code
        row.label = label
        if material_meta_enabled:
            row.category = _norm(raw_row.get("category")) or None
            row.main_group = _norm(raw_row.get("main_group")) or None
            row.subgroup = _norm(raw_row.get("subgroup")) or None
            row.unit = _norm(raw_row.get("unit")) or None
        row.sort_order = _activity_import_int(raw_row.get("sort_order"), index * 10)
        row.is_active = _activity_import_bool(raw_row.get("is_active"), True)
        db.flush()

        after = _serialize_site_log_catalog_row(row)
        touched_rows.append(row)
        if before:
            updated.append(after)
        else:
            created.append(after)

    _audit_log(
        db,
        actor=current_user,
        action="site_log_catalog.material_import",
        target_type="site_log_catalog.material",
        target_key=None,
        before=None,
        after={"created": created, "updated": updated, "skipped": skipped},
    )
    db.commit()
    return {
        "ok": True,
        "catalog_type": catalog_type,
        "created": len(created),
        "updated": len(updated),
        "skipped": len(skipped),
        "items": [_serialize_site_log_catalog_row(row) for row in touched_rows],
        "errors": skipped,
        "catalogs": _load_site_log_catalogs_payload(db),
    }


@router.get("/site-log-catalogs/location/template")
def download_site_log_location_catalog_template(
    _: DbUser = Depends(require_permission("settings:read")),
):
    return Response(
        content=_site_log_location_catalog_template_bytes(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="site_log_location_catalog_template.xlsx"'},
    )


@router.post("/site-log-catalogs/location/import")
async def import_site_log_location_catalog(
    file: UploadFile = File(...),
    overwrite_existing: bool = Form(default=False),
    db: Session = Depends(get_db),
    current_user: DbUser = Depends(require_permission("settings:update")),
):
    catalog_type = "location"
    location_floor_enabled = _site_log_catalog_supports_location_floor(db, catalog_type)
    rows = _parse_site_log_location_catalog_import(await file.read(), str(file.filename or "locations.xlsx"))
    if not rows:
        raise HTTPException(status_code=400, detail="No location rows found in the Excel file")

    existing_by_key: dict[tuple[str, str], Any] = {}
    for row in _site_log_catalog_query(db, catalog_type).all():
        project_code = _upper(getattr(row, "project_code", None))
        code = _upper(getattr(row, "code", None))
        if project_code and code:
            existing_by_key[(project_code, code)] = row

    errors: List[Dict[str, Any]] = []
    seen_payload_keys: set[tuple[str, str]] = set()
    prepared: List[Dict[str, Any]] = []
    overwrite = bool(overwrite_existing)

    for index, raw_row in enumerate(rows, start=1):
        row_no = int(raw_row.get("row_no") or index)
        project_code = _upper(raw_row.get("project_code"))
        code = _upper(raw_row.get("code"))
        label = _norm(raw_row.get("label"))
        floor_raw = _upper(raw_row.get("floor_code"))

        if not project_code:
            errors.append({"row_no": row_no, "message": "کد پروژه برای محل الزامی است."})
            continue
        if not db.query(Project).filter(Project.code == project_code, Project.is_active == True).first():
            errors.append({"row_no": row_no, "project_code": project_code, "message": "پروژه فعال پیدا نشد."})
            continue
        if not code:
            errors.append({"row_no": row_no, "project_code": project_code, "message": "کد محل الزامی است."})
            continue
        if len(code) > 32:
            errors.append({"row_no": row_no, "project_code": project_code, "code": code, "message": "کد محل نباید بیشتر از 32 کاراکتر باشد."})
            continue
        if not label:
            errors.append({"row_no": row_no, "project_code": project_code, "code": code, "message": "عنوان محل الزامی است."})
            continue

        key = (project_code, code)
        if key in seen_payload_keys:
            errors.append({"row_no": row_no, "project_code": project_code, "code": code, "message": f"کد محل {code} در همین فایل برای پروژه {project_code} تکراری است."})
            continue
        seen_payload_keys.add(key)

        existing = existing_by_key.get(key)
        if existing and not overwrite:
            errors.append({"row_no": row_no, "project_code": project_code, "code": code, "message": f"کد محل {code} برای پروژه {project_code} قبلاً ثبت شده است."})
            continue

        floor_code = None
        if location_floor_enabled:
            try:
                floor_code = _normalize_location_floor_or_400(db, floor_raw)
            except HTTPException as exc:
                errors.append({"row_no": row_no, "project_code": project_code, "code": code, "message": exc.detail})
                continue

        prepared.append(
            {
                "row_no": row_no,
                "project_code": project_code,
                "code": code,
                "label": label,
                "floor_code": floor_code,
                "sort_order": _activity_import_int(raw_row.get("sort_order"), index * 10),
                "is_active": _activity_import_bool(raw_row.get("is_active"), True),
            }
        )

    if errors:
        has_duplicate = any("تکراری" in str(error.get("message") or "") or "قبلاً ثبت" in str(error.get("message") or "") for error in errors)
        raise HTTPException(
            status_code=409 if has_duplicate else 400,
            detail={"message": str(errors[0].get("message") or "Import محل‌ها خطا دارد."), "errors": errors[:50]},
        )

    created: List[Dict[str, Any]] = []
    updated: List[Dict[str, Any]] = []
    touched_rows: List[Any] = []
    for item in prepared:
        key = (str(item["project_code"]), str(item["code"]))
        row = existing_by_key.get(key)
        before = _serialize_site_log_catalog_row(row) if row else None
        if row is None:
            row = _new_site_log_catalog_row(db, catalog_type, str(item["code"]), project_code=str(item["project_code"]))
            if row is None:
                raise HTTPException(status_code=500, detail="Failed to create location row.")
        row.project_code = str(item["project_code"])
        row.code = str(item["code"])
        row.label = str(item["label"])
        if location_floor_enabled:
            row.floor_code = item["floor_code"]
        row.sort_order = int(item["sort_order"] or 0)
        row.is_active = bool(item["is_active"])
        db.flush()

        after = _serialize_site_log_catalog_row(row)
        touched_rows.append(row)
        if before:
            updated.append(after)
        else:
            created.append(after)

    _audit_log(
        db,
        actor=current_user,
        action="site_log_catalog.location_import",
        target_type="site_log_catalog.location",
        target_key=None,
        before=None,
        after={"created": created, "updated": updated},
    )
    db.commit()
    return {
        "ok": True,
        "catalog_type": catalog_type,
        "created": len(created),
        "updated": len(updated),
        "skipped": 0,
        "items": [_serialize_site_log_catalog_row(row) for row in touched_rows],
        "errors": [],
        "catalogs": _load_site_log_catalogs_payload(db),
    }


@router.post("/site-log-catalogs/delete")
def delete_site_log_catalog(
    payload: SiteLogCatalogDeleteIn,
    db: Session = Depends(get_db),
    current_user: DbUser = Depends(require_permission("settings:update")),
):
    catalog_type = _normalize_site_log_catalog_type_or_400(payload.catalog_type)
    model = _site_log_catalog_model(catalog_type)
    row = _site_log_catalog_query(db, catalog_type).filter(model.id == payload.id).first()
    if not row:
        raise HTTPException(status_code=404, detail="Catalog item not found")

    before = _serialize_site_log_catalog_row(row)
    row.is_active = False
    db.flush()
    after = _serialize_site_log_catalog_row(row)
    _audit_log(
        db,
        actor=current_user,
        action="site_log_catalog.delete",
        target_type=f"site_log_catalog.{catalog_type}",
        target_key=str(payload.id),
        before=before,
        after=after,
    )
    db.commit()
    return {
        "ok": True,
        "catalog_type": catalog_type,
        "item": after,
        "catalogs": _load_site_log_catalogs_payload(db),
    }


_PAYMENT_ITEM_IMPORT_HEADER_ALIASES: Dict[str, str] = {
    "itemcode": "item_code",
    "code": "item_code",
    "boqcode": "item_code",
    "boqitemcode": "item_code",
    "کد": "item_code",
    "کدآیتم": "item_code",
    "کدboq": "item_code",
    "title": "title",
    "itemtitle": "title",
    "descriptiontitle": "title",
    "شرح": "title",
    "عنوان": "title",
    "شرحآیتم": "title",
    "description": "description",
    "note": "description",
    "توضیح": "description",
    "توضیحات": "description",
    "unit": "unit",
    "واحد": "unit",
    "contractquantity": "contract_quantity",
    "quantity": "contract_quantity",
    "qty": "contract_quantity",
    "مقدارپیمان": "contract_quantity",
    "مقدار": "contract_quantity",
    "unitrate": "unit_rate",
    "rate": "unit_rate",
    "price": "unit_rate",
    "نرخ": "unit_rate",
    "بهایواحد": "unit_rate",
    "sortorder": "sort_order",
    "order": "sort_order",
    "sort": "sort_order",
    "ترتیب": "sort_order",
    "ردیف": "sort_order",
    "isactive": "is_active",
    "active": "is_active",
    "status": "is_active",
    "وضعیت": "is_active",
    "فعال": "is_active",
}


def _payment_item_header_key(value: Any) -> str:
    raw = _norm(value).lower().replace("ي", "ی").replace("ك", "ک")
    raw = raw.replace("\u200c", "").replace("\u200f", "").replace("\u200e", "")
    return re.sub(r"[\s_\-‐‑‒–—./()]+", "", raw)


def _payment_item_cell_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return _norm(value)


def _payment_item_float(value: Any) -> float | None:
    text = _payment_item_cell_text(value)
    if not text:
        return None
    try:
        return float(text)
    except (TypeError, ValueError):
        return None


def _payment_item_int(value: Any, default: int) -> int:
    text = _payment_item_cell_text(value)
    if not text:
        return default
    try:
        return int(float(text))
    except (TypeError, ValueError):
        return default


def _payment_item_bool(value: Any, default: bool = True) -> bool:
    text = _payment_item_cell_text(value).lower().replace("ي", "ی").replace("ك", "ک")
    compact = re.sub(r"\s+", "", text)
    if not compact:
        return default
    if compact in {"0", "false", "no", "n", "inactive", "disabled", "غیرفعال", "غيرفعال", "نه", "خیر"}:
        return False
    if compact in {"1", "true", "yes", "y", "active", "enabled", "فعال", "بله"}:
        return True
    return default


def _payment_contract_items_query(
    db: Session,
    *,
    project_code: str | None = None,
    organization_id: int | None = None,
    organization_contract_id: int | None = None,
    status: str | None = None,
    search: str | None = None,
):
    query = db.query(PaymentContractItem).options(
        joinedload(PaymentContractItem.organization),
        joinedload(PaymentContractItem.organization_contract),
        selectinload(PaymentContractItem.activity_catalog_rows),
        selectinload(PaymentContractItem.activity_catalog_links),
        selectinload(PaymentContractItem.pms_rules),
    )
    project_value = _upper(project_code)
    if project_value:
        query = query.filter(PaymentContractItem.project_code == project_value)
    if organization_id:
        query = query.filter(PaymentContractItem.organization_id == int(organization_id))
    if organization_contract_id:
        query = query.filter(PaymentContractItem.organization_contract_id == int(organization_contract_id))
    status_filter = _norm(status).lower()
    if status_filter == "active":
        query = query.filter(PaymentContractItem.is_active == True)
    elif status_filter == "inactive":
        query = query.filter(PaymentContractItem.is_active == False)
    text = _norm(search)
    if text:
        like = f"%{text}%"
        query = query.outerjoin(Organization, PaymentContractItem.organization_id == Organization.id).outerjoin(
            OrganizationContract,
            PaymentContractItem.organization_contract_id == OrganizationContract.id,
        ).filter(
            or_(
                PaymentContractItem.project_code.ilike(like),
                PaymentContractItem.item_code.ilike(like),
                PaymentContractItem.title.ilike(like),
                PaymentContractItem.description.ilike(like),
                PaymentContractItem.unit.ilike(like),
                Organization.name.ilike(like),
                OrganizationContract.contract_number.ilike(like),
                OrganizationContract.subject.ilike(like),
            )
        )
    return query.order_by(
        PaymentContractItem.project_code.asc(),
        PaymentContractItem.sort_order.asc(),
        PaymentContractItem.item_code.asc(),
        PaymentContractItem.id.asc(),
    )


def _payment_item_duplicate(
    db: Session,
    *,
    project_code: str,
    organization_contract_id: int | None,
    item_code: str,
    exclude_id: int | None = None,
) -> PaymentContractItem | None:
    query = db.query(PaymentContractItem).filter(
        PaymentContractItem.project_code == _upper(project_code),
        func.upper(PaymentContractItem.item_code) == _upper(item_code),
    )
    if organization_contract_id:
        query = query.filter(PaymentContractItem.organization_contract_id == int(organization_contract_id))
    else:
        query = query.filter(PaymentContractItem.organization_contract_id.is_(None))
    if exclude_id:
        query = query.filter(PaymentContractItem.id != int(exclude_id))
    return query.first()


def _payment_contract_items_payload(
    db: Session,
    *,
    project_code: str | None = None,
    organization_id: int | None = None,
    organization_contract_id: int | None = None,
    status: str | None = None,
    search: str | None = None,
    page: int | None = None,
    page_size: int | None = None,
) -> Dict[str, Any]:
    query = _payment_contract_items_query(
        db,
        project_code=project_code,
        organization_id=organization_id,
        organization_contract_id=organization_contract_id,
        status=status,
        search=search,
    )
    total = int(query.order_by(None).with_entities(func.count(PaymentContractItem.id)).scalar() or 0)
    safe_page_size = max(1, min(1000, int(page_size or 100)))
    safe_page = max(1, int(page or 1))
    pages = max(1, (total + safe_page_size - 1) // safe_page_size)
    safe_page = min(safe_page, pages)
    rows = query.offset((safe_page - 1) * safe_page_size).limit(safe_page_size).all()
    active = int(
        query
        .filter(PaymentContractItem.is_active == True)
        .order_by(None)
        .with_entities(func.count(PaymentContractItem.id))
        .scalar()
        or 0
    )
    total_contract_amount: float | None = None
    if _upper(project_code):
        total_contract_amount = float(
            query.order_by(None)
            .with_entities(
                func.coalesce(
                    func.sum(
                        func.coalesce(PaymentContractItem.contract_quantity, 0)
                        * func.coalesce(PaymentContractItem.unit_rate, 0)
                    ),
                    0,
                )
            )
            .scalar()
            or 0
        )
    return {
        "items": [_serialize_payment_contract_item(row) for row in rows],
        "summary": {
            "total": total,
            "active": active,
            "inactive": max(0, total - active),
            "total_contract_amount": total_contract_amount,
        },
        "pagination": {
            "page": safe_page,
            "page_size": safe_page_size,
            "total": total,
            "pages": pages,
            "has_prev": safe_page > 1,
            "has_next": safe_page < pages,
        },
        "projects": [
            {"code": row.code, "name": row.name_e or row.name_p or row.code}
            for row in db.query(Project).filter(Project.is_active == True).order_by(Project.code.asc()).all()
        ],
        "organizations": [
            {
                "id": row.id,
                "name": row.name,
                "org_type": row.org_type,
                "contracts": [
                    {
                        "id": contract.id,
                        "contract_number": contract.contract_number,
                        "subject": contract.subject,
                        "sort_order": contract.sort_order,
                    }
                    for contract in sorted(list(row.contracts or []), key=lambda item: (int(item.sort_order or 0), int(item.id or 0)))
                ],
            }
            for row in db.query(Organization)
            .options(selectinload(Organization.contracts))
            .filter(Organization.is_active == True)
            .order_by(Organization.name.asc())
            .all()
        ],
    }


def _payment_contract_items_workbook_bytes(rows: List[Dict[str, Any]] | None = None) -> bytes:
    try:
        from openpyxl import Workbook
    except ImportError as exc:  # pragma: no cover - dependency is expected in the app image
        raise HTTPException(status_code=500, detail="Excel writer dependency is not installed") from exc
    wb = Workbook()
    ws = wb.active
    ws.title = "Payment BOQ"
    headers = [
        "item_code",
        "title",
        "unit",
        "contract_quantity",
        "unit_rate",
        "sort_order",
        "is_active",
        "description",
    ]
    ws.append(headers)
    for row in rows or []:
        ws.append(
            [
                row.get("item_code") or "",
                row.get("title") or "",
                row.get("unit") or "",
                row.get("contract_quantity") if row.get("contract_quantity") is not None else "",
                row.get("unit_rate") if row.get("unit_rate") is not None else "",
                row.get("sort_order") if row.get("sort_order") is not None else "",
                "1" if row.get("is_active", True) else "0",
                row.get("description") or "",
            ]
        )
    stream = io.BytesIO()
    wb.save(stream)
    return stream.getvalue()


def _payment_contract_items_export_workbook_bytes(rows: List[PaymentContractItem]) -> bytes:
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Font
    except ImportError as exc:  # pragma: no cover - dependency is expected in the app image
        raise HTTPException(status_code=500, detail="Excel writer dependency is not installed") from exc
    wb = Workbook()
    ws = wb.active
    ws.title = "BOQ Export"
    ws.sheet_view.rightToLeft = True
    headers = [
        "ردیف فهرست بها",
        "شرح ردیف",
        "مقدار",
        "واحد",
        "بهای واحد برآورد",
        "کد سازمان",
    ]
    ws.append(headers)
    for row in rows or []:
        organization = getattr(row, "organization", None)
        ws.append(
            [
                _upper(getattr(row, "item_code", None)),
                _norm(getattr(row, "title", None)),
                float(row.contract_quantity) if row.contract_quantity is not None else None,
                _norm(getattr(row, "unit", None)),
                float(row.unit_rate) if row.unit_rate is not None else None,
                _norm(getattr(organization, "code", None)),
            ]
        )
    widths = {
        "A": 22,
        "B": 72,
        "C": 14,
        "D": 14,
        "E": 20,
        "F": 16,
    }
    for column, width in widths.items():
        ws.column_dimensions[column].width = width
    for cell in ws[1]:
        cell.font = Font(bold=True)
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    for worksheet_row in ws.iter_rows(min_row=2):
        for cell in worksheet_row:
            cell.alignment = Alignment(horizontal="right", vertical="center", wrap_text=True)
    stream = io.BytesIO()
    wb.save(stream)
    return stream.getvalue()


def _parse_payment_contract_items_import(content: bytes, filename: str) -> List[Dict[str, Any]]:
    if not content:
        raise HTTPException(status_code=400, detail="Import file is empty")
    if not _norm(filename).lower().endswith(".xlsx"):
        raise HTTPException(status_code=400, detail="Only .xlsx files are supported for payment BOQ import")
    try:
        from openpyxl import load_workbook
    except ImportError as exc:  # pragma: no cover - dependency is expected in the app image
        raise HTTPException(status_code=500, detail="Excel parser dependency is not installed") from exc
    wb = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    ws = wb.active
    rows = list(ws.iter_rows(values_only=True))
    if not rows:
        return []
    header_map: Dict[int, str] = {}
    for index, cell in enumerate(rows[0]):
        key = _PAYMENT_ITEM_IMPORT_HEADER_ALIASES.get(_payment_item_header_key(cell))
        if key:
            header_map[index] = key
    if not header_map:
        raise HTTPException(status_code=400, detail="No recognized payment BOQ columns found")
    parsed: List[Dict[str, Any]] = []
    for row_no, row in enumerate(rows[1:], start=2):
        item: Dict[str, Any] = {"row_no": row_no}
        for index, key in header_map.items():
            value = row[index] if index < len(row) else None
            if key in {"contract_quantity", "unit_rate"}:
                item[key] = _payment_item_float(value)
            elif key == "sort_order":
                item[key] = _payment_item_int(value, 0)
            elif key == "is_active":
                item[key] = _payment_item_bool(value, True)
            else:
                item[key] = _payment_item_cell_text(value)
        if any(_norm(value) for key, value in item.items() if key != "row_no"):
            parsed.append(item)
    return parsed


@router.get("/payment-contract-items")
def list_payment_contract_items(
    project_code: Optional[str] = Query(default=None),
    organization_id: Optional[int] = Query(default=None, ge=1),
    organization_contract_id: Optional[int] = Query(default=None, ge=1),
    status: Optional[str] = Query(default=None),
    search: Optional[str] = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=100, ge=1, le=1000),
    db: Session = Depends(get_db),
    _: DbUser = Depends(require_permission("settings:read")),
):
    project_value = _check_optional_project_or_404(db, project_code)
    organization_value = _check_optional_organization_or_404(db, organization_id)
    contract = None
    if organization_contract_id:
        contract = (
            db.query(OrganizationContract)
            .filter(OrganizationContract.id == int(organization_contract_id))
            .first()
        )
        if not contract:
            raise HTTPException(status_code=404, detail="Organization contract not found")
        if organization_value and int(contract.organization_id or 0) != int(organization_value):
            raise HTTPException(status_code=400, detail="Selected contract does not belong to the selected organization.")
        if organization_value is None:
            organization_value = int(contract.organization_id or 0) or None
    return {
        "ok": True,
        **_payment_contract_items_payload(
            db,
            project_code=project_value,
            organization_id=organization_value,
            organization_contract_id=int(contract.id) if contract else None,
            status=status,
            search=search,
            page=page,
            page_size=page_size,
        ),
    }


@router.post("/payment-contract-items/upsert")
def upsert_payment_contract_item(
    payload: PaymentContractItemUpsertIn,
    db: Session = Depends(get_db),
    current_user: DbUser = Depends(require_permission("settings:update")),
):
    project_value, organization_value, contract = _resolve_payment_contract_item_scope(
        db,
        project_code=payload.project_code,
        organization_id=payload.organization_id,
        organization_contract_id=payload.organization_contract_id,
    )
    item_code = _upper(payload.item_code)
    title = _norm(payload.title)
    if not item_code:
        raise HTTPException(status_code=400, detail="item_code is required")
    if not title:
        raise HTTPException(status_code=400, detail="title is required")

    row = None
    if payload.id:
        row = db.query(PaymentContractItem).filter(PaymentContractItem.id == int(payload.id)).first()
        if not row:
            raise HTTPException(status_code=404, detail="Payment contract item not found")
    contract_id = int(contract.id) if contract else None
    duplicate = _payment_item_duplicate(
        db,
        project_code=project_value,
        organization_contract_id=contract_id,
        item_code=item_code,
        exclude_id=int(row.id) if row else None,
    )
    if duplicate:
        raise HTTPException(status_code=409, detail=f"Duplicate payment BOQ item code in this scope: {item_code}")

    before = _serialize_payment_contract_item(_load_payment_contract_item_or_404(db, int(row.id))) if row else None
    if not row:
        row = PaymentContractItem(project_code=project_value, item_code=item_code, created_at=datetime.utcnow())
        db.add(row)
    now = datetime.utcnow()
    row.project_code = project_value
    row.organization_id = organization_value
    row.organization_contract_id = contract_id
    row.item_code = item_code
    row.title = title
    row.description = _norm(payload.description) or None
    row.unit = _norm(payload.unit) or None
    row.contract_quantity = float(payload.contract_quantity) if payload.contract_quantity is not None else None
    row.unit_rate = float(payload.unit_rate) if payload.unit_rate is not None else None
    row.sort_order = int(payload.sort_order or 0)
    row.is_active = bool(payload.is_active)
    row.updated_at = now
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail=f"Duplicate payment BOQ item code in this scope: {item_code}") from exc
    after = _serialize_payment_contract_item(_load_payment_contract_item_or_404(db, int(row.id)))
    _audit_log(
        db,
        actor=current_user,
        action="payment_contract_item.upsert",
        target_type="payment_contract_item",
        target_key=str(after["id"]),
        before=before,
        after=after,
    )
    db.commit()
    return {
        "ok": True,
        "item": after,
        **_payment_contract_items_payload(
            db,
            project_code=project_value,
            organization_id=organization_value,
            organization_contract_id=contract_id,
        ),
    }


@router.post("/payment-contract-items/delete")
def delete_payment_contract_item(
    payload: PaymentContractItemDeleteIn,
    db: Session = Depends(get_db),
    current_user: DbUser = Depends(require_permission("settings:update")),
):
    row = _load_payment_contract_item_or_404(db, int(payload.id))
    before = _serialize_payment_contract_item(row)
    row.is_active = False
    row.updated_at = datetime.utcnow()
    db.flush()
    after = _serialize_payment_contract_item(_load_payment_contract_item_or_404(db, int(payload.id)))
    _audit_log(
        db,
        actor=current_user,
        action="payment_contract_item.delete",
        target_type="payment_contract_item",
        target_key=str(payload.id),
        before=before,
        after=after,
    )
    db.commit()
    return {"ok": True, "item": after}


@router.get("/payment-contract-items/{item_id}/pms-options")
def payment_contract_item_pms_options(
    item_id: int,
    db: Session = Depends(get_db),
    _: DbUser = Depends(require_permission("settings:read")),
):
    item = _load_payment_contract_item_or_404(db, int(item_id))
    return _payment_boq_pms_options_payload(db, item)


@router.post("/payment-contract-items/{item_id}/pms-rules")
def save_payment_contract_item_pms_rules(
    item_id: int,
    payload: PaymentContractItemPmsRulesIn,
    db: Session = Depends(get_db),
    current_user: DbUser = Depends(require_permission("settings:update")),
):
    item = _load_payment_contract_item_or_404(db, int(item_id))
    before = _payment_boq_pms_options_payload(db, item)
    available: Dict[tuple[int, str], Dict[str, Any]] = {}
    for template in before.get("templates") or []:
        template_id = int(template.get("pms_template_id") or 0)
        if template_id <= 0:
            continue
        for step in template.get("steps") or []:
            step_code = _upper(step.get("step_code"))
            if not step_code:
                continue
            available[(template_id, step_code)] = {
                "pms_template_id": template_id,
                "pms_template_code": _upper(template.get("pms_template_code")),
                "pms_template_title": _norm(template.get("pms_template_title")) or None,
                "pms_template_version": int(template.get("pms_template_version") or 0) or None,
                "unlock_step_code": step_code,
                "unlock_step_title": _norm(step.get("step_title")) or None,
                "unlock_step_sort_order": int(step.get("sort_order") or 0),
            }

    desired: Dict[tuple[int, str], Dict[str, Any]] = {}
    for raw_rule in payload.rules or []:
        template_id = int(raw_rule.pms_template_id or 0)
        step_code = _upper(raw_rule.unlock_step_code)
        key = (template_id, step_code)
        option = available.get(key)
        if not option:
            raise HTTPException(
                status_code=400,
                detail=f"PMS unlock step is not available for this BOQ item: template={template_id}, step={step_code}",
            )
        desired[key] = option

    now = datetime.utcnow()
    existing = (
        db.query(PaymentContractItemPmsRule)
        .filter(PaymentContractItemPmsRule.payment_contract_item_id == int(item.id or 0))
        .order_by(PaymentContractItemPmsRule.id.asc())
        .all()
    )
    existing_by_key: Dict[tuple[int, str], PaymentContractItemPmsRule] = {}
    for rule in existing:
        key = (int(rule.pms_template_id or 0), _upper(rule.unlock_step_code))
        existing_by_key[key] = rule
        if key not in desired and bool(rule.is_active):
            rule.is_active = False
            rule.updated_at = now
            rule.updated_by_user_id = current_user.id

    for key, option in desired.items():
        rule = existing_by_key.get(key)
        if rule is None:
            rule = PaymentContractItemPmsRule(
                payment_contract_item_id=int(item.id or 0),
                created_at=now,
                created_by_user_id=current_user.id,
            )
            db.add(rule)
        rule.pms_template_id = option["pms_template_id"]
        rule.pms_template_code = option["pms_template_code"]
        rule.pms_template_title = option["pms_template_title"]
        rule.pms_template_version = option["pms_template_version"]
        rule.unlock_step_code = option["unlock_step_code"]
        rule.unlock_step_title = option["unlock_step_title"]
        rule.unlock_step_sort_order = option["unlock_step_sort_order"]
        rule.is_active = True
        rule.updated_at = now
        rule.updated_by_user_id = current_user.id

    db.flush()
    db.expire(item, ["pms_rules"])
    after = _payment_boq_pms_options_payload(db, _load_payment_contract_item_or_404(db, int(item.id or 0)))
    _audit_log(
        db,
        actor=current_user,
        action="payment_contract_item.pms_rules.save",
        target_type="payment_contract_item",
        target_key=str(item.id),
        before=before,
        after=after,
    )
    db.commit()
    return after


@router.get("/payment-contract-items/template")
def download_payment_contract_items_template(
    _: DbUser = Depends(require_permission("settings:read")),
):
    return Response(
        content=_payment_contract_items_workbook_bytes(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="payment_contract_items_template.xlsx"'},
    )


@router.get("/payment-contract-items/export")
def export_payment_contract_items(
    project_code: Optional[str] = Query(default=None),
    organization_id: Optional[int] = Query(default=None, ge=1),
    organization_contract_id: Optional[int] = Query(default=None, ge=1),
    status: Optional[str] = Query(default=None),
    search: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    _: DbUser = Depends(require_permission("settings:read")),
):
    project_value = _check_optional_project_or_404(db, project_code)
    organization_value = _check_optional_organization_or_404(db, organization_id)
    contract_id = None
    if organization_contract_id:
        contract = db.query(OrganizationContract).filter(OrganizationContract.id == int(organization_contract_id)).first()
        if not contract:
            raise HTTPException(status_code=404, detail="Organization contract not found")
        if organization_value and int(contract.organization_id or 0) != int(organization_value):
            raise HTTPException(status_code=400, detail="Selected contract does not belong to the selected organization.")
        contract_id = int(contract.id)
        if organization_value is None:
            organization_value = int(contract.organization_id or 0) or None
    rows = (
        _payment_contract_items_query(
            db,
            project_code=project_value,
            organization_id=organization_value,
            organization_contract_id=contract_id,
            status=status,
            search=search,
        )
        .limit(1000)
        .all()
    )
    return Response(
        content=_payment_contract_items_export_workbook_bytes(rows),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="payment_contract_items.xlsx"'},
    )


@router.post("/payment-contract-items/import")
async def import_payment_contract_items(
    project_code: str = Form(...),
    organization_id: Optional[int] = Form(default=None),
    organization_contract_id: Optional[int] = Form(default=None),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: DbUser = Depends(require_permission("settings:update")),
):
    if not organization_id or not organization_contract_id:
        raise HTTPException(
            status_code=400,
            detail="project_code, organization_id and organization_contract_id are required for payment BOQ import.",
        )
    project_value, organization_value, contract = _resolve_payment_contract_item_scope(
        db,
        project_code=project_code,
        organization_id=organization_id,
        organization_contract_id=organization_contract_id,
    )
    contract_id = int(contract.id) if contract else None
    rows = _parse_payment_contract_items_import(await file.read(), str(file.filename or "payment_contract_items.xlsx"))
    created = 0
    updated = 0
    skipped = 0
    errors: List[Dict[str, Any]] = []
    imported_ids: List[int] = []
    seen_codes: set[str] = set()
    existing_query = db.query(PaymentContractItem).filter(PaymentContractItem.project_code == project_value)
    if contract_id:
        existing_query = existing_query.filter(PaymentContractItem.organization_contract_id == contract_id)
    else:
        existing_query = existing_query.filter(PaymentContractItem.organization_contract_id.is_(None))
    existing = {
        _upper(item.item_code): item
        for item in existing_query.all()
    }
    for index, raw in enumerate(rows, start=1):
        row_no = int(raw.get("row_no") or index)
        item_code = _upper(raw.get("item_code"))
        title = _norm(raw.get("title"))
        if not item_code or not title:
            skipped += 1
            errors.append({"row_no": row_no, "item_code": item_code, "message": "item_code and title are required"})
            continue
        if item_code in seen_codes:
            skipped += 1
            errors.append({"row_no": row_no, "item_code": item_code, "message": "Duplicate item_code in Excel file"})
            continue
        seen_codes.add(item_code)
        row = existing.get(item_code)
        if row is None:
            row = PaymentContractItem(project_code=project_value, item_code=item_code, created_at=datetime.utcnow())
            db.add(row)
            created += 1
        else:
            updated += 1
        row.project_code = project_value
        row.organization_id = organization_value
        row.organization_contract_id = contract_id
        row.item_code = item_code
        row.title = title
        row.description = _norm(raw.get("description")) or None
        row.unit = _norm(raw.get("unit")) or None
        row.contract_quantity = _payment_item_float(raw.get("contract_quantity"))
        row.unit_rate = _payment_item_float(raw.get("unit_rate"))
        row.sort_order = _payment_item_int(raw.get("sort_order"), index * 10)
        row.is_active = _payment_item_bool(raw.get("is_active"), True)
        row.updated_at = datetime.utcnow()
        db.flush()
        imported_ids.append(int(row.id or 0))
    _audit_log(
        db,
        actor=current_user,
        action="payment_contract_item.import",
        target_type="payment_contract_item",
        target_key=f"{project_value}:{contract_id or 'project'}",
        before=None,
        after={"created": created, "updated": updated, "skipped": skipped, "errors": errors[:20], "ids": imported_ids[:100]},
    )
    db.commit()
    return {
        "ok": True,
        "created": created,
        "updated": updated,
        "skipped": skipped,
        "errors": errors,
        **_payment_contract_items_payload(
            db,
            project_code=project_value,
            organization_id=organization_value,
            organization_contract_id=contract_id,
        ),
    }


@router.get("/site-log-activity-catalog")
def get_site_log_activity_catalog(
    project_code: Optional[str] = Query(default=None),
    organization_id: Optional[int] = Query(default=None, ge=1),
    organization_contract_id: Optional[int] = Query(default=None, ge=1),
    pms_status: Optional[str] = Query(default=None),
    pms_template_id: Optional[int] = Query(default=None, ge=1),
    boq_status: Optional[str] = Query(default=None),
    default_unit: Optional[str] = Query(default=None),
    default_location: Optional[str] = Query(default=None),
    direction_location: Optional[str] = Query(default=None),
    floor: Optional[str] = Query(default=None),
    reference_search: Optional[str] = Query(default=None),
    work_package: Optional[str] = Query(default=None),
    search: Optional[str] = Query(default=None),
    status: Optional[str] = Query(default=None),
    page: Optional[int] = Query(default=None, ge=1),
    page_size: Optional[int] = Query(default=None, ge=1, le=500),
    sort_by: Optional[str] = Query(default=None),
    sort_dir: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
):
    project_value, organization_value, contract = _resolve_activity_catalog_filter_scope(
        db,
        project_code,
        organization_id,
        organization_contract_id,
    )
    return {
        "ok": True,
        **_load_site_log_activity_catalog_payload(
            db,
            project_code=project_value,
            organization_id=organization_value,
            organization_contract_id=int(contract.id) if contract else None,
            pms_status=pms_status,
            pms_template_id=pms_template_id,
            boq_status=boq_status,
            default_unit=default_unit,
            default_location=default_location,
            direction_location=direction_location,
            floor=floor,
            reference_search=reference_search,
            work_package=work_package,
            search=search,
            status=status,
            page=page,
            page_size=page_size,
            sort_by=sort_by,
            sort_dir=sort_dir,
        ),
    }


@router.get("/site-log-activity-catalog/ids")
def get_site_log_activity_catalog_ids(
    project_code: Optional[str] = Query(default=None),
    organization_id: Optional[int] = Query(default=None, ge=1),
    organization_contract_id: Optional[int] = Query(default=None, ge=1),
    pms_status: Optional[str] = Query(default=None),
    pms_template_id: Optional[int] = Query(default=None, ge=1),
    boq_status: Optional[str] = Query(default=None),
    default_unit: Optional[str] = Query(default=None),
    default_location: Optional[str] = Query(default=None),
    direction_location: Optional[str] = Query(default=None),
    floor: Optional[str] = Query(default=None),
    reference_search: Optional[str] = Query(default=None),
    work_package: Optional[str] = Query(default=None),
    search: Optional[str] = Query(default=None),
    status: Optional[str] = Query(default=None),
    sort_by: Optional[str] = Query(default=None),
    sort_dir: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
):
    project_value, organization_value, contract = _resolve_activity_catalog_filter_scope(
        db,
        project_code,
        organization_id,
        organization_contract_id,
    )
    ids = activity_catalog_service.load_activity_catalog_ids(
        db,
        activity_catalog_service.ActivityCatalogFilters(
            project_code=project_value,
            organization_id=organization_value,
            organization_contract_id=int(contract.id) if contract else None,
            pms_status=pms_status,
            pms_template_id=pms_template_id,
            boq_status=boq_status,
            default_unit=default_unit,
            default_location=default_location,
            direction_location=direction_location,
            floor=floor,
            reference_search=reference_search,
            work_package=work_package,
            search=search,
            status=status,
            sort_by=sort_by,
            sort_dir=sort_dir,
        ),
    )
    return {"ok": True, "ids": ids, "total": len(ids)}


@router.post("/site-log-activity-catalog/upsert")
def upsert_site_log_activity_catalog(
    payload: SiteLogActivityCatalogUpsertIn,
    db: Session = Depends(get_db),
    current_user: DbUser = Depends(require_permission("settings:update")),
):
    project_value = _check_optional_project_or_404(db, payload.project_code)
    if not project_value:
        raise HTTPException(status_code=400, detail="project_code is required")
    organization_value = _check_optional_organization_or_404(db, payload.organization_id)
    contract = None
    if payload.organization_contract_id:
        contract = (
            db.query(OrganizationContract)
            .options(joinedload(OrganizationContract.block))
            .filter(OrganizationContract.id == int(payload.organization_contract_id))
            .first()
        )
        if not contract:
            raise HTTPException(status_code=404, detail="Organization contract not found")
        if organization_value and int(contract.organization_id or 0) != int(organization_value):
            raise HTTPException(status_code=400, detail="Selected contract does not belong to the selected organization.")
        if organization_value is None:
            organization_value = int(contract.organization_id or 0) or None
    payment_item, organization_value, contract = _resolve_activity_payment_contract_item(
        db,
        payment_contract_item_id=payload.payment_contract_item_id,
        project_code=project_value,
        organization_id=organization_value,
        contract=contract,
    )

    activity_code = _upper(payload.activity_code)
    activity_title = _norm(payload.activity_title)
    if not activity_code:
        raise HTTPException(status_code=400, detail="activity_code is required")
    if not activity_title:
        raise HTTPException(status_code=400, detail="activity_title is required")

    row = None
    if payload.id:
        row = db.query(SiteLogActivityCatalog).filter(SiteLogActivityCatalog.id == int(payload.id)).first()
        if not row:
            raise HTTPException(status_code=404, detail="Activity catalog item not found")

    duplicates = _find_activity_catalog_duplicates(
        db,
        project_code=project_value,
        activity_code=activity_code,
        exclude_id=int(row.id) if row else None,
    )
    if duplicates:
        raise HTTPException(
            status_code=409,
            detail=_activity_duplicate_message(
                project_code=project_value,
                activity_code=activity_code,
                duplicates=duplicates,
            ),
        )

    before = _serialize_site_log_activity_catalog_row(_load_site_log_activity_catalog_row_or_404(db, int(row.id))) if row else None
    if not row:
        row = SiteLogActivityCatalog(project_code=project_value, activity_code=activity_code)
        db.add(row)

    row.project_code = project_value
    row.organization_id = organization_value
    row.organization_contract_id = int(contract.id) if contract else None
    row.payment_contract_item_id = int(payment_item.id) if payment_item else None
    row.activity_code = activity_code
    row.activity_title = activity_title
    row.activity_type = _norm(payload.activity_type) or None
    row.activity_type_code = _norm(payload.activity_type_code) or None
    row.floor = _norm(payload.floor) or None
    row.wbs_code = _norm(payload.wbs_code) or None
    row.work_package = _norm(payload.work_package) or None
    row.default_quantity = float(payload.default_quantity) if payload.default_quantity is not None else None
    row.default_location = _norm(payload.default_location) or None
    row.direction_location = _norm(payload.direction_location) or None
    row.default_unit = _norm(payload.default_unit) or None
    row.sort_order = int(payload.sort_order or 0)
    row.is_active = bool(payload.is_active)

    try:
        db.flush()
        _apply_activity_payment_item_form_value(db, row, payment_item)
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        duplicates = _find_activity_catalog_duplicates(
            db,
            project_code=project_value,
            activity_code=activity_code,
            exclude_id=int(payload.id or 0) or None,
        )
        raise HTTPException(
            status_code=409,
            detail=_activity_duplicate_message(
                project_code=project_value,
                activity_code=activity_code,
                duplicates=duplicates,
            ),
        ) from exc
    after_row = _load_site_log_activity_catalog_row_or_404(db, int(row.id))
    after = _serialize_site_log_activity_catalog_row(after_row)
    _audit_log(
        db,
        actor=current_user,
        action="site_log_activity_catalog.upsert",
        target_type="site_log_activity_catalog",
        target_key=str(after["id"]),
        before=before,
        after=after,
    )
    db.commit()
    return {
        "ok": True,
        "item": after,
        **_load_site_log_activity_catalog_payload(
            db,
            project_code=project_value,
            organization_id=organization_value,
            organization_contract_id=int(contract.id) if contract else None,
        ),
    }


@router.post("/site-log-activity-catalog/bulk-update")
def bulk_update_site_log_activity_catalog(
    payload: SiteLogActivityCatalogBulkUpdateIn,
    db: Session = Depends(get_db),
    current_user: DbUser = Depends(require_permission("settings:update")),
):
    raw_field_set = payload.model_fields_set if hasattr(payload, "model_fields_set") else getattr(payload, "__fields_set__", set())
    field_set = set(raw_field_set or set())
    update_reference = "organization_id" in field_set or "organization_contract_id" in field_set
    update_work_package = "work_package" in field_set
    update_payment_item = "payment_contract_item_id" in field_set or "payment_contract_item_ids" in field_set
    if not update_reference and not update_work_package and not update_payment_item:
        raise HTTPException(status_code=400, detail="No bulk update fields were provided")

    activity_ids = sorted({int(item_id) for item_id in payload.activity_ids if int(item_id or 0) > 0})
    if not activity_ids:
        raise HTTPException(status_code=400, detail="activity_ids is required")

    rows = (
        db.query(SiteLogActivityCatalog)
        .options(
            joinedload(SiteLogActivityCatalog.project),
            joinedload(SiteLogActivityCatalog.organization),
            joinedload(SiteLogActivityCatalog.organization_contract).joinedload(OrganizationContract.block),
            joinedload(SiteLogActivityCatalog.payment_contract_item),
            selectinload(SiteLogActivityCatalog.payment_item_links).joinedload(
                SiteLogActivityPaymentItem.payment_contract_item
            ),
            joinedload(SiteLogActivityCatalog.pms_mapping).joinedload(SiteLogActivityPmsMapping.template),
            joinedload(SiteLogActivityCatalog.pms_mapping).selectinload(SiteLogActivityPmsMapping.steps),
        )
        .filter(SiteLogActivityCatalog.id.in_(activity_ids))
        .order_by(SiteLogActivityCatalog.id.asc())
        .all()
    )
    found_ids = {int(row.id or 0) for row in rows}
    missing_ids = [item_id for item_id in activity_ids if item_id not in found_ids]
    if missing_ids:
        raise HTTPException(status_code=404, detail=f"Activity catalog items not found: {missing_ids[:10]}")

    target_organization_id: int | None = None
    target_contract: OrganizationContract | None = None
    if update_reference:
        if "organization_id" in field_set:
            target_organization_id = _check_optional_organization_or_404(db, payload.organization_id)
        if "organization_contract_id" in field_set and payload.organization_contract_id:
            target_contract = (
                db.query(OrganizationContract)
                .options(joinedload(OrganizationContract.block))
                .filter(OrganizationContract.id == int(payload.organization_contract_id))
                .first()
            )
            if not target_contract:
                raise HTTPException(status_code=404, detail="Organization contract not found")
            if target_organization_id and int(target_contract.organization_id or 0) != int(target_organization_id):
                raise HTTPException(status_code=400, detail="Selected contract does not belong to the selected organization.")
            target_organization_id = int(target_contract.organization_id or 0) or None
    target_payment_items: list[PaymentContractItem] = []
    if update_payment_item:
        if "payment_contract_item_ids" in field_set:
            payment_item_ids = sorted(
                {int(item_id) for item_id in (payload.payment_contract_item_ids or []) if int(item_id or 0) > 0}
            )
        elif payload.payment_contract_item_id:
            payment_item_ids = [int(payload.payment_contract_item_id)]
        else:
            payment_item_ids = []
        target_payment_items = [_load_payment_contract_item_or_404(db, item_id) for item_id in payment_item_ids]

    before = [_serialize_site_log_activity_catalog_row(row) for row in rows]
    for row in rows:
        if update_reference:
            if "organization_id" in field_set:
                row.organization_id = target_organization_id
                if "organization_contract_id" not in field_set:
                    row.organization_contract_id = None
            if "organization_contract_id" in field_set:
                row.organization_contract_id = int(target_contract.id) if target_contract else None
                if target_contract:
                    row.organization_id = int(target_contract.organization_id or 0) or None
                elif "organization_id" in field_set:
                    row.organization_id = target_organization_id
        if update_payment_item:
            if not target_payment_items:
                _clear_activity_payment_item_links(db, row)
            else:
                row_contract = target_contract if "organization_contract_id" in field_set else getattr(row, "organization_contract", None)
                row_organization_id = int(row.organization_id or 0) or None
                for target_payment_item in target_payment_items:
                    payment_item, row_organization_id, row_contract = _resolve_activity_payment_contract_item(
                        db,
                        payment_contract_item_id=int(target_payment_item.id),
                        project_code=str(row.project_code or ""),
                        organization_id=row_organization_id,
                        contract=row_contract,
                    )
                    row.organization_id = row_organization_id
                    if row_contract:
                        row.organization_contract_id = int(row_contract.id)
                    if payment_item:
                        _ensure_activity_payment_item_link(db, row, payment_item)
        if update_work_package:
            row.work_package = _norm(payload.work_package) or None

    db.flush()
    reloaded = (
        db.query(SiteLogActivityCatalog)
        .options(
            joinedload(SiteLogActivityCatalog.project),
            joinedload(SiteLogActivityCatalog.organization),
            joinedload(SiteLogActivityCatalog.organization_contract).joinedload(OrganizationContract.block),
            joinedload(SiteLogActivityCatalog.payment_contract_item),
            selectinload(SiteLogActivityCatalog.payment_item_links).joinedload(
                SiteLogActivityPaymentItem.payment_contract_item
            ),
            joinedload(SiteLogActivityCatalog.pms_mapping).joinedload(SiteLogActivityPmsMapping.template),
            joinedload(SiteLogActivityCatalog.pms_mapping).selectinload(SiteLogActivityPmsMapping.steps),
        )
        .populate_existing()
        .filter(SiteLogActivityCatalog.id.in_(activity_ids))
        .order_by(SiteLogActivityCatalog.id.asc())
        .all()
    )
    after = [_serialize_site_log_activity_catalog_row(row) for row in reloaded]
    _audit_log(
        db,
        actor=current_user,
        action="site_log_activity_catalog.bulk_update",
        target_type="site_log_activity_catalog",
        target_key=",".join(str(item_id) for item_id in activity_ids[:50]),
        before={"items": before},
        after={"items": after, "count": len(after)},
    )
    db.commit()
    return {
        "ok": True,
        "updated": len(after),
        "items": after,
    }


@router.post("/site-log-activity-catalog/boq/delete")
def delete_site_log_activity_catalog_boq(
    payload: SiteLogActivityBoqDeleteIn,
    db: Session = Depends(get_db),
    current_user: DbUser = Depends(require_permission("settings:update")),
):
    activity = _load_site_log_activity_catalog_row_or_404(db, int(payload.activity_id))
    before = _serialize_site_log_activity_catalog_row(activity)
    payment_item_id = int(payload.payment_contract_item_id)
    deleted = (
        db.query(SiteLogActivityPaymentItem)
        .filter(
            SiteLogActivityPaymentItem.activity_catalog_id == int(activity.id),
            SiteLogActivityPaymentItem.payment_contract_item_id == payment_item_id,
        )
        .delete(synchronize_session=False)
    )
    if int(activity.payment_contract_item_id or 0) == payment_item_id:
        next_link = (
            db.query(SiteLogActivityPaymentItem)
            .filter(
                SiteLogActivityPaymentItem.activity_catalog_id == int(activity.id),
                SiteLogActivityPaymentItem.payment_contract_item_id != payment_item_id,
            )
            .order_by(SiteLogActivityPaymentItem.id.asc())
            .first()
        )
        activity.payment_contract_item_id = int(next_link.payment_contract_item_id) if next_link else None
        if not deleted and not next_link:
            deleted = 1
    db.flush()
    db.expire_all()
    after_row = _load_site_log_activity_catalog_row_or_404(db, int(activity.id))
    after = _serialize_site_log_activity_catalog_row(after_row)
    _audit_log(
        db,
        actor=current_user,
        action="site_log_activity_catalog.boq.delete",
        target_type="site_log_activity_catalog",
        target_key=str(activity.id),
        before=before,
        after=after,
    )
    db.commit()
    return {"ok": True, "deleted": int(deleted or 0), "item": after}


@router.get("/site-log-activity-catalog/template")
def download_site_log_activity_catalog_template(
    _: DbUser = Depends(require_permission("settings:read")),
):
    return Response(
        content=_site_log_activity_catalog_template_bytes(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": 'attachment; filename="site_log_activity_catalog_template.xlsx"',
        },
    )


@router.post("/site-log-activity-catalog/import")
async def import_site_log_activity_catalog(
    project_code: str = Form(...),
    organization_id: Optional[int] = Form(default=None),
    organization_contract_id: Optional[int] = Form(default=None),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: DbUser = Depends(require_permission("settings:update")),
):
    project_value, organization_value, contract = _resolve_activity_catalog_scope(
        db,
        project_code=project_code,
        organization_id=organization_id,
        organization_contract_id=organization_contract_id,
    )
    content = await file.read()
    rows = _parse_site_log_activity_catalog_import(content, str(file.filename or "activities.xlsx"))
    if not rows:
        raise HTTPException(status_code=400, detail="No activity rows found in the Excel file")

    scope_contract_id = int(contract.id) if contract else None
    max_sort_query = db.query(func.max(SiteLogActivityCatalog.sort_order)).filter(
        SiteLogActivityCatalog.project_code == project_value
    )
    if organization_value is None:
        max_sort_query = max_sort_query.filter(SiteLogActivityCatalog.organization_id.is_(None))
    else:
        max_sort_query = max_sort_query.filter(SiteLogActivityCatalog.organization_id == organization_value)
    if scope_contract_id is None:
        max_sort_query = max_sort_query.filter(SiteLogActivityCatalog.organization_contract_id.is_(None))
    else:
        max_sort_query = max_sort_query.filter(SiteLogActivityCatalog.organization_contract_id == scope_contract_id)
    max_sort_order = max_sort_query.scalar() or 0
    created = 0
    updated = 0
    skipped = 0
    errors: List[Dict[str, Any]] = []
    imported_ids: List[int] = []
    existing_by_code: Dict[str, List[SiteLogActivityCatalog]] = {}
    for existing in (
        db.query(SiteLogActivityCatalog)
        .filter(SiteLogActivityCatalog.project_code == project_value)
        .order_by(SiteLogActivityCatalog.id.asc())
        .all()
    ):
        existing_by_code.setdefault(_upper(existing.activity_code), []).append(existing)
    seen_file_codes: Dict[str, int] = {}

    for index, raw_row in enumerate(rows, start=1):
        row_no = int(raw_row.get("row_no") or index)
        activity_code = _upper(raw_row.get("activity_code"))
        activity_title = _norm(raw_row.get("activity_title"))
        if not activity_code or not activity_title:
            skipped += 1
            errors.append(
                {
                    "row_no": row_no,
                    "project_code": project_value,
                    "activity_code": activity_code,
                    "message": "activity_code and activity_title are required",
                }
            )
            continue

        first_row_no = seen_file_codes.get(activity_code)
        if first_row_no:
            skipped += 1
            errors.append(
                {
                    "row_no": row_no,
                    "project_code": project_value,
                    "activity_code": activity_code,
                    "message": f"Duplicate activity_code in Excel file; first occurrence is row {first_row_no}",
                }
            )
            continue
        seen_file_codes[activity_code] = row_no

        existing_rows = existing_by_code.get(activity_code) or []
        if existing_rows:
            skipped += 1
            errors.append(
                {
                    "row_no": row_no,
                    "project_code": project_value,
                    "activity_code": activity_code,
                    "duplicate_ids": [int(item.id or 0) for item in existing_rows if item.id],
                    "message": "Activity code already exists in this project; row skipped.",
                }
            )
            continue

        row = SiteLogActivityCatalog(project_code=project_value, activity_code=activity_code)
        try:
            with db.begin_nested():
                db.add(row)
                created += 1
                row.project_code = project_value
                row.organization_id = organization_value
                row.organization_contract_id = scope_contract_id
                row.activity_code = activity_code
                row.activity_title = activity_title
                row.activity_type = _norm(raw_row.get("activity_type")) or None
                row.activity_type_code = _norm(raw_row.get("activity_type_code")) or None
                row.floor = _norm(raw_row.get("floor")) or None
                row.wbs_code = _norm(raw_row.get("wbs_code")) or None
                row.work_package = _norm(raw_row.get("work_package")) or None
                row.default_quantity = _activity_import_float(raw_row.get("default_quantity"))
                row.default_location = _norm(raw_row.get("default_location")) or None
                row.direction_location = _norm(raw_row.get("direction_location")) or None
                row.default_unit = _norm(raw_row.get("default_unit")) or None
                row.sort_order = _activity_import_int(raw_row.get("sort_order"), max_sort_order + (index * 10))
                row.is_active = _activity_import_bool(raw_row.get("is_active"), True)
                db.flush()
        except IntegrityError as exc:
            skipped += 1
            created = max(created - 1, 0)
            duplicates = _find_activity_catalog_duplicates(
                db,
                project_code=project_value,
                activity_code=activity_code,
            )
            errors.append(
                {
                    "row_no": row_no,
                    "project_code": project_value,
                    "activity_code": activity_code,
                    "duplicate_ids": [int(item.id or 0) for item in duplicates if item.id],
                    "message": "Activity code already exists in this project; row skipped.",
                }
            )
            continue
        imported_ids.append(int(row.id or 0))
        max_sort_order = max(max_sort_order, int(row.sort_order or 0))

    if not imported_ids:
        first_error = _norm(errors[0].get("message")) if errors else ""
        first_error_code = _upper(errors[0].get("activity_code")) if errors else ""
        detail = "No valid activity rows were imported"
        if first_error:
            detail = f"{detail}: {first_error}"
        if first_error_code:
            detail = f"{detail} ({first_error_code})"
        raise HTTPException(status_code=400, detail=detail)

    _audit_log(
        db,
        actor=current_user,
        action="site_log_activity_catalog.import",
        target_type="site_log_activity_catalog",
        target_key=f"{project_value}:{organization_value or 'project'}:{scope_contract_id or 'all'}",
        before=None,
        after={
            "source_file": file.filename,
            "project_code": project_value,
            "organization_id": organization_value,
            "organization_contract_id": scope_contract_id,
            "created": created,
            "updated": updated,
            "skipped": skipped,
            "errors": errors[:20],
        },
    )
    db.commit()
    return {
        "ok": True,
        "created": created,
        "updated": updated,
        "skipped": skipped,
        "errors": errors,
        "imported_ids": imported_ids,
        **_load_site_log_activity_catalog_payload(
            db,
            project_code=project_value,
            organization_id=organization_value,
            organization_contract_id=scope_contract_id,
        ),
    }


@router.post("/site-log-activity-catalog/delete")
def delete_site_log_activity_catalog(
    payload: SiteLogActivityCatalogDeleteIn,
    db: Session = Depends(get_db),
    current_user: DbUser = Depends(require_permission("settings:update")),
):
    row = _load_site_log_activity_catalog_row_or_404(db, int(payload.id))
    before = _serialize_site_log_activity_catalog_row(row)
    row.is_active = False
    db.flush()
    after_row = _load_site_log_activity_catalog_row_or_404(db, int(payload.id))
    after = _serialize_site_log_activity_catalog_row(after_row)
    _audit_log(
        db,
        actor=current_user,
        action="site_log_activity_catalog.delete",
        target_type="site_log_activity_catalog",
        target_key=str(payload.id),
        before=before,
        after=after,
    )
    db.commit()
    return {
        "ok": True,
        "item": after,
        **_load_site_log_activity_catalog_payload(
            db,
            project_code=_upper(row.project_code),
            organization_id=int(row.organization_id or 0) or None,
            organization_contract_id=int(row.organization_contract_id or 0) or None,
        ),
    }


@router.get("/site-log-pms/templates")
def list_site_log_pms_templates(
    db: Session = Depends(get_db),
    _: DbUser = Depends(require_permission("settings:read")),
):
    templates = _load_pms_templates(db)
    return {
        "ok": True,
        "items": [_serialize_pms_template(row) for row in templates],
    }


@router.post("/site-log-pms/templates/upsert")
def upsert_site_log_pms_template(
    payload: SiteLogPmsTemplateUpsertIn,
    db: Session = Depends(get_db),
    current_user: DbUser = Depends(require_permission("settings:update")),
):
    code = _upper(payload.code)
    title = _norm(payload.title)
    if not code:
        raise HTTPException(status_code=400, detail="PMS Template code is required")
    if not title:
        raise HTTPException(status_code=400, detail="PMS Template title is required")
    step_codes: set[str] = set()
    for step in payload.steps:
        step_code = _upper(step.step_code)
        if step_code in step_codes:
            raise HTTPException(status_code=400, detail=f"Duplicate PMS Step code: {step_code}")
        step_codes.add(step_code)

    row = None
    if payload.id:
        row = (
            db.query(SiteLogPmsTemplate)
            .options(selectinload(SiteLogPmsTemplate.steps))
            .filter(SiteLogPmsTemplate.id == int(payload.id))
            .first()
        )
        if not row:
            raise HTTPException(status_code=404, detail="PMS Template not found")

    duplicate = db.query(SiteLogPmsTemplate).filter(func.upper(SiteLogPmsTemplate.code) == code).first()
    if duplicate and (not row or int(duplicate.id) != int(row.id)):
        raise HTTPException(status_code=409, detail="PMS Template code already exists")

    before = _serialize_pms_template(row) if row else None
    if not row:
        row = SiteLogPmsTemplate(code=code, version=1)
        db.add(row)
    else:
        row.version = int(row.version or 1) + 1
    row.code = code
    row.title = title
    row.description = _norm(payload.description) or None
    row.sort_order = int(payload.sort_order or 0)
    row.is_active = bool(payload.is_active)
    row.updated_at = datetime.utcnow()
    if int(row.id or 0) > 0 and row.steps:
        row.steps[:] = []
        db.flush()
    for index, step in enumerate(payload.steps):
        row.steps.append(
            SiteLogPmsTemplateStep(
                step_code=_upper(step.step_code),
                step_title=_norm(step.step_title),
                weight_pct=float(step.weight_pct or 0),
                sort_order=int(step.sort_order if step.sort_order is not None else index),
                is_active=bool(step.is_active),
            )
        )
    db.flush()
    after = _serialize_pms_template(row)
    _audit_log(
        db,
        actor=current_user,
        action="site_log_pms_template.upsert",
        target_type="site_log_pms_template",
        target_key=str(after["id"]),
        before=before,
        after=after,
    )
    db.commit()
    return {"ok": True, "item": after, "items": [_serialize_pms_template(row) for row in _load_pms_templates(db)]}


@router.post("/site-log-pms/templates/delete")
def delete_site_log_pms_template(
    payload: SiteLogPmsTemplateDeleteIn,
    db: Session = Depends(get_db),
    current_user: DbUser = Depends(require_permission("settings:update")),
):
    row = _load_pms_template_or_404(db, template_id=payload.id)
    before = _serialize_pms_template(row)
    row.is_active = False
    row.version = int(row.version or 1) + 1
    row.updated_at = datetime.utcnow()
    db.flush()
    after = _serialize_pms_template(row)
    _audit_log(
        db,
        actor=current_user,
        action="site_log_pms_template.delete",
        target_type="site_log_pms_template",
        target_key=str(payload.id),
        before=before,
        after=after,
    )
    db.commit()
    return {"ok": True, "item": after, "items": [_serialize_pms_template(row) for row in _load_pms_templates(db)]}


@router.post("/site-log-pms/mappings/apply")
def apply_site_log_activity_pms_mapping(
    payload: SiteLogPmsMappingApplyIn,
    db: Session = Depends(get_db),
    current_user: DbUser = Depends(require_permission("settings:update")),
):
    template = _load_pms_template_or_404(db, template_id=payload.template_id, template_code=payload.template_code)
    _ensure_pms_template_ready(template)
    activity_ids = sorted({int(item) for item in payload.activity_ids if int(item or 0) > 0})
    activities = activity_catalog_service.load_activity_catalog_rows_by_ids(db, activity_ids)
    found_ids = {int(row.id or 0) for row in activities}
    missing = [item for item in activity_ids if item not in found_ids]
    if missing:
        raise HTTPException(status_code=404, detail=f"Activity catalog items not found: {missing}")
    existing = [row.activity_code for row in activities if row.pms_mapping is not None]
    if existing and not payload.overwrite:
        raise HTTPException(status_code=409, detail=f"Activities already have PMS: {', '.join(existing[:10])}")

    before = [_serialize_site_log_activity_catalog_row(row) for row in activities]
    for activity in activities:
        _copy_template_to_activity_mapping(db, activity=activity, template=template, overwrite=True)
    db.flush()
    refreshed = activity_catalog_service.load_activity_catalog_rows_by_ids(
        db,
        [int(activity.id or 0) for activity in activities],
    )
    after = [_serialize_site_log_activity_catalog_row(row) for row in refreshed]
    _audit_log(
        db,
        actor=current_user,
        action="site_log_activity_pms_mapping.apply",
        target_type="site_log_activity_pms_mapping",
        target_key=_audit_key_for_ids(activity_ids),
        before=before,
        after={"template": _serialize_pms_template(template, include_steps=False), "activities": after},
    )
    db.commit()
    return {"ok": True, "applied": len(activities), "items": after}


@router.post("/site-log-pms/mappings/delete")
def delete_site_log_activity_pms_mapping(
    payload: SiteLogPmsMappingDeleteIn,
    db: Session = Depends(get_db),
    current_user: DbUser = Depends(require_permission("settings:update")),
):
    activity_ids = sorted(
        {
            int(item)
            for item in [payload.activity_id, *list(payload.activity_ids or [])]
            if int(item or 0) > 0
        }
    )
    if not activity_ids:
        raise HTTPException(status_code=400, detail="activity_id or activity_ids is required")
    activities = activity_catalog_service.load_activity_catalog_rows_by_ids(db, activity_ids)
    found_ids = {int(row.id or 0) for row in activities}
    missing = [item for item in activity_ids if item not in found_ids]
    if missing:
        raise HTTPException(status_code=404, detail=f"Activity catalog items not found: {missing}")

    before = [_serialize_site_log_activity_catalog_row(activity) for activity in activities]
    deleted_count = 0
    for activity in activities:
        if activity.pms_mapping:
            db.delete(activity.pms_mapping)
            activity.pms_mapping = None
            deleted_count += 1
    db.flush()
    refreshed = activity_catalog_service.load_activity_catalog_rows_by_ids(db, activity_ids)
    after = [_serialize_site_log_activity_catalog_row(activity) for activity in refreshed]
    _audit_log(
        db,
        actor=current_user,
        action="site_log_activity_pms_mapping.delete",
        target_type="site_log_activity_pms_mapping",
        target_key=_audit_key_for_ids(activity_ids),
        before=before,
        after=after,
    )
    db.commit()
    return {
        "ok": True,
        "deleted": deleted_count,
        "items": after,
        "item": after[0] if len(after) == 1 else None,
    }


@router.post("/site-log-pms/mappings/reapply")
def reapply_site_log_activity_pms_mapping(
    payload: SiteLogPmsMappingReapplyIn,
    db: Session = Depends(get_db),
    current_user: DbUser = Depends(require_permission("settings:update")),
):
    activity_ids = sorted({int(item) for item in payload.activity_ids if int(item or 0) > 0})
    activities = activity_catalog_service.load_activity_catalog_rows_by_ids(db, activity_ids)
    if len(activities) != len(activity_ids):
        found_ids = {int(row.id or 0) for row in activities}
        missing = [item for item in activity_ids if item not in found_ids]
        raise HTTPException(status_code=404, detail=f"Activity catalog items not found: {missing}")
    missing_pms = [row.activity_code for row in activities if not row.pms_mapping]
    if missing_pms:
        raise HTTPException(status_code=400, detail=f"Activities without PMS cannot be reapplied: {', '.join(missing_pms[:10])}")
    before = [_serialize_site_log_activity_catalog_row(row) for row in activities]
    for activity in activities:
        assert activity.pms_mapping is not None
        _copy_template_to_activity_mapping(db, activity=activity, template=activity.pms_mapping.template, overwrite=True)
    db.flush()
    refreshed = activity_catalog_service.load_activity_catalog_rows_by_ids(
        db,
        [int(activity.id or 0) for activity in activities],
    )
    after = [_serialize_site_log_activity_catalog_row(row) for row in refreshed]
    _audit_log(
        db,
        actor=current_user,
        action="site_log_activity_pms_mapping.reapply",
        target_type="site_log_activity_pms_mapping",
        target_key=_audit_key_for_ids(activity_ids),
        before=before,
        after=after,
    )
    db.commit()
    return {"ok": True, "reapplied": len(activities), "items": after}


@router.get("/site-log-pms/mappings/template")
def download_site_log_pms_mapping_template(
    _: DbUser = Depends(require_permission("settings:read")),
):
    return Response(
        content=_site_log_pms_mapping_workbook_bytes(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="site_log_pms_mapping_template.xlsx"'},
    )


@router.get("/site-log-pms/mappings/export")
def export_site_log_pms_mappings(
    project_code: Optional[str] = Query(default=None),
    organization_id: Optional[int] = Query(default=None, ge=1),
    organization_contract_id: Optional[int] = Query(default=None, ge=1),
    pms_status: Optional[str] = Query(default=None),
    pms_template_id: Optional[int] = Query(default=None, ge=1),
    boq_status: Optional[str] = Query(default=None),
    default_unit: Optional[str] = Query(default=None),
    default_location: Optional[str] = Query(default=None),
    direction_location: Optional[str] = Query(default=None),
    floor: Optional[str] = Query(default=None),
    reference_search: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    _: DbUser = Depends(require_permission("settings:read")),
):
    payload = _load_site_log_activity_catalog_payload(
        db,
        project_code=_check_optional_project_or_404(db, project_code),
        organization_id=_check_optional_organization_or_404(db, organization_id),
        organization_contract_id=organization_contract_id,
        pms_status=pms_status,
        pms_template_id=pms_template_id,
        boq_status=boq_status,
        default_unit=default_unit,
        default_location=default_location,
        direction_location=direction_location,
        floor=floor,
        reference_search=reference_search,
    )
    return Response(
        content=_site_log_pms_mapping_workbook_bytes(list(payload.get("items") or [])),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="site_log_pms_mappings.xlsx"'},
    )


@router.post("/site-log-pms/mappings/import")
async def import_site_log_pms_mappings(
    project_code: str = Form(...),
    organization_id: Optional[int] = Form(default=None),
    organization_contract_id: Optional[int] = Form(default=None),
    overwrite: bool = Form(default=False),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: DbUser = Depends(require_permission("settings:update")),
):
    project_value, organization_value, contract = _resolve_activity_catalog_scope(
        db,
        project_code=project_code,
        organization_id=organization_id,
        organization_contract_id=organization_contract_id,
    )
    scope_contract_id = int(contract.id) if contract else None
    rows = _parse_site_log_pms_mapping_import(await file.read(), str(file.filename or "pms_mapping.xlsx"))
    if not rows:
        raise HTTPException(status_code=400, detail="No PMS mapping rows found in the Excel file")

    imported = 0
    skipped = 0
    errors: List[Dict[str, Any]] = []
    imported_ids: List[int] = []
    for index, raw_row in enumerate(rows, start=1):
        row_no = int(raw_row.get("row_no") or index)
        activity_code = _upper(raw_row.get("activity_code"))
        template_code = _upper(raw_row.get("pms_template_code"))
        if not activity_code or not template_code:
            skipped += 1
            errors.append({"row_no": row_no, "message": "activity_code and pms_template_code are required"})
            continue
        activity = _find_activity_catalog_by_scope_code(
            db,
            project_code=project_value,
            organization_id=organization_value,
            organization_contract_id=scope_contract_id,
            activity_code=activity_code,
        )
        if not activity:
            skipped += 1
            errors.append({"row_no": row_no, "message": f"Activity not found: {activity_code}"})
            continue
        try:
            template = _load_pms_template_or_404(db, template_code=template_code)
            _copy_template_to_activity_mapping(db, activity=activity, template=template, overwrite=overwrite)
            imported += 1
            imported_ids.append(int(activity.id or 0))
        except HTTPException as exc:
            skipped += 1
            errors.append({"row_no": row_no, "message": str(exc.detail)})

    if not imported:
        detail = "No valid PMS mappings were imported"
        if errors:
            detail = f"{detail}: {errors[0].get('message')}"
        raise HTTPException(status_code=400, detail=detail)
    _audit_log(
        db,
        actor=current_user,
        action="site_log_activity_pms_mapping.import",
        target_type="site_log_activity_pms_mapping",
        target_key=f"{project_value}:{organization_value or 'project'}:{scope_contract_id or 'all'}",
        before=None,
        after={
            "source_file": file.filename,
            "project_code": project_value,
            "organization_id": organization_value,
            "organization_contract_id": scope_contract_id,
            "imported": imported,
            "skipped": skipped,
            "errors": errors[:20],
        },
    )
    db.commit()
    return {
        "ok": True,
        "imported": imported,
        "skipped": skipped,
        "errors": errors,
        "imported_ids": imported_ids,
        **_load_site_log_activity_catalog_payload(
            db,
            project_code=project_value,
            organization_id=organization_value,
            organization_contract_id=scope_contract_id,
        ),
    }


@router.get("/permissions/matrix")
def get_permissions_matrix(
    category: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    _: DbUser = Depends(require_permission("permissions:read")),
):
    return permissions_settings_service.permission_matrix_payload(db, category=category)


@router.post("/permissions/matrix")
def save_permissions_matrix(
    payload: PermissionMatrixIn,
    category: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    current_user: DbUser = Depends(require_permission("permissions:update")),
):
    return permissions_settings_service.save_permission_matrix(
        db,
        category=category,
        raw_matrix=payload.matrix,
        actor=current_user,
    )


@router.get("/permissions/scope")
def get_permissions_scope(
    category: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    _: DbUser = Depends(require_permission("permissions:read")),
):
    return permissions_settings_service.permission_scope_payload(db, category=category)


@router.post("/permissions/scope")
def save_permissions_scope(
    payload: PermissionScopeIn,
    category: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    current_user: DbUser = Depends(require_permission("permissions:update")),
):
    return permissions_settings_service.save_permission_scope(
        db,
        category=category,
        raw_scope=payload.scope,
        actor=current_user,
    )


@router.get("/permissions/user-scope")
def get_permissions_user_scope(
    db: Session = Depends(get_db),
    _: DbUser = Depends(require_permission("permissions:read")),
):
    return permissions_settings_service.user_scope_payload(db)


@router.post("/permissions/user-scope/upsert")
def upsert_permissions_user_scope(
    payload: UserPermissionScopeIn,
    db: Session = Depends(get_db),
    current_user: DbUser = Depends(require_permission("permissions:update")),
):
    return permissions_settings_service.upsert_user_scope(
        db,
        user_id=payload.user_id,
        projects=payload.projects,
        disciplines=payload.disciplines,
        actor=current_user,
    )


@router.get("/permissions/access-report")
def permissions_access_report(
    project_code: Optional[str] = Query(default=None),
    discipline_code: Optional[str] = Query(default=None),
    include_inactive: bool = Query(default=False),
    include_denied: bool = Query(default=False),
    db: Session = Depends(get_db),
    _: DbUser = Depends(require_permission("permissions:audit_read")),
):
    return permissions_settings_service.access_report_payload(
        db,
        project_code=project_code,
        discipline_code=discipline_code,
        include_inactive=include_inactive,
        include_denied=include_denied,
    )


@router.get("/permissions/access-report.csv")
def permissions_access_report_csv(
    project_code: Optional[str] = Query(default=None),
    discipline_code: Optional[str] = Query(default=None),
    include_inactive: bool = Query(default=False),
    include_denied: bool = Query(default=False),
    db: Session = Depends(get_db),
    _: DbUser = Depends(require_permission("permissions:audit_read")),
):
    content, filename = permissions_settings_service.access_report_csv(
        db,
        project_code=project_code,
        discipline_code=discipline_code,
        include_inactive=include_inactive,
        include_denied=include_denied,
    )
    return Response(
        content=content,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


@router.get("/permissions/user-access/{user_id}")
def permissions_user_access_report(
    user_id: int,
    include_catalog: bool = Query(default=True),
    db: Session = Depends(get_db),
    _: DbUser = Depends(require_permission("permissions:audit_read")),
):
    return permissions_settings_service.user_access_report_payload(
        db,
        user_id=user_id,
        include_catalog=include_catalog,
        allowed_permissions_loader=_load_allowed_permissions,
    )


@router.get("/audit-logs")
@router.get("/permissions/audit-logs")
def permissions_audit_logs(
    limit: Optional[int] = Query(default=None, ge=1, le=1000),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=100, ge=1, le=1000),
    offset: Optional[int] = Query(default=None, ge=0),
    action: Optional[str] = Query(default=None),
    target_type: Optional[str] = Query(default=None),
    target_key: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    _: DbUser = Depends(require_permission("permissions:audit_read")),
):
    return permissions_settings_service.audit_logs_payload(
        db,
        limit=limit,
        page=page,
        page_size=page_size,
        offset=offset,
        action=action,
        target_type=target_type,
        target_key=target_key,
    )


@router.get("/workflow-statuses")
def list_workflow_statuses(
    db: Session = Depends(get_db),
):
    rows = (
        db.query(WorkflowStatus)
        .order_by(
            WorkflowStatus.item_type.asc(),
            WorkflowStatus.sort_order.asc(),
            WorkflowStatus.code.asc(),
        )
        .all()
    )
    return {
        "ok": True,
        "data": [
            {
                "id": row.id,
                "item_type": row.item_type,
                "code": row.code,
                "label": row.label,
                "is_terminal": bool(row.is_terminal),
                "sort_order": row.sort_order,
                "is_active": bool(row.is_active),
            }
            for row in rows
        ],
    }


@router.post("/workflow-statuses")
def upsert_workflow_status(
    payload: WorkflowStatusIn,
    db: Session = Depends(get_db),
    current_user: DbUser = Depends(require_permission("settings:update")),
):
    item_type = _normalize_workflow_item_type_or_400(payload.item_type)
    code = _upper(payload.code)
    label = _norm(payload.label)
    if not code:
        raise HTTPException(status_code=400, detail="code is required")
    if not label:
        raise HTTPException(status_code=400, detail="label is required")

    row = None
    if payload.id:
        row = db.query(WorkflowStatus).filter(WorkflowStatus.id == payload.id).first()
    if row is None:
        row = (
            db.query(WorkflowStatus)
            .filter(WorkflowStatus.item_type == item_type, WorkflowStatus.code == code)
            .first()
        )

    before = _as_dict(
        row,
        ["id", "item_type", "code", "label", "is_terminal", "sort_order", "is_active"],
    )
    if row is None:
        row = WorkflowStatus(item_type=item_type, code=code)
        db.add(row)
    row.item_type = item_type
    row.code = code
    row.label = label
    row.is_terminal = bool(payload.is_terminal)
    row.sort_order = int(payload.sort_order)
    row.is_active = bool(payload.is_active)
    db.flush()

    _audit_log(
        db,
        actor=current_user,
        action="workflow.status.upsert",
        target_type="workflow_status",
        target_key=f"{row.item_type}:{row.code}",
        before=before,
        after=_as_dict(
            row,
            ["id", "item_type", "code", "label", "is_terminal", "sort_order", "is_active"],
        ),
    )
    db.commit()
    return {
        "ok": True,
        "data": {
            "id": row.id,
            "item_type": row.item_type,
            "code": row.code,
            "label": row.label,
            "is_terminal": bool(row.is_terminal),
            "sort_order": row.sort_order,
            "is_active": bool(row.is_active),
        },
    }


@router.get("/workflow-transitions")
def list_workflow_transitions(
    db: Session = Depends(get_db),
):
    rows = (
        db.query(WorkflowTransition)
        .order_by(
            WorkflowTransition.item_type.asc(),
            WorkflowTransition.from_status_code.asc(),
            WorkflowTransition.to_status_code.asc(),
        )
        .all()
    )
    return {
        "ok": True,
        "data": [
            {
                "id": row.id,
                "item_type": row.item_type,
                "from_status_code": row.from_status_code,
                "to_status_code": row.to_status_code,
                "requires_note": bool(row.requires_note),
                "is_active": bool(row.is_active),
            }
            for row in rows
        ],
    }


@router.post("/workflow-transitions")
def upsert_workflow_transition(
    payload: WorkflowTransitionIn,
    db: Session = Depends(get_db),
    current_user: DbUser = Depends(require_permission("settings:update")),
):
    item_type = _normalize_workflow_item_type_or_400(payload.item_type)
    from_status = _upper(payload.from_status_code)
    to_status = _upper(payload.to_status_code)
    if not from_status or not to_status:
        raise HTTPException(status_code=400, detail="from_status_code and to_status_code are required")

    row = None
    if payload.id:
        row = db.query(WorkflowTransition).filter(WorkflowTransition.id == payload.id).first()
    if row is None:
        row = (
            db.query(WorkflowTransition)
            .filter(
                WorkflowTransition.item_type == item_type,
                WorkflowTransition.from_status_code == from_status,
                WorkflowTransition.to_status_code == to_status,
            )
            .first()
        )

    before = _as_dict(
        row,
        ["id", "item_type", "from_status_code", "to_status_code", "requires_note", "is_active"],
    )
    if row is None:
        row = WorkflowTransition(
            item_type=item_type,
            from_status_code=from_status,
            to_status_code=to_status,
        )
        db.add(row)
    row.item_type = item_type
    row.from_status_code = from_status
    row.to_status_code = to_status
    row.requires_note = bool(payload.requires_note)
    row.is_active = bool(payload.is_active)
    db.flush()

    _audit_log(
        db,
        actor=current_user,
        action="workflow.transition.upsert",
        target_type="workflow_transition",
        target_key=f"{row.item_type}:{row.from_status_code}->{row.to_status_code}",
        before=before,
        after=_as_dict(
            row,
            ["id", "item_type", "from_status_code", "to_status_code", "requires_note", "is_active"],
        ),
    )
    db.commit()
    return {
        "ok": True,
        "data": {
            "id": row.id,
            "item_type": row.item_type,
            "from_status_code": row.from_status_code,
            "to_status_code": row.to_status_code,
            "requires_note": bool(row.requires_note),
            "is_active": bool(row.is_active),
        },
    }


@router.get("/tech-subtypes")
def list_tech_subtypes(
    db: Session = Depends(get_db),
):
    rows = db.query(TechSubtype).order_by(TechSubtype.sort_order.asc(), TechSubtype.code.asc()).all()
    return {
        "ok": True,
        "data": [
            {
                "code": row.code,
                "label": row.label,
                "sort_order": row.sort_order,
                "is_active": bool(row.is_active),
            }
            for row in rows
        ],
    }


@router.post("/tech-subtypes")
def upsert_tech_subtype(
    payload: TechSubtypeIn,
    db: Session = Depends(get_db),
    current_user: DbUser = Depends(require_permission("settings:update")),
):
    code = _upper(payload.code)
    label = _norm(payload.label)
    if not code:
        raise HTTPException(status_code=400, detail="code is required")
    if not label:
        raise HTTPException(status_code=400, detail="label is required")

    row = db.query(TechSubtype).filter(TechSubtype.code == code).first()
    before = _as_dict(row, ["code", "label", "sort_order", "is_active"])
    if row is None:
        row = TechSubtype(code=code)
        db.add(row)
    row.code = code
    row.label = label
    row.sort_order = int(payload.sort_order)
    row.is_active = bool(payload.is_active)
    db.flush()

    _audit_log(
        db,
        actor=current_user,
        action="workflow.tech_subtype.upsert",
        target_type="tech_subtype",
        target_key=row.code,
        before=before,
        after=_as_dict(row, ["code", "label", "sort_order", "is_active"]),
    )
    db.commit()
    return {
        "ok": True,
        "data": {
            "code": row.code,
            "label": row.label,
            "sort_order": row.sort_order,
            "is_active": bool(row.is_active),
        },
    }


@router.get("/review-results")
def list_review_results(
    db: Session = Depends(get_db),
):
    rows = db.query(ReviewResult).order_by(ReviewResult.sort_order.asc(), ReviewResult.code.asc()).all()
    return {
        "ok": True,
        "data": [
            {
                "code": row.code,
                "label": row.label,
                "sort_order": row.sort_order,
                "is_active": bool(row.is_active),
            }
            for row in rows
        ],
    }


@router.post("/review-results")
def upsert_review_result(
    payload: ReviewResultIn,
    db: Session = Depends(get_db),
    current_user: DbUser = Depends(require_permission("settings:update")),
):
    code = _upper(payload.code)
    label = _norm(payload.label)
    if not code:
        raise HTTPException(status_code=400, detail="code is required")
    if not label:
        raise HTTPException(status_code=400, detail="label is required")

    row = db.query(ReviewResult).filter(ReviewResult.code == code).first()
    before = _as_dict(row, ["code", "label", "sort_order", "is_active"])
    if row is None:
        row = ReviewResult(code=code)
        db.add(row)
    row.code = code
    row.label = label
    row.sort_order = int(payload.sort_order)
    row.is_active = bool(payload.is_active)
    db.flush()

    _audit_log(
        db,
        actor=current_user,
        action="workflow.review_result.upsert",
        target_type="review_result",
        target_key=row.code,
        before=before,
        after=_as_dict(row, ["code", "label", "sort_order", "is_active"]),
    )
    db.commit()
    return {
        "ok": True,
        "data": {
            "code": row.code,
            "label": row.label,
            "sort_order": row.sort_order,
            "is_active": bool(row.is_active),
        },
    }

