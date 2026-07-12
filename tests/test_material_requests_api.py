from __future__ import annotations

import re
from datetime import datetime, timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import inspect

from app.core.security import get_password_hash
from app.db.models import (
    Block,
    Level,
    Organization,
    OrganizationApprovalRoute,
    OrganizationContract,
    ReviewResult,
    SiteLog,
    SiteLogActivityCatalog,
    SiteLogLocationCatalog,
    SiteLogMaterialCatalog,
    SiteLogMaterialRow,
    User,
    UserDisciplineScope,
    UserProjectScope,
)
from app.db.session import SessionLocal
from app.main import app
from tests.site_logs_helpers import admin_headers, ensure_project_discipline


client = TestClient(app)


def _require_material_request_schema() -> None:
    with SessionLocal() as db:
        inspector = inspect(db.get_bind())
        required = {
            "material_requests",
            "material_request_items",
            "material_request_sequences",
            "organization_approval_routes",
            "review_results",
        }
        missing = sorted(table for table in required if not inspector.has_table(table))
        if not missing:
            required_columns = {
                "material_requests": {"receipt_note", "receipt_review_note", "receipt_submitted_at", "receipt_confirmed_at"},
                "material_request_items": {"received_quantity", "received_note"},
            }
            column_missing = [
                f"{table}.{column}"
                for table, columns in required_columns.items()
                for column in sorted(columns - {col["name"] for col in inspector.get_columns(table)})
            ]
            if column_missing:
                missing.extend(column_missing)
    if missing:
        pytest.skip(f"material request workflow schema is not migrated in this database: {', '.join(missing)}")
    _ensure_review_results()


def _login(email: str, password: str) -> dict[str, str]:
    res = client.post(
        "/api/v1/auth/login",
        data={"username": email, "password": password},
        headers={"content-type": "application/x-www-form-urlencoded"},
    )
    assert res.status_code == 200, res.text
    token = str(res.json().get("access_token") or "").strip()
    assert token
    return {"Authorization": f"Bearer {token}"}


def _create_org_user(
    *,
    org_type: str,
    project_code: str,
    discipline_code: str,
    role: str = "user",
) -> dict[str, object]:
    key = uuid4().hex[:8]
    email = f"mat_req_{org_type}_{key}@mdr.local"
    password = f"Pwd!{key}123"
    with SessionLocal() as db:
        org = Organization(
            code=f"MR_{org_type[:3].upper()}_{key}".upper(),
            name=f"{org_type.title()} {key}",
            org_type=org_type,
            is_active=True,
        )
        db.add(org)
        db.flush()
        db.add(
            User(
                email=email,
                hashed_password=get_password_hash(password),
                full_name=f"Material {org_type.title()} {key}",
                role=role,
                organization_id=int(org.id),
                organization_role="manager",
                is_active=True,
            )
        )
        db.flush()
        user_id = int(db.query(User.id).filter(User.email == email).scalar() or 0)
        db.add(UserProjectScope(user_id=user_id, project_code=str(project_code).upper()))
        db.add(UserDisciplineScope(user_id=user_id, discipline_code=str(discipline_code).upper()))
        db.commit()
        org_id = int(org.id)
    return {"organization_id": org_id, "email": email, "password": password, "headers": _login(email, password)}


def _ensure_contract(organization_id: int) -> int:
    key = uuid4().hex[:8].upper()
    with SessionLocal() as db:
        contract = OrganizationContract(
            organization_id=int(organization_id),
            contract_number=f"MR-CNT-{key}",
            subject=f"Material request contract {key}",
            sort_order=1,
        )
        db.add(contract)
        db.commit()
        return int(contract.id)


def _ensure_review_results() -> None:
    review_results = [
        ("APPROVED", "تایید", 10),
        ("APPROVED_AS_NOTED", "تایید مشروط", 20),
        ("REJECTED", "رد / اصلاح شود", 40),
    ]
    with SessionLocal() as db:
        for code, label, sort_order in review_results:
            row = db.query(ReviewResult).filter(ReviewResult.code == code).first()
            if row is None:
                row = ReviewResult(code=code)
                db.add(row)
            row.label = label
            row.sort_order = sort_order
            row.is_active = True
        db.commit()


def _ensure_material_catalog_items() -> None:
    materials = [
        ("REB-20", "Rebar size 20", "Civil", "Concrete", "ton", 1),
        ("CEM-01", "Cement type 2", "Civil", "Concrete", "bag", 2),
    ]
    with SessionLocal() as db:
        for code, label, category, main_group, unit, sort_order in materials:
            row = db.query(SiteLogMaterialCatalog).filter(SiteLogMaterialCatalog.code == code).first()
            if row is None:
                row = SiteLogMaterialCatalog(code=code)
                db.add(row)
            row.label = label
            row.category = category
            row.main_group = main_group
            row.subgroup = None
            row.unit = unit
            row.sort_order = sort_order
            row.is_active = True
        db.commit()


def _ensure_project_location_catalog(project_code: str) -> tuple[str, str]:
    project_key = str(project_code).upper()
    block_code = "A"
    location_code = "A"
    location_label = "Location A"
    activity_floor = f"MR-ACT-FLR-{uuid4().hex[:6].upper()}"
    activity_code = f"MR-ACT-{uuid4().hex[:6].upper()}"
    with SessionLocal() as db:
        location = (
            db.query(SiteLogLocationCatalog)
            .filter(
                SiteLogLocationCatalog.project_code == project_key,
                SiteLogLocationCatalog.code == location_code,
            )
            .first()
        )
        if location is None:
            db.add(
                SiteLogLocationCatalog(
                    project_code=project_key,
                    code=location_code,
                    label=location_label,
                    sort_order=1,
                    is_active=True,
                )
            )
        block = (
            db.query(Block)
            .filter(
                Block.project_code == project_key,
                Block.code == block_code,
            )
            .first()
        )
        if block is None:
            block = Block(
                project_code=project_key,
                code=block_code,
            )
            db.add(block)
        block.name_e = "Block A"
        block.name_p = None
        block.sort_order = 1
        block.is_active = True
        activity = (
            db.query(SiteLogActivityCatalog)
            .filter(
                SiteLogActivityCatalog.project_code == project_key,
                SiteLogActivityCatalog.activity_code == activity_code,
            )
            .first()
        )
        if activity is None:
            db.add(
                SiteLogActivityCatalog(
                    project_code=project_key,
                    activity_code=activity_code,
                    activity_title=f"Activity {activity_code}",
                    floor=activity_floor,
                    work_package="WP-CIV-01",
                    sort_order=1,
                    is_active=True,
                )
            )
        row_floor = f"MR-L2-{uuid4().hex[:4].upper()}"
        site_log = SiteLog(
            log_no=f"{project_key}-MR-FLOOR-{uuid4().hex[:8].upper()}",
            log_type="DAILY",
            project_code=project_key,
            discipline_code=None,
            log_date=datetime.utcnow(),
            work_status="ACTIVE",
            status_code="DRAFT",
        )
        db.add(site_log)
        db.flush()
        db.add(
            SiteLogMaterialRow(
                site_log_id=int(site_log.id),
                material_code="REB-20",
                title="Floor source material",
                consumption_floor=row_floor,
                sort_order=1,
            )
        )
        db.commit()
    return activity_floor, row_floor


def _ensure_official_level() -> str:
    level_code = f"MRL{uuid4().hex[:6].upper()}"
    with SessionLocal() as db:
        row = db.query(Level).filter(Level.code == level_code).first()
        if row is None:
            row = Level(code=level_code)
            db.add(row)
        row.name_e = f"Material Request Level {level_code}"
        row.name_p = f"سطح درخواست مصالح {level_code}"
        row.sort_order = 9000
        db.commit()
    return level_code


def _ensure_site_log_route(
    *,
    contractor_org_id: int,
    consultant_org_id: int,
    project_code: str,
    organization_contract_id: int | None = None,
    applies_to_site_log: bool = True,
    applies_to_permit_qc: bool = True,
) -> None:
    with SessionLocal() as db:
        db.add(
            OrganizationApprovalRoute(
                contractor_org_id=int(contractor_org_id),
                approver_org_id=int(consultant_org_id),
                project_code=str(project_code).upper(),
                organization_contract_id=organization_contract_id,
                applies_to_site_log=applies_to_site_log,
                applies_to_permit_qc=applies_to_permit_qc,
                is_default=True,
                is_active=True,
                sort_order=1,
            )
        )
        db.commit()


def _create_request(
    headers: dict[str, str],
    *,
    project_code: str,
    discipline_code: str | None,
    organization_id: int,
    organization_contract_id: int | None,
    request_kind: str = "ISSUE_TO_CONTRACTOR",
    include_warehouse: bool = True,
) -> dict[str, object]:
    _ensure_material_catalog_items()
    need_by = (datetime.utcnow() + timedelta(days=7)).strftime("%Y-%m-%dT00:00:00")
    payload = {
        "request_kind": request_kind,
        "priority": "HIGH",
        "project_code": project_code,
        "discipline_code": discipline_code,
        "organization_id": organization_id,
        "organization_contract_id": organization_contract_id,
        "warehouse_name": "Employer Warehouse A" if include_warehouse else None,
        "site_block": "Tower A - Level 2",
        "category": "Civil",
        "main_group": "Concrete",
        "subgroup": "Rebar",
        "contractor_note": "Need materials for next work front",
        "attachment_checks": ["datasheet", "spec_compliance"],
        "items": [
            {
                "material_code": "REB-20",
                "technical_specs": "A3 ribbed",
                "unit": "ton",
                "requested_quantity": 12.5,
                "need_by_date": need_by,
                "usage_block": "A",
                "usage_location": "Location A",
                "work_package": "L1",
                "sort_order": 0,
            },
            {
                "material_code": "CEM-01",
                "technical_specs": "Bulk",
                "unit": "bag",
                "requested_quantity": 200,
                "need_by_date": need_by,
                "usage_block": "A",
                "usage_location": "Location A",
                "work_package": "L1",
                "sort_order": 1,
            },
        ],
    }
    res = client.post("/api/v1/material-requests/create", json=payload, headers=headers)
    assert res.status_code == 200, res.text
    data = res.json().get("data") or {}
    assert data.get("status_code") == "DRAFT"
    return data


def test_material_requests_core_workflow_and_role_guards() -> None:
    _require_material_request_schema()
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

    draft = _create_request(
        contractor_headers,  # type: ignore[arg-type]
        project_code=project_code,
        discipline_code=discipline_code,
        organization_id=contractor_org_id,
        organization_contract_id=contract_id,
    )
    request_id = int(draft.get("id") or 0)
    assert request_id > 0
    assert int(draft.get("approver_org_id") or 0) == consultant_org_id
    assert int(draft.get("organization_contract_id") or 0) == contract_id
    assert draft.get("contract_number")

    contractor_respond = client.post(
        f"/api/v1/material-requests/{request_id}/respond",
        json={"items": []},
        headers=contractor_headers,  # type: ignore[arg-type]
    )
    assert contractor_respond.status_code == 403, contractor_respond.text

    consultant_edit = client.put(
        f"/api/v1/material-requests/{request_id}",
        json={"contractor_note": "consultant should not edit draft"},
        headers=consultant_headers,  # type: ignore[arg-type]
    )
    assert consultant_edit.status_code == 403, consultant_edit.text

    submit = client.post(
        f"/api/v1/material-requests/{request_id}/submit",
        json={"note": "submitted for review"},
        headers=contractor_headers,  # type: ignore[arg-type]
    )
    assert submit.status_code == 200, submit.text
    assert submit.json().get("data", {}).get("status_code") == "SUBMITTED"

    missing_return_note = client.post(
        f"/api/v1/material-requests/{request_id}/return",
        json={"note": ""},
        headers=consultant_headers,  # type: ignore[arg-type]
    )
    assert missing_return_note.status_code == 400, missing_return_note.text

    returned = client.post(
        f"/api/v1/material-requests/{request_id}/return",
        json={"note": "Please clarify storage location."},
        headers=consultant_headers,  # type: ignore[arg-type]
    )
    assert returned.status_code == 200, returned.text
    assert returned.json().get("data", {}).get("status_code") == "RETURNED"

    update = client.put(
        f"/api/v1/material-requests/{request_id}",
        json={"contractor_note": "Clarified requested quantities and usage note."},
        headers=contractor_headers,  # type: ignore[arg-type]
    )
    assert update.status_code == 200, update.text
    assert update.json().get("data", {}).get("contractor_note") == "Clarified requested quantities and usage note."

    resubmit = client.post(
        f"/api/v1/material-requests/{request_id}/submit",
        json={"note": "resubmitted"},
        headers=contractor_headers,  # type: ignore[arg-type]
    )
    assert resubmit.status_code == 200, resubmit.text
    assert resubmit.json().get("data", {}).get("status_code") == "SUBMITTED"

    detail = client.get(f"/api/v1/material-requests/{request_id}", headers=consultant_headers)  # type: ignore[arg-type]
    assert detail.status_code == 200, detail.text
    items = detail.json().get("data", {}).get("items") or []
    assert len(items) == 2
    assert items[0].get("standard_description") == "Rebar size 20"
    assert items[0].get("unit") == "ton"
    assert items[0].get("usage_block") == "A"
    assert items[0].get("usage_location") == "Location A"
    response_items = [
        {
            "id": int(items[0]["id"]),
            "review_result_code": "APPROVED",
            "approved_quantity": 10.0,
            "review_note": "Issue partial quantity now.",
        },
        {
            "id": int(items[1]["id"]),
            "review_result_code": "REJECTED",
            "review_note": "Not needed for this work front.",
        },
    ]
    responded = client.post(
        f"/api/v1/material-requests/{request_id}/respond",
        json={"reviewer_note": "Partial approval.", "items": response_items},
        headers=consultant_headers,  # type: ignore[arg-type]
    )
    assert responded.status_code == 200, responded.text
    responded_data = responded.json().get("data", {})
    assert responded_data.get("status_code") == "RESPONDED"
    assert responded_data.get("review_result_code") == "APPROVED_AS_NOTED"
    responded_items = responded_data.get("items") or []
    assert responded_items[0].get("approved_quantity") == 10.0
    assert responded_items[1].get("approved_quantity") is None

    consultant_receipt_submit = client.post(
        f"/api/v1/material-requests/{request_id}/receipt/submit",
        json={"items": []},
        headers=consultant_headers,  # type: ignore[arg-type]
    )
    assert consultant_receipt_submit.status_code == 403, consultant_receipt_submit.text

    readonly_update = client.put(
        f"/api/v1/material-requests/{request_id}",
        json={"contractor_note": "should fail"},
        headers=contractor_headers,  # type: ignore[arg-type]
    )
    assert readonly_update.status_code == 409, readonly_update.text

    readonly_comment = client.post(
        f"/api/v1/material-requests/{request_id}/comments",
        json={"comment_text": "should fail"},
        headers=contractor_headers,  # type: ignore[arg-type]
    )
    assert readonly_comment.status_code == 409, readonly_comment.text

    rejected_row_receipt = client.post(
        f"/api/v1/material-requests/{request_id}/receipt/save",
        json={"items": [{"id": int(responded_items[1]["id"]), "received_quantity": 1}]},
        headers=contractor_headers,  # type: ignore[arg-type]
    )
    assert rejected_row_receipt.status_code == 400, rejected_row_receipt.text

    receipt_submit = client.post(
        f"/api/v1/material-requests/{request_id}/receipt/submit",
        json={
            "receipt_note": "Warehouse issued more than approved.",
            "items": [
                {
                    "id": int(responded_items[0]["id"]),
                    "received_quantity": 11.5,
                    "received_note": "Delivered from warehouse counter.",
                }
            ],
        },
        headers=contractor_headers,  # type: ignore[arg-type]
    )
    assert receipt_submit.status_code == 200, receipt_submit.text
    receipt_submit_data = receipt_submit.json().get("data", {})
    assert receipt_submit_data.get("status_code") == "RECEIPT_SUBMITTED"
    receipt_items = receipt_submit_data.get("items") or []
    assert receipt_items[0].get("received_quantity") == 11.5
    assert receipt_items[0].get("receipt_variance_type") == "OVER_APPROVED"
    assert receipt_items[0].get("receipt_warning", {}).get("warning_type") == "RECEIVED_OVER_APPROVED"

    contractor_receipt_return = client.post(
        f"/api/v1/material-requests/{request_id}/receipt/return",
        json={"note": "contractor cannot return receipt"},
        headers=contractor_headers,  # type: ignore[arg-type]
    )
    assert contractor_receipt_return.status_code == 403, contractor_receipt_return.text

    missing_receipt_return_note = client.post(
        f"/api/v1/material-requests/{request_id}/receipt/return",
        json={"note": ""},
        headers=consultant_headers,  # type: ignore[arg-type]
    )
    assert missing_receipt_return_note.status_code == 400, missing_receipt_return_note.text

    receipt_return = client.post(
        f"/api/v1/material-requests/{request_id}/receipt/return",
        json={"note": "Please correct the received quantity evidence."},
        headers=consultant_headers,  # type: ignore[arg-type]
    )
    assert receipt_return.status_code == 200, receipt_return.text
    assert receipt_return.json().get("data", {}).get("status_code") == "RECEIPT_RETURNED"

    receipt_resubmit = client.post(
        f"/api/v1/material-requests/{request_id}/receipt/submit",
        json={
            "receipt_note": "Corrected warehouse receipt.",
            "items": [{"id": int(responded_items[0]["id"]), "received_quantity": 9.5}],
        },
        headers=contractor_headers,  # type: ignore[arg-type]
    )
    assert receipt_resubmit.status_code == 200, receipt_resubmit.text
    assert receipt_resubmit.json().get("data", {}).get("status_code") == "RECEIPT_SUBMITTED"
    assert receipt_resubmit.json().get("data", {}).get("items", [])[0].get("receipt_variance_type") == "UNDER_APPROVED"

    receipt_confirm = client.post(
        f"/api/v1/material-requests/{request_id}/receipt/confirm",
        json={"note": "Final receipt confirmed."},
        headers=consultant_headers,  # type: ignore[arg-type]
    )
    assert receipt_confirm.status_code == 200, receipt_confirm.text
    receipt_confirm_data = receipt_confirm.json().get("data", {})
    assert receipt_confirm_data.get("status_code") == "RECEIPT_CONFIRMED"
    assert receipt_confirm_data.get("receipt_confirmed_at")
    assert receipt_confirm_data.get("items", [])[0].get("received_quantity") == 9.5

    receipt_report = client.get(
        f"/api/v1/material-requests/list-items?module_key=contractor&q={responded_data.get('request_no')}",
        headers=contractor_headers,  # type: ignore[arg-type]
    )
    assert receipt_report.status_code == 200, receipt_report.text
    receipt_report_rows = [
        row for row in receipt_report.json().get("data") or [] if int(row.get("request_id") or 0) == request_id
    ]
    assert any(row.get("received_quantity") == 9.5 for row in receipt_report_rows)
    assert any(row.get("receipt_confirmed_at") for row in receipt_report_rows)

    rejected_draft = _create_request(
        contractor_headers,  # type: ignore[arg-type]
        project_code=project_code,
        discipline_code=discipline_code,
        organization_id=contractor_org_id,
        organization_contract_id=contract_id,
    )
    rejected_id = int(rejected_draft.get("id") or 0)
    rejected_submit = client.post(
        f"/api/v1/material-requests/{rejected_id}/submit",
        json={"note": "submitted for full rejection"},
        headers=contractor_headers,  # type: ignore[arg-type]
    )
    assert rejected_submit.status_code == 200, rejected_submit.text
    rejected_detail = client.get(f"/api/v1/material-requests/{rejected_id}", headers=consultant_headers)  # type: ignore[arg-type]
    rejected_items = rejected_detail.json().get("data", {}).get("items") or []
    rejected_response = client.post(
        f"/api/v1/material-requests/{rejected_id}/respond",
        json={
            "items": [
                {"id": int(item["id"]), "review_result_code": "REJECTED", "review_note": "Rejected."}
                for item in rejected_items
            ]
        },
        headers=consultant_headers,  # type: ignore[arg-type]
    )
    assert rejected_response.status_code == 200, rejected_response.text
    assert rejected_response.json().get("data", {}).get("review_result_code") == "REJECTED"
    rejected_receipt = client.post(
        f"/api/v1/material-requests/{rejected_id}/receipt/submit",
        json={"items": []},
        headers=contractor_headers,  # type: ignore[arg-type]
    )
    assert rejected_receipt.status_code == 409, rejected_receipt.text

    print_preview = client.get(
        f"/api/v1/material-requests/{request_id}/print-preview",
        headers=contractor_headers,  # type: ignore[arg-type]
    )
    assert print_preview.status_code == 200, print_preview.text
    assert "text/html" in (print_preview.headers.get("content-type") or "").lower()
    assert "فرم درخواست مصالح" in print_preview.text
    assert "بالا" in print_preview.text
    assert "HIGH" not in print_preview.text
    assert 'class="screen-toolbar"' in print_preview.text
    assert "دانلود PDF" in print_preview.text
    assert 'class="print-running-header"' in print_preview.text
    assert 'class="print-running-footer"' in print_preview.text
    assert 'class="items-table"' in print_preview.text
    assert 'class="section items-section"' in print_preview.text
    assert 'class="section signature-section"' in print_preview.text
    assert "thead { display:table-header-group; }" in print_preview.text
    assert "<colgroup>" in print_preview.text
    assert 'class="col-name"' in print_preview.text
    assert 'class="col-spec"' in print_preview.text
    assert re.search(r"14\d{2}/\d{2}/\d{2}", print_preview.text)
    assert "\u0641\u0631\u0645 \u062f\u0631\u062e\u0648\u0627\u0633\u062a \u0645\u0635\u0627\u0644\u062d \u067e\u06cc\u0645\u0627\u0646\u06a9\u0627\u0631 \u062c\u0647\u062a \u062a\u0627\u06cc\u06cc\u062f \u0646\u0627\u0638\u0631" not in print_preview.text
    assert '<div class="sig-title">\u067e\u06cc\u0645\u0627\u0646\u06a9\u0627\u0631</div>' in print_preview.text
    assert '<div class="sig-title">\u0645\u0634\u0627\u0648\u0631</div>' in print_preview.text
    assert '<div class="sig-title">\u06a9\u0627\u0631\u0641\u0631\u0645\u0627</div>' in print_preview.text
    assert '<div class="sig-date">\u062a\u0627\u0631\u06cc\u062e:</div>' in print_preview.text
    assert "\u0645\u0647\u0631 / \u0627\u0645\u0636\u0627" in print_preview.text
    assert "\u0628\u0644\u0648\u06a9 / \u0637\u0628\u0642\u0647 \u0645\u0635\u0631\u0641" in print_preview.text
    assert "\u0646\u0638\u0631 \u0631\u062f\u06cc\u0641" in print_preview.text
    assert "\u0646\u062a\u06cc\u062c\u0647 \u06a9\u0644\u06cc \u0628\u0631\u0631\u0633\u06cc" in print_preview.text
    assert "\u062a\u0648\u0636\u06cc\u062d\u0627\u062a \u06a9\u0644\u06cc \u0646\u0627\u0638\u0631" in print_preview.text
    assert 'class="inventory-note"' in print_preview.text
    assert "یادآوری کنترل موجودی" in print_preview.text
    assert "موجودی انبار و اقلام قابل تخصیص پروژه باید بررسی شود" in print_preview.text
    assert "Location A" not in print_preview.text
    assert "تایید کارگاه پیمانکار" not in print_preview.text


def test_material_request_respond_returns_400_when_review_result_reference_is_missing() -> None:
    _require_material_request_schema()
    admin = admin_headers(client)
    project_code, discipline_code = ensure_project_discipline(client, admin)
    _ensure_project_location_catalog(project_code)
    contractor = _create_org_user(org_type="contractor", project_code=project_code, discipline_code=discipline_code)
    consultant = _create_org_user(org_type="consultant", project_code=project_code, discipline_code=discipline_code)
    contractor_headers = contractor["headers"]  # type: ignore[assignment]
    consultant_headers = consultant["headers"]  # type: ignore[assignment]
    contractor_org_id = int(contractor["organization_id"])
    consultant_org_id = int(consultant["organization_id"])
    _ensure_site_log_route(
        contractor_org_id=contractor_org_id,
        consultant_org_id=consultant_org_id,
        project_code=project_code,
    )

    draft = _create_request(
        contractor_headers,  # type: ignore[arg-type]
        project_code=project_code,
        discipline_code=discipline_code,
        organization_id=contractor_org_id,
        organization_contract_id=None,
    )
    request_id = int(draft.get("id") or 0)
    submit = client.post(
        f"/api/v1/material-requests/{request_id}/submit",
        json={"note": "submitted for review"},
        headers=contractor_headers,  # type: ignore[arg-type]
    )
    assert submit.status_code == 200, submit.text
    detail = client.get(f"/api/v1/material-requests/{request_id}", headers=consultant_headers)  # type: ignore[arg-type]
    assert detail.status_code == 200, detail.text
    items = detail.json().get("data", {}).get("items") or []
    assert items

    with SessionLocal() as db:
        row = db.query(ReviewResult).filter(ReviewResult.code == "APPROVED_AS_NOTED").first()
        assert row is not None
        row.is_active = False
        db.commit()

    try:
        response_items = [
            {
                "id": int(item["id"]),
                "review_result_code": "APPROVED_AS_NOTED",
                "approved_quantity": float(item.get("requested_quantity") or 1),
            }
            for item in items
        ]
        responded = client.post(
            f"/api/v1/material-requests/{request_id}/respond",
            json={"reviewer_note": "Conditional approval.", "items": response_items},
            headers=consultant_headers,  # type: ignore[arg-type]
        )
        assert responded.status_code == 400, responded.text
        assert "review_results" in responded.text
    finally:
        _ensure_review_results()


def test_material_request_submit_allows_simple_delivery_and_still_requires_route() -> None:
    _require_material_request_schema()
    admin = admin_headers(client)
    project_code, discipline_code = ensure_project_discipline(client, admin)
    activity_floor, row_floor = _ensure_project_location_catalog(project_code)
    official_level = _ensure_official_level()
    contractor = _create_org_user(org_type="contractor", project_code=project_code, discipline_code=discipline_code)
    consultant = _create_org_user(org_type="consultant", project_code=project_code, discipline_code=discipline_code)
    contractor_headers = contractor["headers"]  # type: ignore[assignment]
    contractor_org_id = int(contractor["organization_id"])
    consultant_org_id = int(consultant["organization_id"])
    _ensure_site_log_route(
        contractor_org_id=contractor_org_id,
        consultant_org_id=consultant_org_id,
        project_code=project_code,
    )

    catalog = client.get("/api/v1/material-requests/catalog?module_key=contractor", headers=contractor_headers)  # type: ignore[arg-type]
    assert catalog.status_code == 200, catalog.text
    kind_labels = {row.get("code"): row.get("label") for row in catalog.json().get("request_kinds") or []}
    assert kind_labels.get("ISSUE_TO_CONTRACTOR")
    assert kind_labels.get("CONTRACTOR_DELIVERY_TO_WAREHOUSE")
    assert kind_labels.get("ISSUE_TO_CONTRACTOR") != kind_labels.get("CONTRACTOR_DELIVERY_TO_WAREHOUSE")
    locations = catalog.json().get("locations") or []
    blocks = catalog.json().get("blocks") or []
    floors = catalog.json().get("floors") or []
    assert any(
        str(row.get("project_code") or "").upper() == str(project_code).upper()
        and row.get("code") == "A"
        and row.get("label")
        for row in blocks
    )
    assert any(
        str(row.get("project_code") or "").upper() == str(project_code).upper()
        and row.get("label") == "Location A"
        for row in locations
    )
    assert any(str(row.get("project_code") or "").upper() == str(project_code).upper() and row.get("value") == official_level for row in floors)
    assert not any(str(row.get("project_code") or "").upper() == str(project_code).upper() and row.get("value") == activity_floor for row in floors)
    assert not any(str(row.get("project_code") or "").upper() == str(project_code).upper() and row.get("value") == row_floor for row in floors)

    no_discipline_draft = _create_request(
        contractor_headers,  # type: ignore[arg-type]
        project_code=project_code,
        discipline_code=None,
        organization_id=contractor_org_id,
        organization_contract_id=None,
        request_kind="ISSUE_TO_CONTRACTOR",
        include_warehouse=False,
    )
    no_discipline_id = int(no_discipline_draft.get("id") or 0)
    assert no_discipline_id > 0
    assert no_discipline_draft.get("discipline_code") is None
    scoped_list = client.get("/api/v1/material-requests/list?module_key=contractor", headers=contractor_headers)  # type: ignore[arg-type]
    assert scoped_list.status_code == 200, scoped_list.text
    scoped_rows = scoped_list.json().get("data") or []
    assert any(int(row.get("id") or 0) == no_discipline_id for row in scoped_rows)
    scoped_target = next(row for row in scoped_rows if int(row.get("id") or 0) == no_discipline_id)
    assert "REB-20" in str(scoped_target.get("item_summary") or "")
    assert "CEM-01" in str(scoped_target.get("item_summary") or "")
    assert len(scoped_target.get("item_summary_rows") or []) == 2
    item_report = client.get(
        f"/api/v1/material-requests/list-items?module_key=contractor&project_code={project_code}&q={no_discipline_draft.get('request_no')}",
        headers=contractor_headers,  # type: ignore[arg-type]
    )
    assert item_report.status_code == 200, item_report.text
    item_rows = item_report.json().get("data") or []
    target_items = [row for row in item_rows if int(row.get("request_id") or 0) == no_discipline_id]
    assert {row.get("material_code") for row in target_items} == {"REB-20", "CEM-01"}
    assert all(row.get("item_id") for row in target_items)
    assert all(row.get("request_no") == no_discipline_draft.get("request_no") for row in target_items)
    assert any(row.get("unit") == "ton" and float(row.get("requested_quantity") or 0) == 12.5 for row in target_items)
    assert any(row.get("unit") == "bag" and float(row.get("requested_quantity") or 0) == 200 for row in target_items)

    delivery = _create_request(
        contractor_headers,  # type: ignore[arg-type]
        project_code=project_code,
        discipline_code=discipline_code,
        organization_id=contractor_org_id,
        organization_contract_id=None,
        request_kind="CONTRACTOR_DELIVERY_TO_WAREHOUSE",
        include_warehouse=False,
    )
    delivery_id = int(delivery.get("id") or 0)
    submit_delivery = client.post(
        f"/api/v1/material-requests/{delivery_id}/submit",
        json={"note": "warehouse delivery"},
        headers=contractor_headers,  # type: ignore[arg-type]
    )
    assert submit_delivery.status_code == 200, submit_delivery.text
    assert submit_delivery.json().get("data", {}).get("status_code") == "SUBMITTED"
    delivery_receipt = client.post(
        f"/api/v1/material-requests/{delivery_id}/receipt/submit",
        json={"items": []},
        headers=contractor_headers,  # type: ignore[arg-type]
    )
    assert delivery_receipt.status_code == 409, delivery_receipt.text

    no_route_contractor = _create_org_user(org_type="contractor", project_code=project_code, discipline_code=discipline_code)
    no_route_headers = no_route_contractor["headers"]  # type: ignore[assignment]
    no_route_org_id = int(no_route_contractor["organization_id"])
    no_route = _create_request(
        no_route_headers,  # type: ignore[arg-type]
        project_code=project_code,
        discipline_code=discipline_code,
        organization_id=no_route_org_id,
        organization_contract_id=None,
    )
    no_route_submit = client.post(
        f"/api/v1/material-requests/{int(no_route.get('id') or 0)}/submit",
        json={"note": "missing route"},
        headers=no_route_headers,  # type: ignore[arg-type]
    )
    assert no_route_submit.status_code == 400, no_route_submit.text
    assert "approval route" in no_route_submit.text


def test_material_request_catalog_returns_all_active_material_rows_for_dependent_dropdowns() -> None:
    _require_material_request_schema()
    admin = admin_headers(client)
    prefix = f"MR-LIMIT-{uuid4().hex[:6].upper()}"
    tail_code = f"{prefix}-MEC-TAIL"
    with SessionLocal() as db:
        for index in range(1001):
            db.add(
                SiteLogMaterialCatalog(
                    code=f"{prefix}-ABN-{index:04d}",
                    label=f"Limit test civil material {index}",
                    category="ابنیه",
                    main_group="گروه تست ابنیه",
                    unit="عدد",
                    sort_order=200000 + index,
                    is_active=True,
                )
            )
        db.add(
            SiteLogMaterialCatalog(
                code=tail_code,
                label="Limit test mechanical material",
                category="مکانیک",
                main_group="گروه تست مکانیک",
                unit="مترطول",
                sort_order=201500,
                is_active=True,
            )
        )
        db.commit()

    try:
        catalog = client.get("/api/v1/material-requests/catalog?module_key=contractor", headers=admin)
        assert catalog.status_code == 200, catalog.text
        material_rows = catalog.json().get("material_catalog") or []
        rows_by_code = {str(row.get("code") or ""): row for row in material_rows}
        assert tail_code in rows_by_code
        assert rows_by_code[f"{prefix}-ABN-0000"].get("unit") == "\u0639\u062f\u062f"
        assert rows_by_code[tail_code].get("unit") == "\u0645\u062a\u0631\u0637\u0648\u0644"
        prefixed_categories = {
            str(row.get("category") or "")
            for code, row in rows_by_code.items()
            if code.startswith(prefix)
        }
        assert {"ابنیه", "مکانیک"}.issubset(prefixed_categories)
    finally:
        with SessionLocal() as db:
            db.query(SiteLogMaterialCatalog).filter(SiteLogMaterialCatalog.code.like(f"{prefix}%")).delete(
                synchronize_session=False
            )
            db.commit()


def test_material_request_uses_forms_permit_route_for_consultant_queue() -> None:
    _require_material_request_schema()
    admin = admin_headers(client)
    project_code, discipline_code = ensure_project_discipline(client, admin)
    _ensure_project_location_catalog(project_code)
    contractor = _create_org_user(org_type="contractor", project_code=project_code, discipline_code=discipline_code)
    consultant = _create_org_user(org_type="consultant", project_code=project_code, discipline_code=discipline_code)
    contractor_headers = contractor["headers"]  # type: ignore[assignment]
    consultant_headers = consultant["headers"]  # type: ignore[assignment]
    contractor_org_id = int(contractor["organization_id"])
    consultant_org_id = int(consultant["organization_id"])
    _ensure_site_log_route(
        contractor_org_id=contractor_org_id,
        consultant_org_id=consultant_org_id,
        project_code=project_code,
        applies_to_site_log=False,
        applies_to_permit_qc=True,
    )

    draft = _create_request(
        contractor_headers,  # type: ignore[arg-type]
        project_code=project_code,
        discipline_code=discipline_code,
        organization_id=contractor_org_id,
        organization_contract_id=None,
    )
    assert int(draft.get("approver_org_id") or 0) == consultant_org_id
    request_id = int(draft.get("id") or 0)
    submit = client.post(
        f"/api/v1/material-requests/{request_id}/submit",
        json={"note": "submitted through forms route"},
        headers=contractor_headers,  # type: ignore[arg-type]
    )
    assert submit.status_code == 200, submit.text

    consultant_queue = client.get(
        "/api/v1/material-requests/list?module_key=consultant",
        headers=consultant_headers,  # type: ignore[arg-type]
    )
    assert consultant_queue.status_code == 200, consultant_queue.text
    rows = consultant_queue.json().get("data") or []
    assert any(int(row.get("id") or 0) == request_id for row in rows)


def test_material_request_rejects_items_outside_material_catalog() -> None:
    _require_material_request_schema()
    admin = admin_headers(client)
    project_code, discipline_code = ensure_project_discipline(client, admin)
    _ensure_project_location_catalog(project_code)
    contractor = _create_org_user(org_type="contractor", project_code=project_code, discipline_code=discipline_code)
    contractor_headers = contractor["headers"]  # type: ignore[assignment]
    contractor_org_id = int(contractor["organization_id"])
    unknown_material_code = f"MR-NO-CAT-{uuid4().hex[:6].upper()}"

    res = client.post(
        "/api/v1/material-requests/create",
        json={
            "request_kind": "ISSUE_TO_CONTRACTOR",
            "priority": "NORMAL",
            "project_code": project_code,
            "discipline_code": discipline_code,
            "organization_id": contractor_org_id,
            "site_block": "Tower A",
            "items": [
                {
                    "material_code": unknown_material_code,
                    "requested_quantity": 1,
                    "sort_order": 0,
                }
            ],
        },
        headers=contractor_headers,  # type: ignore[arg-type]
    )
    assert res.status_code == 400, res.text
    assert "catalog" in res.text.lower()
