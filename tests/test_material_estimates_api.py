from __future__ import annotations

import pytest
from sqlalchemy import inspect

from app.db.models import MaterialEstimate, MaterialEstimateItem
from app.db.session import SessionLocal
from tests.site_logs_helpers import admin_headers, ensure_project_discipline
from tests.test_material_requests_api import (
    _create_org_user,
    _create_request,
    _ensure_contract,
    _ensure_material_catalog_items,
    _ensure_project_location_catalog,
    _ensure_site_log_route,
    client,
)


def _require_material_estimate_schema() -> None:
    with SessionLocal() as db:
        inspector = inspect(db.get_bind())
        required = {
            "material_estimates",
            "material_estimate_items",
            "material_estimate_sequences",
            "material_estimate_status_logs",
        }
        missing = sorted(table for table in required if not inspector.has_table(table))
    if missing:
        pytest.skip(f"material estimate schema is not migrated in this database: {', '.join(missing)}")


def test_material_estimate_workflow_and_request_warning() -> None:
    _require_material_estimate_schema()
    _ensure_material_catalog_items()
    admin = admin_headers(client)
    project_code, discipline_code = ensure_project_discipline(client, admin)
    _ensure_project_location_catalog(project_code)
    contractor = _create_org_user(org_type="contractor", project_code=project_code, discipline_code=discipline_code)
    consultant = _create_org_user(org_type="consultant", project_code=project_code, discipline_code=discipline_code)
    contractor_headers = contractor["headers"]  # type: ignore[assignment]
    consultant_headers = consultant["headers"]  # type: ignore[assignment]
    contractor_org_id = int(contractor["organization_id"])
    consultant_org_id = int(consultant["organization_id"])
    contract_id = _ensure_contract(contractor_org_id)
    _ensure_site_log_route(
        contractor_org_id=contractor_org_id,
        consultant_org_id=consultant_org_id,
        project_code=project_code,
        organization_contract_id=contract_id,
    )

    payload = {
        "priority": "HIGH",
        "project_code": project_code,
        "organization_id": contractor_org_id,
        "organization_contract_id": contract_id,
        "items": [
            {
                "material_code": "REB-20",
                "category": "Civil",
                "main_group": "Concrete",
                "technical_specs": "A3 ribbed",
                "unit": "ton",
                "estimated_quantity": 10,
                "usage_block": "A",
                "usage_location": "Location A",
                "work_package": "L1",
            }
        ],
    }
    created = client.post("/api/v1/material-estimates/create", json=payload, headers=contractor_headers)  # type: ignore[arg-type]
    assert created.status_code == 200, created.text
    estimate = created.json().get("data") or {}
    estimate_id = int(estimate.get("id") or 0)
    assert estimate_id > 0
    assert estimate.get("status_code") == "DRAFT"

    submitted = client.post(
        f"/api/v1/material-estimates/{estimate_id}/submit",
        json={"note": "estimate submitted"},
        headers=contractor_headers,  # type: ignore[arg-type]
    )
    assert submitted.status_code == 200, submitted.text
    assert submitted.json().get("data", {}).get("status_code") == "SUBMITTED"

    detail = client.get(f"/api/v1/material-estimates/{estimate_id}", headers=consultant_headers)  # type: ignore[arg-type]
    assert detail.status_code == 200, detail.text
    item_id = int((detail.json().get("data", {}).get("items") or [])[0]["id"])
    approved = client.post(
        f"/api/v1/material-estimates/{estimate_id}/approve",
        json={
            "reviewer_note": "approved with lower quantity",
            "items": [{"id": item_id, "approved_quantity": 8, "review_note": "limit this phase"}],
        },
        headers=consultant_headers,  # type: ignore[arg-type]
    )
    assert approved.status_code == 200, approved.text
    approved_data = approved.json().get("data") or {}
    assert approved_data.get("status_code") == "APPROVED"
    assert (approved_data.get("items") or [])[0].get("approved_quantity") == 8

    print_preview = client.get(
        f"/api/v1/material-estimates/{estimate_id}/print-preview",
        headers=consultant_headers,  # type: ignore[arg-type]
    )
    assert print_preview.status_code == 200, print_preview.text
    assert "text/html" in print_preview.headers.get("content-type", "")
    assert "Contractor Material Estimate" in print_preview.text
    assert str(approved_data.get("estimate_no") or "") in print_preview.text
    assert "فهرست مصالح برآوردی" in print_preview.text
    assert 'class="screen-toolbar"' in print_preview.text
    assert "دانلود PDF" in print_preview.text
    assert 'class="print-running-header"' in print_preview.text
    assert 'class="print-running-footer"' in print_preview.text
    assert 'class="section items-section"' in print_preview.text
    assert 'class="section signature-section"' in print_preview.text
    assert "thead { display:table-header-group; }" in print_preview.text
    assert 'class="inventory-note"' in print_preview.text
    assert "یادآوری کنترل موجودی" in print_preview.text
    assert "قبل از تبدیل برآورد فوق به فرآیند تامین یا خرید" in print_preview.text
    assert 'class="print-table-context"' in print_preview.text

    second_payload = {
        **payload,
        "items": [
            {
                **payload["items"][0],
                "technical_specs": "A3 ribbed - phase 2",
                "estimated_quantity": 5,
                "usage_location": "Location B",
            }
        ],
    }
    second_created = client.post("/api/v1/material-estimates/create", json=second_payload, headers=contractor_headers)  # type: ignore[arg-type]
    assert second_created.status_code == 200, second_created.text
    second_estimate = second_created.json().get("data") or {}
    second_estimate_id = int(second_estimate.get("id") or 0)
    batch_print = client.get(
        f"/api/v1/material-estimates/print-preview?ids={estimate_id},{second_estimate_id}",
        headers=consultant_headers,  # type: ignore[arg-type]
    )
    assert batch_print.status_code == 200, batch_print.text
    assert "چاپ گروهی برآورد کلی مصالح" in batch_print.text
    assert "2 برآورد" in batch_print.text
    assert 'class="page batch-page"' in batch_print.text
    assert str(approved_data.get("estimate_no") or "") in batch_print.text
    assert str(second_estimate.get("estimate_no") or "") in batch_print.text

    request = _create_request(
        contractor_headers,  # type: ignore[arg-type]
        project_code=project_code,
        discipline_code=discipline_code,
        organization_id=contractor_org_id,
        organization_contract_id=contract_id,
    )
    request_id = int(request.get("id") or 0)
    warnings = request.get("estimate_warnings") or []
    warning_types = {row.get("warning_type") for row in warnings}
    assert "EXCEEDS_APPROVED_ESTIMATE" in warning_types
    assert "NO_APPROVED_ESTIMATE" in warning_types

    submitted_request = client.post(
        f"/api/v1/material-requests/{request_id}/submit",
        json={"note": "warning should not block"},
        headers=contractor_headers,  # type: ignore[arg-type]
    )
    assert submitted_request.status_code == 200, submitted_request.text
    submitted_data = submitted_request.json().get("data") or {}
    assert submitted_data.get("status_code") == "SUBMITTED"
    assert submitted_data.get("estimate_warnings")

    with SessionLocal() as db:
        saved = db.query(MaterialEstimate).filter(MaterialEstimate.id == estimate_id).first()
        assert saved is not None
        assert saved.status_code == "APPROVED"
        saved_item = db.query(MaterialEstimateItem).filter(MaterialEstimateItem.estimate_id == estimate_id).first()
        assert saved_item is not None
        assert saved_item.approved_quantity == 8


def test_material_estimate_summary_report_aggregates_sources() -> None:
    _require_material_estimate_schema()
    _ensure_material_catalog_items()
    admin = admin_headers(client)
    project_code, discipline_code = ensure_project_discipline(client, admin)
    contractor = _create_org_user(org_type="contractor", project_code=project_code, discipline_code=discipline_code)
    consultant = _create_org_user(org_type="consultant", project_code=project_code, discipline_code=discipline_code)
    contractor_headers = contractor["headers"]  # type: ignore[assignment]
    consultant_headers = consultant["headers"]  # type: ignore[assignment]
    contractor_org_id = int(contractor["organization_id"])
    consultant_org_id = int(consultant["organization_id"])
    contract_id = _ensure_contract(contractor_org_id)
    _ensure_site_log_route(
        contractor_org_id=contractor_org_id,
        consultant_org_id=consultant_org_id,
        project_code=project_code,
        organization_contract_id=contract_id,
    )

    estimate_numbers: list[str] = []
    for estimated, approved_qty, block in [(10, 8, "A"), (20, 12, "B")]:
        created = client.post(
            "/api/v1/material-estimates/create",
            json={
                "priority": "NORMAL",
                "project_code": project_code,
                "organization_id": contractor_org_id,
                "organization_contract_id": contract_id,
                "items": [
                    {
                        "material_code": "REB-20",
                        "category": "Civil",
                        "main_group": "Concrete",
                        "technical_specs": "A3 ribbed",
                        "unit": "ton",
                        "estimated_quantity": estimated,
                        "usage_block": block,
                    }
                ],
            },
            headers=contractor_headers,  # type: ignore[arg-type]
        )
        assert created.status_code == 200, created.text
        data = created.json().get("data") or {}
        estimate_id = int(data.get("id") or 0)
        estimate_numbers.append(str(data.get("estimate_no") or ""))
        submitted = client.post(
            f"/api/v1/material-estimates/{estimate_id}/submit",
            json={"note": "submit for summary"},
            headers=contractor_headers,  # type: ignore[arg-type]
        )
        assert submitted.status_code == 200, submitted.text
        item_id = int((submitted.json().get("data", {}).get("items") or [])[0]["id"])
        approved = client.post(
            f"/api/v1/material-estimates/{estimate_id}/approve",
            json={"items": [{"id": item_id, "approved_quantity": approved_qty}]},
            headers=consultant_headers,  # type: ignore[arg-type]
        )
        assert approved.status_code == 200, approved.text

    summary = client.get(
        f"/api/v1/material-estimates/reports/summary?module_key=consultant&status_code=APPROVED&project_code={project_code}",
        headers=consultant_headers,  # type: ignore[arg-type]
    )
    assert summary.status_code == 200, summary.text
    rows = summary.json().get("data") or []
    row = next(item for item in rows if item.get("material_code") == "REB-20")
    assert row.get("material_title") == "Rebar size 20"
    assert row.get("category") == "Civil"
    assert row.get("main_group") == "Concrete"
    assert row.get("technical_specs") == "A3 ribbed"
    assert row.get("estimated_quantity_total") == 30
    assert row.get("approved_quantity_total") == 20
    assert row.get("estimate_count") == 2
    assert set(estimate_numbers).issubset(set(str(row.get("source_estimate_numbers") or "").split("، ")))
    assert len(row.get("source_estimates") or []) == 2

    csv_response = client.get(
        f"/api/v1/material-estimates/reports/summary.csv?module_key=consultant&status_code=APPROVED&project_code={project_code}",
        headers=consultant_headers,  # type: ignore[arg-type]
    )
    assert csv_response.status_code == 200, csv_response.text
    assert "text/csv" in csv_response.headers.get("content-type", "")
    csv_header = csv_response.text.splitlines()[0].lstrip("\ufeff").split(",")
    assert csv_header[:5] == ["material_code", "material_title", "category", "main_group", "technical_specs"]
    assert "source_estimate_numbers" in csv_response.text
