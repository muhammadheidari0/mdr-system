from __future__ import annotations

from io import BytesIO
from uuid import uuid4

from fastapi.testclient import TestClient
from openpyxl import Workbook, load_workbook

from app.main import app
from tests.site_logs_helpers import admin_headers, ensure_project_discipline


client = TestClient(app)


def _create_contract(headers: dict[str, str], project_code: str) -> tuple[int, int, str]:
    org_code = f"BOQORG{uuid4().hex[:6].upper()}"
    response = client.post(
        "/api/v1/settings/organizations/upsert",
        json={
            "code": org_code,
            "name": f"BOQ Test Organization {org_code}",
            "org_type": "contractor",
            "is_active": True,
            "contracts": [
                {
                    "contract_number": f"BOQ-CNT-{uuid4().hex[:5].upper()}",
                    "subject": "BOQ scoped contract",
                    "project_code": project_code,
                }
            ],
        },
        headers=headers,
    )
    assert response.status_code == 200, response.text
    item = response.json().get("item") or {}
    organization_id = int(item.get("id") or 0)
    contract_id = int((item.get("contracts") or [{}])[0].get("id") or 0)
    assert organization_id > 0
    assert contract_id > 0
    return organization_id, contract_id, org_code


def test_payment_contract_items_crud_and_excel_import_export() -> None:
    admin = admin_headers(client)
    project_code, _discipline_code = ensure_project_discipline(client, admin)
    organization_id, contract_id, org_code = _create_contract(admin, project_code)
    item_code = f"BOQ-{uuid4().hex[:6].upper()}"

    upsert_res = client.post(
        "/api/v1/settings/payment-contract-items/upsert",
        json={
            "project_code": project_code,
            "organization_id": organization_id,
            "organization_contract_id": contract_id,
            "item_code": item_code,
            "title": "Concrete payment BOQ",
            "description": "Initial BOQ row",
            "unit": "m3",
            "contract_quantity": 120.0,
            "unit_rate": 500.0,
            "sort_order": 10,
            "is_active": True,
        },
        headers=admin,
    )
    assert upsert_res.status_code == 200, upsert_res.text
    saved = upsert_res.json().get("item") or {}
    item_id = int(saved.get("id") or 0)
    assert item_id > 0
    assert saved.get("item_code") == item_code
    assert int(saved.get("organization_contract_id") or 0) == contract_id

    list_res = client.get(
        f"/api/v1/settings/payment-contract-items?project_code={project_code}&organization_contract_id={contract_id}&search={item_code}",
        headers=admin,
    )
    assert list_res.status_code == 200, list_res.text
    list_body = list_res.json()
    assert list_body.get("ok") is True
    rows = list_body.get("items") or []
    assert len(rows) == 1
    assert rows[0].get("item_code") == item_code
    assert list_body.get("summary", {}).get("total_contract_amount") == 60000

    no_project_res = client.get(
        f"/api/v1/settings/payment-contract-items?organization_contract_id={contract_id}&search={item_code}",
        headers=admin,
    )
    assert no_project_res.status_code == 200, no_project_res.text
    assert no_project_res.json().get("summary", {}).get("total_contract_amount") is None

    template_res = client.get("/api/v1/settings/payment-contract-items/template", headers=admin)
    assert template_res.status_code == 200, template_res.text
    template_workbook = load_workbook(BytesIO(template_res.content), read_only=True, data_only=True)
    try:
        headers = [template_workbook.active.cell(row=1, column=index).value for index in range(1, 9)]
        assert headers == [
            "item_code",
            "title",
            "unit",
            "contract_quantity",
            "unit_rate",
            "sort_order",
            "is_active",
            "description",
        ]
    finally:
        template_workbook.close()

    export_res = client.get(
        f"/api/v1/settings/payment-contract-items/export?project_code={project_code}&organization_contract_id={contract_id}&search={item_code}",
        headers=admin,
    )
    assert export_res.status_code == 200, export_res.text
    export_workbook = load_workbook(BytesIO(export_res.content), data_only=True)
    try:
        sheet = export_workbook.active
        headers = [sheet.cell(row=1, column=index).value for index in range(1, 7)]
        assert headers == [
            "ردیف فهرست بها",
            "شرح ردیف",
            "مقدار",
            "واحد",
            "بهای واحد برآورد",
            "کد سازمان",
        ]
        assert sheet.sheet_view.rightToLeft is True
        assert sheet.cell(row=2, column=1).value == item_code
        assert sheet.cell(row=2, column=2).value == "Concrete payment BOQ"
        assert sheet.cell(row=2, column=3).value == 120
        assert sheet.cell(row=2, column=4).value == "m3"
        assert sheet.cell(row=2, column=5).value == 500
        assert sheet.cell(row=2, column=6).value == org_code
    finally:
        export_workbook.close()

    import_code = f"BOQ-{uuid4().hex[:6].upper()}"
    long_title_code = f"BOQ-{uuid4().hex[:6].upper()}"
    long_title = (
        "Long imported BOQ title "
        + "for payment work import validation " * 10
    ).strip()
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["item_code", "title", "unit", "contract_quantity", "unit_rate", "sort_order", "is_active", "description"])
    sheet.append([item_code, "Concrete payment BOQ updated", "m3", 130, 525, 15, "yes", "Updated from import"])
    sheet.append([import_code, "Imported steel BOQ", "kg", 2000, 12.5, 20, "فعال", "Imported row"])
    sheet.append([long_title_code, long_title, "m", 10, 100, 25, "فعال", "Long title row"])
    sheet.append(["", "Missing code", "m2", 1, 1, 30, "yes", "Skipped row"])
    buffer = BytesIO()
    workbook.save(buffer)
    workbook.close()
    buffer.seek(0)
    import_file = buffer.getvalue()

    missing_scope_res = client.post(
        "/api/v1/settings/payment-contract-items/import",
        data={"project_code": project_code},
        files={
            "file": (
                "payment_boq.xlsx",
                import_file,
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        },
        headers=admin,
    )
    assert missing_scope_res.status_code == 400, missing_scope_res.text
    assert "organization_id" in missing_scope_res.json().get("detail", "")

    import_res = client.post(
        "/api/v1/settings/payment-contract-items/import",
        data={
            "project_code": project_code,
            "organization_id": str(organization_id),
            "organization_contract_id": str(contract_id),
        },
        files={
            "file": (
                "payment_boq.xlsx",
                import_file,
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        },
        headers=admin,
    )
    assert import_res.status_code == 200, import_res.text
    import_body = import_res.json()
    assert import_body.get("created") == 2
    assert import_body.get("updated") == 1
    assert import_body.get("skipped") == 1
    imported_rows = import_body.get("items") or []
    updated = next((row for row in imported_rows if row.get("item_code") == item_code), None)
    created = next((row for row in imported_rows if row.get("item_code") == import_code), None)
    assert updated is not None
    assert updated.get("title") == "Concrete payment BOQ updated"
    assert updated.get("unit_rate") == 525.0
    assert created is not None
    assert created.get("unit") == "kg"
    long_created = next((row for row in imported_rows if row.get("item_code") == long_title_code), None)
    assert long_created is not None
    assert long_created.get("title") == long_title

    delete_res = client.post(
        "/api/v1/settings/payment-contract-items/delete",
        json={"id": item_id},
        headers=admin,
    )
    assert delete_res.status_code == 200, delete_res.text
    assert (delete_res.json().get("item") or {}).get("is_active") is False

    inactive_res = client.get(
        f"/api/v1/settings/payment-contract-items?project_code={project_code}&organization_contract_id={contract_id}&status=inactive&search={item_code}",
        headers=admin,
    )
    assert inactive_res.status_code == 200, inactive_res.text
    inactive_body = inactive_res.json()
    assert inactive_body.get("summary", {}).get("inactive") == 1
    assert (inactive_body.get("items") or [])[0].get("item_code") == item_code
