from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import HTTPException
from sqlalchemy.orm import Session, joinedload

from app.db.models import PermitQcDocumentCatalogItem


DEFAULT_QC_DOCUMENTS: tuple[dict[str, Any], ...] = (
    {"code": "VT", "label": "تست چشمی جوش VT", "description": "Visual Test", "sort_order": 10},
    {"code": "PT", "label": "تست مایع نافذ PT", "description": "Penetrant Test", "sort_order": 20},
    {"code": "MT", "label": "تست ذرات مغناطیسی MT", "description": "Magnetic Particle Test", "sort_order": 30},
    {"code": "UT", "label": "تست التراسونیک UT", "description": "Ultrasonic Test", "sort_order": 40},
    {"code": "RT", "label": "تست رادیوگرافی RT", "description": "Radiographic Test", "sort_order": 50},
    {"code": "WPS", "label": "دستورالعمل جوشکاری WPS", "description": "Welding Procedure Specification", "sort_order": 60},
    {"code": "PQR", "label": "تاییدیه روش جوشکاری PQR", "description": "Procedure Qualification Record", "sort_order": 70},
    {"code": "WQT", "label": "صلاحیت جوشکار WQT", "description": "Welder Qualification Test", "sort_order": 80},
    {"code": "CAL", "label": "گواهی کالیبراسیون", "description": "Calibration Certificate", "sort_order": 90},
    {"code": "CONC", "label": "گزارش آزمایش بتن", "description": "Concrete Test Report", "sort_order": 100},
    {"code": "SOIL", "label": "گزارش آزمایش خاک", "description": "Soil Test Report", "sort_order": 110},
    {"code": "COMP", "label": "تست تراکم", "description": "Compaction Test", "sort_order": 120},
    {"code": "PRESS", "label": "تست فشار", "description": "Pressure Test", "sort_order": 130},
    {"code": "MATCERT", "label": "گواهی کیفیت مصالح", "description": "Material Certificate", "sort_order": 140},
    {"code": "LAB", "label": "گزارش آزمایشگاه", "description": "Laboratory Report", "sort_order": 150},
)


def _norm(value: Any) -> str:
    return str(value or "").strip()


def _upper(value: Any) -> str:
    return _norm(value).upper()


def _to_iso(value: object) -> str | None:
    return value.isoformat() if hasattr(value, "isoformat") else None


def _virtual_default(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": None,
        "code": row["code"],
        "label": row["label"],
        "description": row.get("description"),
        "is_active": True,
        "sort_order": int(row.get("sort_order") or 0),
        "is_default": True,
        "created_by_id": None,
        "created_by_name": None,
        "updated_by_id": None,
        "updated_by_name": None,
        "created_at": None,
        "updated_at": None,
    }


def serialize_document_catalog_item(row: PermitQcDocumentCatalogItem | dict[str, Any]) -> dict[str, Any]:
    if isinstance(row, dict):
        return dict(row)
    return {
        "id": row.id,
        "code": row.code,
        "label": row.label,
        "description": row.description,
        "is_active": bool(row.is_active),
        "sort_order": int(row.sort_order or 0),
        "is_default": False,
        "created_by_id": row.created_by_id,
        "created_by_name": getattr(getattr(row, "created_by", None), "full_name", None),
        "updated_by_id": row.updated_by_id,
        "updated_by_name": getattr(getattr(row, "updated_by", None), "full_name", None),
        "created_at": _to_iso(row.created_at),
        "updated_at": _to_iso(row.updated_at),
    }


def list_document_catalog_items(db: Session, *, include_inactive: bool = False) -> list[dict[str, Any]]:
    persisted_rows = (
        db.query(PermitQcDocumentCatalogItem)
        .options(
            joinedload(PermitQcDocumentCatalogItem.created_by),
            joinedload(PermitQcDocumentCatalogItem.updated_by),
        )
        .order_by(
            PermitQcDocumentCatalogItem.is_active.desc(),
            PermitQcDocumentCatalogItem.sort_order.asc(),
            PermitQcDocumentCatalogItem.code.asc(),
            PermitQcDocumentCatalogItem.id.asc(),
        )
        .all()
    )
    persisted_by_code = {_upper(row.code): row for row in persisted_rows}
    merged: list[dict[str, Any]] = []
    seen: set[str] = set()

    for default in DEFAULT_QC_DOCUMENTS:
        code = _upper(default["code"])
        seen.add(code)
        persisted = persisted_by_code.get(code)
        if persisted:
            if include_inactive or bool(persisted.is_active):
                merged.append(serialize_document_catalog_item(persisted))
            continue
        merged.append(_virtual_default(default))

    for row in persisted_rows:
        code = _upper(row.code)
        if code in seen:
            continue
        if include_inactive or bool(row.is_active):
            merged.append(serialize_document_catalog_item(row))

    return sorted(
        merged,
        key=lambda item: (
            0 if bool(item.get("is_active", True)) else 1,
            int(item.get("sort_order") or 0),
            str(item.get("code") or ""),
        ),
    )


def upsert_document_catalog_item(
    db: Session,
    *,
    user_id: int | None,
    code: str,
    label: str,
    item_id: int | None = None,
    description: str | None = None,
    is_active: bool = True,
    sort_order: int = 0,
) -> PermitQcDocumentCatalogItem:
    code_value = _upper(code)
    label_value = _norm(label)
    if not code_value:
        raise HTTPException(status_code=400, detail="code is required")
    if not label_value:
        raise HTTPException(status_code=400, detail="label is required")

    if item_id:
        row = db.query(PermitQcDocumentCatalogItem).filter(PermitQcDocumentCatalogItem.id == int(item_id)).first()
        if not row:
            raise HTTPException(status_code=404, detail="Document catalog item not found")
    else:
        row = db.query(PermitQcDocumentCatalogItem).filter(PermitQcDocumentCatalogItem.code == code_value).first()
        if row is None:
            row = PermitQcDocumentCatalogItem(created_by_id=user_id, created_at=datetime.utcnow())
            db.add(row)

    duplicate = (
        db.query(PermitQcDocumentCatalogItem.id)
        .filter(
            PermitQcDocumentCatalogItem.code == code_value,
            PermitQcDocumentCatalogItem.id != int(getattr(row, "id", 0) or 0),
        )
        .first()
    )
    if duplicate:
        raise HTTPException(status_code=409, detail="Document catalog code already exists.")

    row.code = code_value
    row.label = label_value
    row.description = _norm(description) or None
    row.is_active = bool(is_active)
    row.sort_order = int(sort_order or 0)
    row.updated_by_id = user_id
    row.updated_at = datetime.utcnow()
    db.commit()
    db.refresh(row)
    return row
