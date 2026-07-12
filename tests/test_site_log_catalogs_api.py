from __future__ import annotations

from io import BytesIO
from datetime import datetime
from uuid import uuid4

from fastapi.testclient import TestClient
from openpyxl import Workbook, load_workbook
import pytest
from sqlalchemy import inspect

from app.db.models import (
    Level,
    PermitQcTemplate,
    PermitQcTemplateAssignment,
    SiteLog,
    SiteLogActivityCatalog,
    SiteLogActivityPmsMapping,
)
from app.db.session import SessionLocal
from app.main import app
from tests.site_logs_helpers import (
    admin_headers,
    create_scoped_user_and_login,
    ensure_project_discipline,
)


client = TestClient(app)


def _assert_catalog_schema_ready() -> None:
    with SessionLocal() as db:
        inspector = inspect(db.bind)
        missing = [
            table_name
            for table_name in (
                "site_log_role_catalog",
                "site_log_work_section_catalog",
                "site_log_location_catalog",
                "site_log_equipment_catalog",
                "site_log_material_catalog",
                "site_log_unit_catalog",
                "site_log_equipment_status_catalog",
                "site_log_attachment_type_catalog",
                "site_log_issue_type_catalog",
                "site_log_shift_catalog",
                "site_log_weather_catalog",
                "site_log_activity_catalog",
                "site_log_pms_templates",
                "site_log_pms_template_steps",
                "site_log_activity_pms_mappings",
                "site_log_activity_pms_steps",
            )
            if not inspector.has_table(table_name)
        ]
        activity_columns = set()
        if not missing and inspector.has_table("site_log_activity_catalog"):
            activity_columns = {column["name"] for column in inspector.get_columns("site_log_activity_catalog")}
        location_columns = set()
        if not missing and inspector.has_table("site_log_location_catalog"):
            location_columns = {column["name"] for column in inspector.get_columns("site_log_location_catalog")}
    assert not missing, (
        "Site-log catalog tables are missing in the active database. "
        "Apply site-log catalog migrations through 20260508_0045 before running this test. "
        f"Missing: {', '.join(missing)}"
    )
    assert "work_package" in activity_columns, (
        "site_log_activity_catalog.work_package is missing. "
        "Apply migrations through 20260518_0063 before running this test."
    )
    assert "direction_location" in activity_columns, (
        "site_log_activity_catalog.direction_location is missing. "
        "Apply migrations through 20260624_0093 before running this test."
    )
    assert "floor_code" in location_columns, (
        "site_log_location_catalog.floor_code is missing. "
        "Apply migrations through 20260703_0099 before running this test."
    )


def _upsert_catalog_item(
    headers: dict[str, str],
    *,
    catalog_type: str,
    code: str,
    label: str,
    sort_order: int = 10,
    is_active: bool = True,
    item_id: int | None = None,
    project_code: str | None = None,
    floor_code: str | None = None,
) -> dict[str, object]:
    payload: dict[str, object] = {
        "catalog_type": catalog_type,
        "code": code,
        "label": label,
        "sort_order": sort_order,
        "is_active": is_active,
    }
    if item_id:
        payload["id"] = item_id
    if project_code:
        payload["project_code"] = project_code
    if floor_code:
        payload["floor_code"] = floor_code
    response = client.post(
        "/api/v1/settings/site-log-catalogs/upsert",
        json=payload,
        headers=headers,
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body.get("ok") is True
    return body


def _upsert_activity_catalog_item(
    headers: dict[str, str],
    *,
    project_code: str,
    activity_code: str,
    activity_title: str,
    organization_id: int | None = None,
    organization_contract_id: int | None = None,
    activity_type: str | None = None,
    activity_type_code: str | None = None,
    floor: str | None = None,
    wbs_code: str | None = None,
    work_package: str | None = None,
    default_quantity: float | None = None,
    default_location: str | None = None,
    direction_location: str | None = None,
    default_unit: str | None = None,
    sort_order: int = 10,
    is_active: bool = True,
    item_id: int | None = None,
) -> dict[str, object]:
    payload: dict[str, object] = {
        "project_code": project_code,
        "organization_id": organization_id,
        "organization_contract_id": organization_contract_id,
        "activity_code": activity_code,
        "activity_title": activity_title,
        "activity_type": activity_type,
        "activity_type_code": activity_type_code,
        "floor": floor,
        "wbs_code": wbs_code,
        "work_package": work_package,
        "default_quantity": default_quantity,
        "default_location": default_location,
        "direction_location": direction_location,
        "default_unit": default_unit,
        "sort_order": sort_order,
        "is_active": is_active,
    }
    if item_id:
        payload["id"] = item_id
    response = client.post(
        "/api/v1/settings/site-log-activity-catalog/upsert",
        json=payload,
        headers=headers,
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body.get("ok") is True
    return body


def _create_legacy_draft(
    headers: dict[str, str],
    *,
    project_code: str,
    discipline_code: str,
    organization_id: int,
    role_label: str,
    equipment_label: str,
    claimed_status: str,
    work_section_label: str | None = None,
) -> int:
    payload = {
        "log_type": "DAILY",
        "project_code": project_code,
        "discipline_code": discipline_code,
        "organization_id": int(organization_id),
        "log_date": datetime.utcnow().strftime("%Y-%m-%dT00:00:00"),
        "weather": "CLEAR",
        "summary": f"Legacy site log {uuid4().hex[:8]}",
        "manpower_rows": [
            {
                "role_code": None,
                "role_label": role_label,
                "work_section_label": work_section_label,
                "claimed_count": 2,
                "claimed_hours": 8.0,
                "sort_order": 0,
            }
        ],
        "equipment_rows": [
            {
                "equipment_code": None,
                "equipment_label": equipment_label,
                "claimed_status": claimed_status,
                "claimed_hours": 6.5,
                "sort_order": 0,
            }
        ],
        "activity_rows": [],
    }
    response = client.post("/api/v1/site-logs/create", json=payload, headers=headers)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body.get("ok") is True
    return int(body.get("data", {}).get("id") or 0)


def _ensure_block(headers: dict[str, str], project_code: str) -> int:
    block_code = f"BLK{uuid4().hex[:4].upper()}"
    upsert_res = client.post(
        "/api/v1/settings/blocks/upsert",
        json={
            "project_code": project_code,
            "code": block_code,
            "name_e": f"Block {block_code}",
            "name_p": f"Block {block_code}",
            "sort_order": 10,
            "is_active": True,
        },
        headers=headers,
    )
    assert upsert_res.status_code == 200, upsert_res.text
    list_res = client.get("/api/v1/settings/blocks", headers=headers)
    assert list_res.status_code == 200, list_res.text
    row = next(
        (
            item
            for item in list_res.json().get("items", [])
            if str(item.get("project_code") or "").strip().upper() == project_code
            and str(item.get("code") or "").strip().upper() == block_code
        ),
        None,
    )
    assert row is not None
    return int(row.get("id") or 0)


def test_site_log_catalogs_settings_crud_and_runtime_visibility() -> None:
    _assert_catalog_schema_ready()
    admin = admin_headers(client)
    project_code, discipline_code = ensure_project_discipline(client, admin)

    viewer = create_scoped_user_and_login(
        client,
        admin,
        org_type="contractor",
        project_code=project_code,
        discipline_code=discipline_code,
        email_prefix=f"site_log_catalog_viewer_{uuid4().hex[:6]}",
        organization_role="viewer",
    )
    viewer_headers = viewer["headers"]  # type: ignore[assignment]

    settings_response = client.get("/api/v1/settings/site-log-catalogs", headers=admin)
    assert settings_response.status_code == 200, settings_response.text
    settings_body = settings_response.json()
    assert settings_body.get("ok") is True
    expected_catalogs = {"role", "work_section", "location", "equipment", "material", "unit", "equipment_status", "attachment_type", "issue_type", "shift", "weather"}
    assert set((settings_body.get("catalogs") or {}).keys()) == expected_catalogs
    assert set((settings_body.get("catalog_titles") or {}).keys()) == expected_catalogs

    blocked_settings_read = client.get("/api/v1/settings/site-log-catalogs", headers=viewer_headers)  # type: ignore[arg-type]
    assert blocked_settings_read.status_code == 403, blocked_settings_read.text

    sample_payload = {
        "catalog_type": "role",
        "code": f"VIEW{uuid4().hex[:4].upper()}",
        "label": "Blocked write",
        "sort_order": 10,
        "is_active": True,
    }
    blocked_upsert = client.post(
        "/api/v1/settings/site-log-catalogs/upsert",
        json=sample_payload,
        headers=viewer_headers,  # type: ignore[arg-type]
    )
    assert blocked_upsert.status_code == 403, blocked_upsert.text

    created_items: dict[str, dict[str, object]] = {}
    for catalog_type, label_prefix in (
        ("role", "Role"),
        ("work_section", "Work section"),
        ("equipment", "Equipment"),
        ("material", "Material"),
        ("unit", "Unit"),
        ("equipment_status", "Status"),
        ("attachment_type", "Attachment type"),
        ("issue_type", "Issue type"),
        ("shift", "Shift"),
        ("weather", "Weather"),
    ):
        code = f"{catalog_type[:3].upper()}{uuid4().hex[:6].upper()}"
        label = f"{label_prefix} {uuid4().hex[:6]}"
        body = _upsert_catalog_item(
            admin,
            catalog_type=catalog_type,
            code=code,
            label=label,
            sort_order=25,
        )
        item = body.get("item") or {}
        assert str(item.get("code") or "") == code
        assert str(item.get("label") or "") == label
        assert bool(item.get("is_active")) is True
        created_items[catalog_type] = dict(item)

    runtime_catalog = client.get("/api/v1/site-logs/catalog", headers=viewer_headers)  # type: ignore[arg-type]
    assert runtime_catalog.status_code == 200, runtime_catalog.text
    runtime_body = runtime_catalog.json()
    assert runtime_body.get("ok") is True

    runtime_role_codes = {str(item.get("code") or "") for item in (runtime_body.get("role_catalog") or [])}
    runtime_work_section_codes = {str(item.get("code") or "") for item in (runtime_body.get("work_section_catalog") or [])}
    runtime_equipment_codes = {str(item.get("code") or "") for item in (runtime_body.get("equipment_catalog") or [])}
    runtime_material_codes = {str(item.get("code") or "") for item in (runtime_body.get("material_catalog") or [])}
    runtime_unit_codes = {str(item.get("code") or "") for item in (runtime_body.get("unit_catalog") or [])}
    runtime_status_codes = {
        str(item.get("code") or "")
        for item in (runtime_body.get("equipment_status_catalog") or [])
    }
    runtime_attachment_type_codes = {
        str(item.get("code") or "")
        for item in (runtime_body.get("attachment_type_catalog") or [])
    }
    runtime_issue_type_codes = {
        str(item.get("code") or "")
        for item in (runtime_body.get("issue_type_catalog") or [])
    }
    runtime_shift_codes = {str(item.get("code") or "") for item in (runtime_body.get("shift_catalog") or [])}
    runtime_weather_codes = {str(item.get("code") or "") for item in (runtime_body.get("weather_catalog") or [])}
    assert str(created_items["role"]["code"]) in runtime_role_codes
    assert str(created_items["work_section"]["code"]) in runtime_work_section_codes
    assert str(created_items["equipment"]["code"]) in runtime_equipment_codes
    assert str(created_items["material"]["code"]) in runtime_material_codes
    assert str(created_items["unit"]["code"]) in runtime_unit_codes
    assert str(created_items["equipment_status"]["code"]) in runtime_status_codes
    assert str(created_items["attachment_type"]["code"]) in runtime_attachment_type_codes
    assert str(created_items["issue_type"]["code"]) in runtime_issue_type_codes
    assert str(created_items["shift"]["code"]) in runtime_shift_codes
    assert str(created_items["weather"]["code"]) in runtime_weather_codes

    updated_role_label = f"Role Updated {uuid4().hex[:6]}"
    updated_role = _upsert_catalog_item(
        admin,
        catalog_type="role",
        item_id=int(created_items["role"]["id"]),
        code=str(created_items["role"]["code"]),
        label=updated_role_label,
        sort_order=35,
    )
    assert str((updated_role.get("item") or {}).get("label") or "") == updated_role_label

    delete_response = client.post(
        "/api/v1/settings/site-log-catalogs/delete",
        json={
            "catalog_type": "equipment_status",
            "id": int(created_items["equipment_status"]["id"]),
        },
        headers=admin,
    )
    assert delete_response.status_code == 200, delete_response.text
    delete_body = delete_response.json()
    assert delete_body.get("ok") is True
    assert bool((delete_body.get("item") or {}).get("is_active")) is False

    blocked_delete = client.post(
        "/api/v1/settings/site-log-catalogs/delete",
        json={
            "catalog_type": "equipment_status",
            "id": int(created_items["equipment_status"]["id"]),
        },
        headers=viewer_headers,  # type: ignore[arg-type]
    )
    assert blocked_delete.status_code == 403, blocked_delete.text

    settings_after_delete = client.get("/api/v1/settings/site-log-catalogs", headers=admin)
    assert settings_after_delete.status_code == 200, settings_after_delete.text
    settings_after_delete_body = settings_after_delete.json()
    settings_status_items = settings_after_delete_body.get("catalogs", {}).get("equipment_status") or []
    deleted_row = next(
        (
            item
            for item in settings_status_items
            if int(item.get("id") or 0) == int(created_items["equipment_status"]["id"])
        ),
        None,
    )
    assert deleted_row is not None
    assert bool(deleted_row.get("is_active")) is False

    runtime_after_delete = client.get("/api/v1/site-logs/catalog", headers=viewer_headers)  # type: ignore[arg-type]
    assert runtime_after_delete.status_code == 200, runtime_after_delete.text
    runtime_after_delete_body = runtime_after_delete.json()
    runtime_status_codes_after = {
        str(item.get("code") or "")
        for item in (runtime_after_delete_body.get("equipment_status_catalog") or [])
    }
    assert str(created_items["equipment_status"]["code"]) not in runtime_status_codes_after


def test_site_log_material_catalog_auto_code_edit_and_duplicate_message() -> None:
    _assert_catalog_schema_ready()
    admin = admin_headers(client)
    label = f"Auto coded material {uuid4().hex[:6]}"

    auto_response = client.post(
        "/api/v1/settings/site-log-catalogs/upsert",
        json={
            "catalog_type": "material",
            "code": "",
            "label": label,
            "category": "Auto category",
            "main_group": "Auto main group",
            "sort_order": 10,
            "is_active": True,
        },
        headers=admin,
    )
    assert auto_response.status_code == 200, auto_response.text
    auto_item = auto_response.json().get("item") or {}
    auto_code = str(auto_item.get("code") or "")
    assert auto_code.startswith("MAT")
    assert str(auto_item.get("label") or "") == label

    edited_code = f"MATX{uuid4().hex[:6].upper()}"[:32]
    edit_response = client.post(
        "/api/v1/settings/site-log-catalogs/upsert",
        json={
            "catalog_type": "material",
            "id": int(auto_item.get("id") or 0),
            "code": edited_code,
            "label": f"{label} edited",
            "category": "Auto category",
            "main_group": "Auto main group",
            "sort_order": 20,
            "is_active": True,
        },
        headers=admin,
    )
    assert edit_response.status_code == 200, edit_response.text
    assert (edit_response.json().get("item") or {}).get("code") == edited_code

    duplicate_response = client.post(
        "/api/v1/settings/site-log-catalogs/upsert",
        json={
            "catalog_type": "material",
            "code": edited_code,
            "label": f"{label} duplicate",
            "category": "Auto category",
            "main_group": "Auto main group",
        },
        headers=admin,
    )
    assert duplicate_response.status_code == 409, duplicate_response.text
    assert "کد مصالح" in duplicate_response.text
    assert edited_code in duplicate_response.text


def test_site_log_location_catalog_is_project_scoped_and_runtime_visible() -> None:
    _assert_catalog_schema_ready()
    admin = admin_headers(client)
    first_project, discipline_code = ensure_project_discipline(client, admin)
    second_project = f"LOC{uuid4().hex[:6].upper()}"
    create_second_project = client.post(
        "/api/v1/settings/projects/upsert",
        json={"code": second_project, "name_e": f"Location Project {second_project}", "is_active": True},
        headers=admin,
    )
    assert create_second_project.status_code == 200, create_second_project.text

    floor_code = f"FL{uuid4().hex[:4].upper()}"
    with SessionLocal() as db:
        if not db.query(Level).filter(Level.code == floor_code).first():
            db.add(Level(code=floor_code, name_e=f"Floor {floor_code}", name_p=None, sort_order=77))
            db.commit()

    location_code = f"L{uuid4().hex[:6].upper()}"
    first_location = _upsert_catalog_item(
        admin,
        catalog_type="location",
        project_code=first_project,
        floor_code=floor_code,
        code=location_code,
        label="Project A Location",
    )
    second_location = _upsert_catalog_item(
        admin,
        catalog_type="location",
        project_code=second_project,
        code=location_code,
        label="Project B Location",
    )
    assert (first_location.get("item") or {}).get("project_code") == first_project
    assert (first_location.get("item") or {}).get("floor_code") == floor_code
    assert (second_location.get("item") or {}).get("project_code") == second_project

    settings_payload = client.get("/api/v1/settings/site-log-catalogs", headers=admin)
    assert settings_payload.status_code == 200, settings_payload.text
    settings_locations = settings_payload.json().get("catalogs", {}).get("location") or []
    settings_location = next(
        (
            item
            for item in settings_locations
            if item.get("project_code") == first_project and item.get("code") == location_code
        ),
        None,
    )
    assert settings_location is not None
    assert settings_location.get("floor_code") == floor_code

    missing_project = client.post(
        "/api/v1/settings/site-log-catalogs/upsert",
        json={"catalog_type": "location", "code": f"M{location_code}", "label": "Missing project"},
        headers=admin,
    )
    assert missing_project.status_code == 400, missing_project.text

    duplicate = client.post(
        "/api/v1/settings/site-log-catalogs/upsert",
        json={
            "catalog_type": "location",
            "project_code": first_project,
            "code": location_code,
            "label": "Duplicate",
        },
        headers=admin,
    )
    assert duplicate.status_code == 409, duplicate.text
    assert "کد محل" in duplicate.text
    assert location_code in duplicate.text

    viewer = create_scoped_user_and_login(
        client,
        admin,
        org_type="contractor",
        project_code=first_project,
        discipline_code=discipline_code,
        email_prefix=f"site_log_location_viewer_{uuid4().hex[:6]}",
        organization_role="viewer",
    )
    runtime = client.get("/api/v1/site-logs/catalog", headers=viewer["headers"])  # type: ignore[arg-type]
    assert runtime.status_code == 200, runtime.text
    locations = runtime.json().get("location_catalog") or []
    assert any(
        item.get("project_code") == first_project
        and item.get("code") == location_code
        and item.get("floor_code") == floor_code
        for item in locations
    )
    assert not any(item.get("project_code") == second_project for item in locations)
    floors = runtime.json().get("floor_catalog") or []
    assert any(
        item.get("value") == floor_code
        for item in floors
    )


def test_site_log_location_catalog_excel_template_import_and_duplicates() -> None:
    _assert_catalog_schema_ready()
    admin = admin_headers(client)
    project_code, _discipline_code = ensure_project_discipline(client, admin)
    floor_code = f"LF{uuid4().hex[:4].upper()}"
    with SessionLocal() as db:
        if not db.query(Level).filter(Level.code == floor_code).first():
            db.add(Level(code=floor_code, name_e=f"Level {floor_code}", name_p=None, sort_order=88))
            db.commit()

    template_res = client.get("/api/v1/settings/site-log-catalogs/location/template", headers=admin)
    assert template_res.status_code == 200, template_res.text
    assert "spreadsheetml.sheet" in (template_res.headers.get("content-type") or "")
    assert "site_log_location_catalog_template.xlsx" in (template_res.headers.get("content-disposition") or "")
    template_workbook = load_workbook(BytesIO(template_res.content), read_only=True, data_only=True)
    try:
        template_sheet = template_workbook.active
        headers = [template_sheet.cell(row=1, column=index).value for index in range(1, 7)]
        assert headers == ["ردیف", "کد پروژه", "کد محل", "طبقه", "عنوان محل", "وضعیت"]
    finally:
        template_workbook.close()

    location_code = f"XL{uuid4().hex[:6].upper()}"
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["ردیف", "کد پروژه", "کد محل", "طبقه", "عنوان محل", "وضعیت"])
    sheet.append([1, project_code, location_code, floor_code, "Excel Imported Location", "فعال"])
    buffer = BytesIO()
    workbook.save(buffer)
    workbook.close()
    buffer.seek(0)

    import_res = client.post(
        "/api/v1/settings/site-log-catalogs/location/import",
        data={"overwrite_existing": "false"},
        files={
            "file": (
                "locations.xlsx",
                buffer.getvalue(),
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        },
        headers=admin,
    )
    assert import_res.status_code == 200, import_res.text
    body = import_res.json()
    assert body.get("created") == 1
    location_items = body.get("catalogs", {}).get("location") or []
    saved = next((item for item in location_items if item.get("project_code") == project_code and item.get("code") == location_code), None)
    assert saved is not None
    assert saved.get("floor_code") == floor_code

    duplicate_workbook = Workbook()
    duplicate_sheet = duplicate_workbook.active
    duplicate_sheet.append(["ردیف", "کد پروژه", "کد محل", "طبقه", "عنوان محل", "وضعیت"])
    duplicate_sheet.append([1, project_code, f"DUP{uuid4().hex[:5].upper()}", floor_code, "Duplicate A", "فعال"])
    duplicate_sheet.append([2, project_code, duplicate_sheet.cell(row=2, column=3).value, floor_code, "Duplicate B", "فعال"])
    duplicate_buffer = BytesIO()
    duplicate_workbook.save(duplicate_buffer)
    duplicate_workbook.close()
    duplicate_buffer.seek(0)

    duplicate_res = client.post(
        "/api/v1/settings/site-log-catalogs/location/import",
        data={"overwrite_existing": "false"},
        files={
            "file": (
                "locations_duplicate.xlsx",
                duplicate_buffer.getvalue(),
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        },
        headers=admin,
    )
    assert duplicate_res.status_code == 409, duplicate_res.text
    assert "تکراری" in duplicate_res.text


def test_site_log_material_and_equipment_catalog_bulk_upsert() -> None:
    _assert_catalog_schema_ready()
    admin = admin_headers(client)

    material_code = f"MATB{uuid4().hex[:5].upper()}"
    material_res = client.post(
        "/api/v1/settings/site-log-catalogs/bulk-upsert",
        json={
            "catalog_type": "material",
            "items": [
                {"code": material_code, "label": "Bulk Cement", "sort_order": 10},
                {"label": "Bulk Rebar Without Code", "sort_order": 20},
                {"code": material_code, "label": "Duplicate Material", "sort_order": 30},
            ],
            "overwrite_existing": False,
        },
        headers=admin,
    )
    assert material_res.status_code == 200, material_res.text
    material_body = material_res.json()
    assert material_body.get("ok") is True
    assert material_body.get("created") == 2
    assert material_body.get("updated") == 0
    assert material_body.get("skipped") == 1
    material_items = material_body.get("catalogs", {}).get("material") or []
    assert material_code in {str(row.get("code") or "") for row in material_items}
    generated_material = next(
        (
            row
            for row in material_items
            if str(row.get("label") or "") == "Bulk Rebar Without Code"
        ),
        None,
    )
    assert generated_material is not None
    assert str(generated_material.get("code") or "").startswith("MAT")

    equipment_code = f"EQPB{uuid4().hex[:5].upper()}"
    create_equipment = client.post(
        "/api/v1/settings/site-log-catalogs/bulk-upsert",
        json={
            "catalog_type": "equipment",
            "items": [{"code": equipment_code, "label": "Bulk Loader", "sort_order": 10}],
        },
        headers=admin,
    )
    assert create_equipment.status_code == 200, create_equipment.text
    update_equipment = client.post(
        "/api/v1/settings/site-log-catalogs/bulk-upsert",
        json={
            "catalog_type": "equipment",
            "items": [{"code": equipment_code, "label": "Bulk Loader Updated", "sort_order": 25}],
            "overwrite_existing": True,
        },
        headers=admin,
    )
    assert update_equipment.status_code == 200, update_equipment.text
    update_body = update_equipment.json()
    assert update_body.get("created") == 0
    assert update_body.get("updated") == 1
    equipment_items = update_body.get("catalogs", {}).get("equipment") or []
    updated = next((row for row in equipment_items if row.get("code") == equipment_code), None)
    assert updated is not None
    assert updated.get("label") == "Bulk Loader Updated"
    assert updated.get("sort_order") == 25

    unsupported = client.post(
        "/api/v1/settings/site-log-catalogs/bulk-upsert",
        json={"catalog_type": "role", "items": [{"label": "Role Bulk"}]},
        headers=admin,
    )
    assert unsupported.status_code == 400, unsupported.text


def test_site_log_material_catalog_excel_columns_and_import_template() -> None:
    _assert_catalog_schema_ready()
    admin = admin_headers(client)
    with SessionLocal() as db:
        inspector = inspect(db.bind)
        columns = {column["name"] for column in inspector.get_columns("site_log_material_catalog")}
    if not {"category", "main_group", "subgroup", "unit"}.issubset(columns):
        pytest.skip("site_log_material_catalog Excel metadata columns are not migrated in the active database.")

    template_res = client.get("/api/v1/settings/site-log-catalogs/material/template", headers=admin)
    assert template_res.status_code == 200, template_res.text
    assert "spreadsheetml.sheet" in (template_res.headers.get("content-type") or "")
    assert "site_log_material_catalog_template.xlsx" in (template_res.headers.get("content-disposition") or "")
    template_workbook = load_workbook(BytesIO(template_res.content), read_only=True, data_only=True)
    try:
        template_sheet = template_workbook.active
        headers = [template_sheet.cell(row=1, column=index).value for index in range(1, 9)]
        assert headers == ["ردیف", "کد", "رسته", "گروه اصلی", "زیرگروه", "شرح مصالح", "واحد", "وضعیت"]
    finally:
        template_workbook.close()

    material_code = f"ABN-{uuid4().hex[:6].upper()}"
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["ردیف", "کد", "رسته", "گروه اصلی", "زیرگروه", "شرح مصالح", "واحد", "وضعیت"])
    sheet.append([1, material_code, "ابنیه", "سیمان، آهک، گچ و پودرها", "سیمان", "سیمان تست اکسل", "تن", "فعال"])
    buffer = BytesIO()
    workbook.save(buffer)
    workbook.close()
    buffer.seek(0)

    import_res = client.post(
        "/api/v1/settings/site-log-catalogs/material/import",
        data={"overwrite_existing": "false"},
        files={
            "file": (
                "materials.xlsx",
                buffer.getvalue(),
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        },
        headers=admin,
    )
    assert import_res.status_code == 200, import_res.text
    body = import_res.json()
    assert body.get("created") == 1
    material_items = body.get("catalogs", {}).get("material") or []
    saved = next((item for item in material_items if item.get("code") == material_code), None)
    assert saved is not None
    assert saved.get("category") == "ابنیه"
    assert saved.get("main_group") == "سیمان، آهک، گچ و پودرها"
    assert saved.get("subgroup") == "سیمان"
    assert saved.get("unit") == "تن"


def test_site_log_catalogs_preserve_legacy_free_text_rows() -> None:
    _assert_catalog_schema_ready()
    admin = admin_headers(client)
    project_code, discipline_code = ensure_project_discipline(client, admin)

    contractor = create_scoped_user_and_login(
        client,
        admin,
        org_type="contractor",
        project_code=project_code,
        discipline_code=discipline_code,
        email_prefix=f"site_log_catalog_editor_{uuid4().hex[:6]}",
        organization_role="manager",
    )
    contractor_headers = contractor["headers"]  # type: ignore[assignment]

    legacy_role_label = f"Legacy Role {uuid4().hex[:6]}"
    legacy_work_section_label = f"Legacy Section {uuid4().hex[:6]}"
    legacy_equipment_label = f"Legacy Equipment {uuid4().hex[:6]}"
    legacy_status = f"legacy_status_{uuid4().hex[:4]}"

    draft_id = _create_legacy_draft(
        contractor_headers,  # type: ignore[arg-type]
        project_code=project_code,
        discipline_code=discipline_code,
        organization_id=int(contractor.get("organization_id") or 0),
        role_label=legacy_role_label,
        equipment_label=legacy_equipment_label,
        claimed_status=legacy_status,
        work_section_label=legacy_work_section_label,
    )
    assert draft_id > 0

    get_response = client.get(f"/api/v1/site-logs/{draft_id}", headers=contractor_headers)  # type: ignore[arg-type]
    assert get_response.status_code == 200, get_response.text
    get_body = get_response.json()
    assert get_body.get("ok") is True
    data = get_body.get("data") or {}

    manpower_rows = data.get("manpower_rows") or []
    equipment_rows = data.get("equipment_rows") or []
    assert manpower_rows
    assert equipment_rows
    assert str(manpower_rows[0].get("role_label") or "") == legacy_role_label
    assert str(manpower_rows[0].get("work_section_label") or "") == legacy_work_section_label
    assert str(equipment_rows[0].get("equipment_label") or "") == legacy_equipment_label
    assert str(equipment_rows[0].get("claimed_status") or "") == legacy_status.upper()

    update_response = client.put(
        f"/api/v1/site-logs/{draft_id}",
        json={
            "summary": f"Legacy updated {uuid4().hex[:6]}",
            "manpower_rows": manpower_rows,
            "equipment_rows": equipment_rows,
            "activity_rows": data.get("activity_rows") or [],
        },
        headers=contractor_headers,  # type: ignore[arg-type]
    )
    assert update_response.status_code == 200, update_response.text
    update_body = update_response.json()
    assert update_body.get("ok") is True
    updated_data = update_body.get("data") or {}
    updated_manpower = updated_data.get("manpower_rows") or []
    updated_equipment = updated_data.get("equipment_rows") or []
    assert updated_manpower
    assert updated_equipment
    assert str(updated_manpower[0].get("role_label") or "") == legacy_role_label
    assert str(updated_manpower[0].get("work_section_label") or "") == legacy_work_section_label
    assert str(updated_equipment[0].get("equipment_label") or "") == legacy_equipment_label
    assert str(updated_equipment[0].get("claimed_status") or "") == legacy_status.upper()


def test_site_log_activity_catalog_crud_and_runtime_fallback() -> None:
    _assert_catalog_schema_ready()
    admin = admin_headers(client)
    _existing_project_code, discipline_code = ensure_project_discipline(client, admin)
    project_code = f"ACTP{uuid4().hex[:5].upper()}"
    project_upsert = client.post(
        "/api/v1/settings/projects/upsert",
        json={"code": project_code, "name_e": f"Activity Project {project_code}", "is_active": True},
        headers=admin,
    )
    assert project_upsert.status_code == 200, project_upsert.text
    block_id = _ensure_block(admin, project_code)

    viewer = create_scoped_user_and_login(
        client,
        admin,
        org_type="contractor",
        project_code=project_code,
        discipline_code=discipline_code,
        email_prefix=f"site_log_activity_viewer_{uuid4().hex[:6]}",
        organization_role="viewer",
    )
    viewer_headers = viewer["headers"]  # type: ignore[assignment]

    org_code = f"ACTORG{uuid4().hex[:6].upper()}"
    create_org = client.post(
        "/api/v1/settings/organizations/upsert",
        json={
            "code": org_code,
            "name": f"Activity Org {org_code}",
            "org_type": "contractor",
            "is_active": True,
            "contracts": [
                {
                    "contract_number": f"CN-{uuid4().hex[:4].upper()}",
                    "subject": "Scoped Contract",
                    "block_id": block_id,
                }
            ],
        },
        headers=admin,
    )
    assert create_org.status_code == 200, create_org.text
    org_item = create_org.json().get("item") or {}
    organization_id = int(org_item.get("id") or 0)
    contracts = org_item.get("contracts") or []
    assert organization_id > 0
    assert contracts
    organization_contract_id = int(contracts[0].get("id") or 0)
    assert organization_contract_id > 0

    settings_list = client.get("/api/v1/settings/site-log-activity-catalog", headers=admin)
    assert settings_list.status_code == 200, settings_list.text
    assert settings_list.json().get("ok") is True

    blocked_settings_list = client.get("/api/v1/settings/site-log-activity-catalog", headers=viewer_headers)  # type: ignore[arg-type]
    assert blocked_settings_list.status_code == 403, blocked_settings_list.text

    code_project = f"A{uuid4().hex[:4].upper()}"
    code_duplicate = f"D{uuid4().hex[:4].upper()}"
    code_org_only = f"O{uuid4().hex[:4].upper()}"
    code_contract = f"C{uuid4().hex[:4].upper()}"

    project_only = _upsert_activity_catalog_item(
        admin,
        project_code=project_code,
        activity_code=code_project,
        activity_title="Project Default Activity",
        activity_type="Concrete",
        activity_type_code="CONC",
        floor="B1",
        wbs_code="1.2.3",
        work_package="T202-PKG0001",
        default_quantity=125.5,
        default_location="Zone A",
        default_unit="Ton",
        sort_order=40,
    )
    duplicate_project = _upsert_activity_catalog_item(
        admin,
        project_code=project_code,
        activity_code=code_duplicate,
        activity_title="Project Duplicate Activity",
        default_location="Zone P",
        default_unit="m2",
        sort_order=50,
    )
    org_duplicate = client.post(
        "/api/v1/settings/site-log-activity-catalog/upsert",
        json={
            "project_code": project_code,
            "organization_id": organization_id,
            "activity_code": code_duplicate,
            "activity_title": "Organization Duplicate Activity",
            "default_location": "Zone O",
            "default_unit": "m2",
            "sort_order": 20,
            "is_active": True,
        },
        headers=admin,
    )
    assert org_duplicate.status_code == 409, org_duplicate.text
    assert code_duplicate in org_duplicate.text
    assert project_code in org_duplicate.text
    org_only = _upsert_activity_catalog_item(
        admin,
        project_code=project_code,
        organization_id=organization_id,
        activity_code=code_org_only,
        activity_title="Organization Only Activity",
        default_location="Zone O2",
        default_unit="Ton",
        sort_order=30,
    )
    contract_only = _upsert_activity_catalog_item(
        admin,
        project_code=project_code,
        organization_id=organization_id,
        organization_contract_id=organization_contract_id,
        activity_code=code_contract,
        activity_title="Contract Only Activity",
        default_location="Block B",
        default_unit="kg",
        sort_order=10,
    )
    assert (project_only.get("item") or {}).get("scope_code") == "project"
    assert (project_only.get("item") or {}).get("activity_type") == "Concrete"
    assert (project_only.get("item") or {}).get("activity_type_code") == "CONC"
    assert (project_only.get("item") or {}).get("floor") == "B1"
    assert (project_only.get("item") or {}).get("wbs_code") == "1.2.3"
    assert (project_only.get("item") or {}).get("work_package") == "T202-PKG0001"
    assert (project_only.get("item") or {}).get("default_quantity") == 125.5
    assert (org_only.get("item") or {}).get("scope_code") == "organization"
    assert (contract_only.get("item") or {}).get("scope_code") == "contract"

    unchanged_update = _upsert_activity_catalog_item(
        admin,
        project_code=project_code,
        activity_code=code_duplicate,
        activity_title="Project Duplicate Activity Renamed",
        default_location="Zone P",
        default_unit="m2",
        sort_order=51,
        item_id=int((duplicate_project.get("item") or {}).get("id") or 0),
    )
    assert (unchanged_update.get("item") or {}).get("activity_title") == "Project Duplicate Activity Renamed"

    other_project_code = f"ACTP{uuid4().hex[:5].upper()}"
    other_project_upsert = client.post(
        "/api/v1/settings/projects/upsert",
        json={"code": other_project_code, "name_e": f"Activity Project {other_project_code}", "is_active": True},
        headers=admin,
    )
    assert other_project_upsert.status_code == 200, other_project_upsert.text
    other_project_activity = _upsert_activity_catalog_item(
        admin,
        project_code=other_project_code,
        activity_code=code_duplicate,
        activity_title="Same Code In Another Project",
    )
    assert (other_project_activity.get("item") or {}).get("project_code") == other_project_code

    runtime_res = client.get(
        f"/api/v1/site-logs/activity-options?project_code={project_code}&organization_id={organization_id}&organization_contract_id={organization_contract_id}",
        headers=admin,
    )
    assert runtime_res.status_code == 200, runtime_res.text
    runtime_body = runtime_res.json()
    runtime_rows = runtime_body.get("data") or []
    runtime_codes = [str(item.get("activity_code") or "") for item in runtime_rows]
    assert runtime_codes[:4] == [code_contract, code_org_only, code_project, code_duplicate]
    assert runtime_codes.count(code_duplicate) == 1
    runtime_project_row = next(row for row in runtime_rows if row.get("activity_code") == code_project)
    assert runtime_project_row.get("activity_type") == "Concrete"
    assert runtime_project_row.get("wbs_code") == "1.2.3"
    assert runtime_project_row.get("work_package") == "T202-PKG0001"
    assert runtime_project_row.get("default_quantity") == 125.5

    change_to_existing = client.post(
        "/api/v1/settings/site-log-activity-catalog/upsert",
        json={
            "id": int((org_only.get("item") or {}).get("id") or 0),
            "project_code": project_code,
            "organization_id": organization_id,
            "activity_code": code_project,
            "activity_title": "Organization Only Activity",
            "default_location": "Zone O2",
            "default_unit": "Ton",
            "sort_order": 30,
            "is_active": True,
        },
        headers=admin,
    )
    assert change_to_existing.status_code == 409, change_to_existing.text

    delete_contract_item = client.post(
        "/api/v1/settings/site-log-activity-catalog/delete",
        json={"id": int((contract_only.get("item") or {}).get("id") or 0)},
        headers=admin,
    )
    assert delete_contract_item.status_code == 200, delete_contract_item.text
    assert bool((delete_contract_item.json().get("item") or {}).get("is_active")) is False

    runtime_after_delete = client.get(
        f"/api/v1/site-logs/activity-options?project_code={project_code}&organization_id={organization_id}&organization_contract_id={organization_contract_id}",
        headers=admin,
    )
    assert runtime_after_delete.status_code == 200, runtime_after_delete.text
    runtime_after_delete_codes = [
        str(item.get("activity_code") or "")
        for item in (runtime_after_delete.json().get("data") or [])
    ]
    assert code_contract not in runtime_after_delete_codes

    deactivate_duplicate = client.post(
        "/api/v1/settings/site-log-activity-catalog/delete",
        json={"id": int((duplicate_project.get("item") or {}).get("id") or 0)},
        headers=admin,
    )
    assert deactivate_duplicate.status_code == 200, deactivate_duplicate.text
    inactive_duplicate = client.post(
        "/api/v1/settings/site-log-activity-catalog/upsert",
        json={
            "project_code": project_code,
            "organization_id": organization_id,
            "activity_code": code_duplicate,
            "activity_title": "Duplicate Against Inactive Activity",
            "sort_order": 90,
            "is_active": True,
        },
        headers=admin,
    )
    assert inactive_duplicate.status_code == 409, inactive_duplicate.text


def test_site_log_activity_catalog_work_package_filter_and_bulk_update() -> None:
    _assert_catalog_schema_ready()
    admin = admin_headers(client)
    _existing_project_code, discipline_code = ensure_project_discipline(client, admin)
    project_code = f"ACTB{uuid4().hex[:5].upper()}"
    project_upsert = client.post(
        "/api/v1/settings/projects/upsert",
        json={"code": project_code, "name_e": f"Activity Bulk Project {project_code}", "is_active": True},
        headers=admin,
    )
    assert project_upsert.status_code == 200, project_upsert.text
    block_id = _ensure_block(admin, project_code)
    org_code = f"ACTBORG{uuid4().hex[:5].upper()}"
    create_org = client.post(
        "/api/v1/settings/organizations/upsert",
        json={
            "code": org_code,
            "name": f"Activity Bulk Org {org_code}",
            "org_type": "contractor",
            "is_active": True,
            "contracts": [
                {
                    "contract_number": f"BCN-{uuid4().hex[:4].upper()}",
                    "subject": "Bulk Reference Contract",
                    "block_id": block_id,
                }
            ],
        },
        headers=admin,
    )
    assert create_org.status_code == 200, create_org.text
    org_item = create_org.json().get("item") or {}
    organization_id = int(org_item.get("id") or 0)
    organization_contract_id = int((org_item.get("contracts") or [{}])[0].get("id") or 0)
    assert organization_id > 0
    assert organization_contract_id > 0

    first = _upsert_activity_catalog_item(
        admin,
        project_code=project_code,
        activity_code=f"B{uuid4().hex[:4].upper()}",
        activity_title="Bulk Activity One",
        floor="B01",
        work_package="WP-ALPHA",
        default_location="BLOCK-ALPHA",
        direction_location="NORTH",
        sort_order=10,
    )
    second = _upsert_activity_catalog_item(
        admin,
        project_code=project_code,
        activity_code=f"B{uuid4().hex[:4].upper()}",
        activity_title="Bulk Activity Two",
        floor="L10",
        work_package="WP-BETA",
        default_location="BLOCK-BETA",
        direction_location="SOUTH",
        sort_order=20,
    )
    first_id = int((first.get("item") or {}).get("id") or 0)
    second_id = int((second.get("item") or {}).get("id") or 0)
    assert first_id > 0
    assert second_id > 0

    filtered = client.get(
        f"/api/v1/settings/site-log-activity-catalog?project_code={project_code}&work_package=ALPHA",
        headers=admin,
    )
    assert filtered.status_code == 200, filtered.text
    filtered_items = filtered.json().get("items") or []
    assert [item.get("id") for item in filtered_items] == [first_id]

    bulk_update = client.post(
        "/api/v1/settings/site-log-activity-catalog/bulk-update",
        json={
            "activity_ids": [first_id, second_id],
            "organization_id": organization_id,
            "organization_contract_id": organization_contract_id,
            "work_package": "WP-GAMMA",
        },
        headers=admin,
    )
    assert bulk_update.status_code == 200, bulk_update.text
    assert bulk_update.json().get("updated") == 2

    after = client.get(
        f"/api/v1/settings/site-log-activity-catalog?project_code={project_code}&work_package=GAMMA",
        headers=admin,
    )
    assert after.status_code == 200, after.text
    after_items = after.json().get("items") or []
    assert {int(item.get("id") or 0) for item in after_items} == {first_id, second_id}
    assert {item.get("scope_code") for item in after_items} == {"contract"}
    assert {int(item.get("organization_id") or 0) for item in after_items} == {organization_id}
    assert {int(item.get("organization_contract_id") or 0) for item in after_items} == {organization_contract_id}
    assert {item.get("work_package") for item in after_items} == {"WP-GAMMA"}

    after_ids = client.get(
        f"/api/v1/settings/site-log-activity-catalog/ids?project_code={project_code}&work_package=GAMMA",
        headers=admin,
    )
    assert after_ids.status_code == 200, after_ids.text
    assert set(after_ids.json().get("ids") or []) == {first_id, second_id}
    assert after_ids.json().get("total") == 2

    block_filtered = client.get(
        f"/api/v1/settings/site-log-activity-catalog?project_code={project_code}&default_location=ALPHA",
        headers=admin,
    )
    assert block_filtered.status_code == 200, block_filtered.text
    assert [int(item.get("id") or 0) for item in block_filtered.json().get("items") or []] == [first_id]

    direction_filtered = client.get(
        f"/api/v1/settings/site-log-activity-catalog?project_code={project_code}&direction_location=SOUTH",
        headers=admin,
    )
    assert direction_filtered.status_code == 200, direction_filtered.text
    assert [int(item.get("id") or 0) for item in direction_filtered.json().get("items") or []] == [second_id]

    floor_filtered = client.get(
        f"/api/v1/settings/site-log-activity-catalog?project_code={project_code}&floor=B01",
        headers=admin,
    )
    assert floor_filtered.status_code == 200, floor_filtered.text
    assert [int(item.get("id") or 0) for item in floor_filtered.json().get("items") or []] == [first_id]

    boq_res = client.post(
        "/api/v1/settings/payment-contract-items/upsert",
        json={
            "project_code": project_code,
            "organization_id": organization_id,
            "organization_contract_id": organization_contract_id,
            "item_code": f"BOQ-{uuid4().hex[:5].upper()}",
            "title": "Bulk linked payment item",
            "unit": "m3",
            "contract_quantity": 100,
            "unit_rate": 250,
            "is_active": True,
        },
        headers=admin,
    )
    assert boq_res.status_code == 200, boq_res.text
    payment_item_id = int((boq_res.json().get("item") or {}).get("id") or 0)
    assert payment_item_id > 0

    boq_bulk_update = client.post(
        "/api/v1/settings/site-log-activity-catalog/bulk-update",
        json={
            "activity_ids": [first_id, second_id],
            "payment_contract_item_id": payment_item_id,
        },
        headers=admin,
    )
    assert boq_bulk_update.status_code == 200, boq_bulk_update.text
    linked_items = boq_bulk_update.json().get("items") or []
    assert {int(item.get("payment_contract_item_id") or 0) for item in linked_items} == {payment_item_id}
    assert {item.get("payment_item_code") for item in linked_items} == {(boq_res.json().get("item") or {}).get("item_code")}
    assert all(len(item.get("payment_contract_items") or []) == 1 for item in linked_items)

    with_boq = client.get(
        f"/api/v1/settings/site-log-activity-catalog?project_code={project_code}&boq_status=with_boq",
        headers=admin,
    )
    assert with_boq.status_code == 200, with_boq.text
    assert {int(item.get("id") or 0) for item in with_boq.json().get("items") or []} == {first_id, second_id}

    with_boq_ids = client.get(
        f"/api/v1/settings/site-log-activity-catalog/ids?project_code={project_code}&boq_status=with_boq",
        headers=admin,
    )
    assert with_boq_ids.status_code == 200, with_boq_ids.text
    assert set(with_boq_ids.json().get("ids") or []) == {first_id, second_id}

    without_boq = client.get(
        f"/api/v1/settings/site-log-activity-catalog?project_code={project_code}&boq_status=without_boq",
        headers=admin,
    )
    assert without_boq.status_code == 200, without_boq.text
    assert without_boq.json().get("items") == []

    second_boq_res = client.post(
        "/api/v1/settings/payment-contract-items/upsert",
        json={
            "project_code": project_code,
            "organization_id": organization_id,
            "organization_contract_id": organization_contract_id,
            "item_code": f"BOQ-{uuid4().hex[:5].upper()}",
            "title": "Second linked payment item",
            "unit": "m3",
            "contract_quantity": 80,
            "unit_rate": 125,
            "is_active": True,
        },
        headers=admin,
    )
    assert second_boq_res.status_code == 200, second_boq_res.text
    second_payment_item_id = int((second_boq_res.json().get("item") or {}).get("id") or 0)
    assert second_payment_item_id > 0

    second_boq_bulk_update = client.post(
        "/api/v1/settings/site-log-activity-catalog/bulk-update",
        json={
            "activity_ids": [first_id, second_id],
            "payment_contract_item_ids": [payment_item_id, second_payment_item_id],
        },
        headers=admin,
    )
    assert second_boq_bulk_update.status_code == 200, second_boq_bulk_update.text
    multi_linked_items = second_boq_bulk_update.json().get("items") or []
    assert {
        tuple(sorted(int(link.get("payment_contract_item_id") or 0) for link in item.get("payment_contract_items") or []))
        for item in multi_linked_items
    } == {(payment_item_id, second_payment_item_id)}

    delete_boq = client.post(
        "/api/v1/settings/site-log-activity-catalog/boq/delete",
        json={"activity_id": first_id, "payment_contract_item_id": second_payment_item_id},
        headers=admin,
    )
    assert delete_boq.status_code == 200, delete_boq.text
    remaining_links = (delete_boq.json().get("item") or {}).get("payment_contract_items") or []
    assert [int(link.get("payment_contract_item_id") or 0) for link in remaining_links] == [payment_item_id]

    clear_boq = client.post(
        "/api/v1/settings/site-log-activity-catalog/bulk-update",
        json={
            "activity_ids": [first_id, second_id],
            "payment_contract_item_id": None,
        },
        headers=admin,
    )
    assert clear_boq.status_code == 200, clear_boq.text
    assert {item.get("payment_contract_item_id") for item in clear_boq.json().get("items") or []} == {None}

    without_boq_after_clear = client.get(
        f"/api/v1/settings/site-log-activity-catalog?project_code={project_code}&boq_status=without_boq",
        headers=admin,
    )
    assert without_boq_after_clear.status_code == 200, without_boq_after_clear.text
    assert {int(item.get("id") or 0) for item in without_boq_after_clear.json().get("items") or []} == {first_id, second_id}


def test_site_log_activity_catalog_pagination_keeps_legacy_full_payload() -> None:
    _assert_catalog_schema_ready()
    admin = admin_headers(client)
    _existing_project_code, _discipline_code = ensure_project_discipline(client, admin)
    project_code = f"ACTP{uuid4().hex[:5].upper()}"
    project_upsert = client.post(
        "/api/v1/settings/projects/upsert",
        json={"code": project_code, "name_e": f"Activity Pagination Project {project_code}", "is_active": True},
        headers=admin,
    )
    assert project_upsert.status_code == 200, project_upsert.text

    first = _upsert_activity_catalog_item(
        admin,
        project_code=project_code,
        activity_code=f"P{uuid4().hex[:4].upper()}",
        activity_title="Paged Activity One",
        work_package="WP-PAGE",
        sort_order=10,
    )
    second = _upsert_activity_catalog_item(
        admin,
        project_code=project_code,
        activity_code=f"P{uuid4().hex[:4].upper()}",
        activity_title="Paged Activity Two Target",
        work_package="WP-PAGE",
        sort_order=20,
    )
    third = _upsert_activity_catalog_item(
        admin,
        project_code=project_code,
        activity_code=f"P{uuid4().hex[:4].upper()}",
        activity_title="Paged Activity Three",
        work_package="WP-PAGE",
        sort_order=30,
        is_active=False,
    )
    expected_ids = [
        int((first.get("item") or {}).get("id") or 0),
        int((second.get("item") or {}).get("id") or 0),
        int((third.get("item") or {}).get("id") or 0),
    ]
    assert all(item_id > 0 for item_id in expected_ids)

    legacy = client.get(f"/api/v1/settings/site-log-activity-catalog?project_code={project_code}", headers=admin)
    assert legacy.status_code == 200, legacy.text
    legacy_body = legacy.json()
    assert "pagination" not in legacy_body
    assert [int(item.get("id") or 0) for item in legacy_body.get("items") or []] == expected_ids

    paged = client.get(
        f"/api/v1/settings/site-log-activity-catalog?project_code={project_code}&page=1&page_size=2&sort_by=sort_order",
        headers=admin,
    )
    assert paged.status_code == 200, paged.text
    paged_body = paged.json()
    assert [int(item.get("id") or 0) for item in paged_body.get("items") or []] == expected_ids[:2]
    assert paged_body.get("pagination") == {"page": 1, "page_size": 2, "total": 3, "total_pages": 2, "from": 1, "to": 2}
    assert paged_body.get("activity_summary", {}).get("total") == 3
    assert paged_body.get("activity_summary", {}).get("active") == 2
    assert paged_body.get("activity_summary", {}).get("inactive") == 1
    assert paged_body.get("activity_summary", {}).get("max_sort_order") == 30
    assert paged_body.get("pms_summary", {}).get("total") == 3

    searched = client.get(
        f"/api/v1/settings/site-log-activity-catalog?project_code={project_code}&search=Target&page=1&page_size=50",
        headers=admin,
    )
    assert searched.status_code == 200, searched.text
    assert [int(item.get("id") or 0) for item in searched.json().get("items") or []] == [expected_ids[1]]

    inactive = client.get(
        f"/api/v1/settings/site-log-activity-catalog?project_code={project_code}&status=inactive&page=1&page_size=50",
        headers=admin,
    )
    assert inactive.status_code == 200, inactive.text
    assert [int(item.get("id") or 0) for item in inactive.json().get("items") or []] == [expected_ids[2]]


def test_site_log_activity_catalog_includes_permit_qc_template_title() -> None:
    _assert_catalog_schema_ready()
    admin = admin_headers(client)
    project_code, discipline_code = ensure_project_discipline(client, admin)
    work_package = f"WP-PERMIT-{uuid4().hex[:4].upper()}"
    activity_code = f"PQ{uuid4().hex[:4].upper()}"
    permit_template_name = f"Permit wall check {uuid4().hex[:4].upper()}"

    created = _upsert_activity_catalog_item(
        admin,
        project_code=project_code,
        activity_code=activity_code,
        activity_title="Activity with permit assignment",
        work_package=work_package,
        sort_order=10,
    )
    activity_id = int((created.get("item") or {}).get("id") or 0)
    assert activity_id > 0

    with SessionLocal() as db:
        template = PermitQcTemplate(
            code=f"PQT{uuid4().hex[:6].upper()}",
            name=permit_template_name,
            project_code=project_code,
            discipline_code=discipline_code,
            is_active=True,
        )
        db.add(template)
        db.flush()
        db.add(
            PermitQcTemplateAssignment(
                template_id=int(template.id or 0),
                project_code=project_code,
                discipline_code=discipline_code,
                work_package=work_package,
                priority=100,
                is_active=True,
            )
        )
        db.commit()

    response = client.get(
        f"/api/v1/settings/site-log-activity-catalog?project_code={project_code}&work_package={work_package}",
        headers=admin,
    )
    assert response.status_code == 200, response.text
    row = next(item for item in response.json().get("items") or [] if int(item.get("id") or 0) == activity_id)
    assert row.get("permit_qc_template_title") == permit_template_name
    assert row.get("permit_qc_template_count") == 1
    assignments = row.get("permit_qc_template_assignments") or []
    assert assignments[0].get("template_name") == permit_template_name


def test_site_log_activity_pms_mapping_delete_accepts_selected_activity_ids() -> None:
    _assert_catalog_schema_ready()
    admin = admin_headers(client)
    project_code, _discipline_code = ensure_project_discipline(client, admin)

    first = _upsert_activity_catalog_item(
        admin,
        project_code=project_code,
        activity_code=f"DP{uuid4().hex[:4].upper()}",
        activity_title="Disconnect PMS activity one",
        sort_order=10,
    )
    second = _upsert_activity_catalog_item(
        admin,
        project_code=project_code,
        activity_code=f"DP{uuid4().hex[:4].upper()}",
        activity_title="Disconnect PMS activity two",
        sort_order=20,
    )
    activity_ids = [
        int((first.get("item") or {}).get("id") or 0),
        int((second.get("item") or {}).get("id") or 0),
    ]
    assert all(activity_id > 0 for activity_id in activity_ids)

    template_code = f"DEL{uuid4().hex[:5].upper()}"
    template_res = client.post(
        "/api/v1/settings/site-log-pms/templates/upsert",
        json={
            "code": template_code,
            "title": "Disconnect PMS template",
            "sort_order": 10,
            "is_active": True,
            "steps": [
                {"step_code": "DONE", "step_title": "Done", "weight_pct": 100, "sort_order": 10, "is_active": True},
            ],
        },
        headers=admin,
    )
    assert template_res.status_code == 200, template_res.text
    template_id = int((template_res.json().get("item") or {}).get("id") or 0)
    assert template_id > 0

    apply_res = client.post(
        "/api/v1/settings/site-log-pms/mappings/apply",
        json={"activity_ids": activity_ids, "template_id": template_id, "overwrite": False},
        headers=admin,
    )
    assert apply_res.status_code == 200, apply_res.text
    assert apply_res.json().get("applied") == 2

    delete_res = client.post(
        "/api/v1/settings/site-log-pms/mappings/delete",
        json={"activity_ids": activity_ids},
        headers=admin,
    )
    assert delete_res.status_code == 200, delete_res.text
    body = delete_res.json()
    assert body.get("deleted") == 2
    assert {item.get("pms_status") for item in body.get("items") or []} == {"none"}
    assert all(item.get("pms_mapping_id") is None for item in body.get("items") or [])

    with SessionLocal() as db:
        remaining = (
            db.query(SiteLogActivityPmsMapping.id)
            .filter(SiteLogActivityPmsMapping.activity_catalog_id.in_(activity_ids))
            .count()
        )
    assert remaining == 0


def test_site_log_activity_catalog_excel_import_create_only_skips_duplicates() -> None:
    _assert_catalog_schema_ready()
    admin = admin_headers(client)
    _existing_project_code, discipline_code = ensure_project_discipline(client, admin)
    project_code = f"ACTI{uuid4().hex[:5].upper()}"
    project_upsert = client.post(
        "/api/v1/settings/projects/upsert",
        json={"code": project_code, "name_e": f"Activity Import Project {project_code}", "is_active": True},
        headers=admin,
    )
    assert project_upsert.status_code == 200, project_upsert.text
    block_id = _ensure_block(admin, project_code)

    org_code = f"IMPACTORG{uuid4().hex[:5].upper()}"
    create_org = client.post(
        "/api/v1/settings/organizations/upsert",
        json={
            "code": org_code,
            "name": f"Import Activity Org {org_code}",
            "org_type": "contractor",
            "is_active": True,
            "contracts": [
                {
                    "contract_number": f"ICN-{uuid4().hex[:4].upper()}",
                    "subject": "Import Scoped Contract",
                    "block_id": block_id,
                }
            ],
        },
        headers=admin,
    )
    assert create_org.status_code == 200, create_org.text
    org_item = create_org.json().get("item") or {}
    organization_id = int(org_item.get("id") or 0)
    organization_contract_id = int((org_item.get("contracts") or [{}])[0].get("id") or 0)
    assert organization_id > 0
    assert organization_contract_id > 0

    template_res = client.get(
        "/api/v1/settings/site-log-activity-catalog/template",
        headers=admin,
    )
    assert template_res.status_code == 200, template_res.text
    assert "spreadsheetml.sheet" in (template_res.headers.get("content-type") or "")
    assert "site_log_activity_catalog_template.xlsx" in (template_res.headers.get("content-disposition") or "")
    template_workbook = load_workbook(BytesIO(template_res.content), read_only=True, data_only=True)
    try:
        template_sheet = template_workbook.active
        headers = [template_sheet.cell(row=1, column=index).value for index in range(1, 14)]
        assert headers == [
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
    finally:
        template_workbook.close()

    code_one = f"IMP{uuid4().hex[:4].upper()}"
    code_two = f"IMP{uuid4().hex[:4].upper()}"
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["کد فعالیت", "عنوان فعالیت", "تیپ", "کد تیپ", "طبقه", "WBS", "پکیج کاری", "مقدار", "بلوک", "جهت / محل", "واحد", "ترتیب", "وضعیت"])
    sheet.append([code_one, "Imported Activity One", "Concrete", "CONC", "B1", "1.2.3", "T202-PKG0001", 42.5, "Block A", "Axis 1", "m3", 10, "فعال"])
    sheet.append([code_two, "Imported Activity Two", "Formwork", "FORM", "GF", "1.2.4", "T202-PKG0002", 10, "Block B", "North side", "kg", 20, "غیرفعال"])
    sheet.append(["", "Missing Code", "Steel", "STL", "B2", "1.2.5", "T202-PKG0003", 1, "Block C", "Axis 3", "m2", 30, "فعال"])
    buffer = BytesIO()
    workbook.save(buffer)
    workbook.close()
    buffer.seek(0)

    import_res = client.post(
        "/api/v1/settings/site-log-activity-catalog/import",
        data={
            "project_code": project_code,
            "organization_id": str(organization_id),
            "organization_contract_id": str(organization_contract_id),
        },
        files={
            "file": (
                "activity_import.xlsx",
                buffer.getvalue(),
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        },
        headers=admin,
    )
    assert import_res.status_code == 200, import_res.text
    import_body = import_res.json()
    assert import_body.get("ok") is True
    assert import_body.get("created") == 2
    assert import_body.get("updated") == 0
    assert import_body.get("skipped") == 1
    imported_rows = import_body.get("items") or []
    row_one = next((row for row in imported_rows if row.get("activity_code") == code_one), None)
    row_two = next((row for row in imported_rows if row.get("activity_code") == code_two), None)
    assert row_one is not None
    assert row_two is not None
    assert row_one.get("scope_code") == "contract"
    assert row_one.get("activity_type") == "Concrete"
    assert row_one.get("activity_type_code") == "CONC"
    assert row_one.get("floor") == "B1"
    assert row_one.get("wbs_code") == "1.2.3"
    assert row_one.get("work_package") == "T202-PKG0001"
    assert row_one.get("default_quantity") == 42.5
    assert row_one.get("default_location") == "Block A"
    assert row_one.get("direction_location") == "Axis 1"
    assert row_two.get("is_active") is False

    code_three = f"IMP{uuid4().hex[:4].upper()}"
    second_import_workbook = Workbook()
    second_import_sheet = second_import_workbook.active
    second_import_sheet.append(["activity_code", "activity_title", "activity_type", "activity_type_code", "floor", "wbs_code", "work_package", "default_quantity", "default_location", "direction_location", "default_unit", "sort_order", "is_active"])
    second_import_sheet.append([code_one, "Imported Activity One Updated", "Concrete Updated", "CONC-U", "B2", "1.2.3.1", "T202-PKG0099", 55, "Block A1", "Axis 1A", "m3", 15, "yes"])
    second_import_sheet.append([code_three, "Imported Activity Three", "Rebar", "RB", "B3", "1.2.6", "T202-PKG0030", 7, "Block D", "Axis 4", "kg", 30, "yes"])
    second_import_sheet.append([code_three, "Imported Activity Three Duplicate", "Rebar", "RB", "B3", "1.2.6", "T202-PKG0030", 8, "Block E", "Axis 5", "kg", 35, "yes"])
    second_import_buffer = BytesIO()
    second_import_workbook.save(second_import_buffer)
    second_import_workbook.close()
    second_import_buffer.seek(0)

    update_res = client.post(
        "/api/v1/settings/site-log-activity-catalog/import",
        data={
            "project_code": project_code,
            "organization_id": str(organization_id),
            "organization_contract_id": str(organization_contract_id),
        },
        files={
            "file": (
                "activity_update.xlsx",
                second_import_buffer.getvalue(),
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        },
        headers=admin,
    )
    assert update_res.status_code == 200, update_res.text
    update_body = update_res.json()
    assert update_body.get("created") == 1
    assert update_body.get("updated") == 0
    assert update_body.get("skipped") == 2
    import_errors = update_body.get("errors") or []
    assert any(error.get("activity_code") == code_one and error.get("duplicate_ids") for error in import_errors)
    assert any(error.get("activity_code") == code_three and "Excel" in str(error.get("message") or "") for error in import_errors)
    unchanged_row = next((row for row in update_body.get("items", []) if row.get("activity_code") == code_one), None)
    created_row = next((row for row in update_body.get("items", []) if row.get("activity_code") == code_three), None)
    assert unchanged_row is not None
    assert unchanged_row.get("activity_title") == "Imported Activity One"
    assert created_row is not None
    assert created_row.get("activity_title") == "Imported Activity Three"
    assert created_row.get("direction_location") == "Axis 4"

    duplicate_only_workbook = Workbook()
    duplicate_only_sheet = duplicate_only_workbook.active
    duplicate_only_sheet.append(["activity_code", "activity_title"])
    duplicate_only_sheet.append([code_one, "Existing Activity Again"])
    duplicate_only_buffer = BytesIO()
    duplicate_only_workbook.save(duplicate_only_buffer)
    duplicate_only_workbook.close()
    duplicate_only_buffer.seek(0)
    duplicate_only_res = client.post(
        "/api/v1/settings/site-log-activity-catalog/import",
        data={
            "project_code": project_code,
            "organization_id": str(organization_id),
            "organization_contract_id": str(organization_contract_id),
        },
        files={
            "file": (
                "activity_duplicate_only.xlsx",
                duplicate_only_buffer.getvalue(),
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        },
        headers=admin,
    )
    assert duplicate_only_res.status_code == 400, duplicate_only_res.text
    assert code_one in duplicate_only_res.text

    runtime_res = client.get(
        f"/api/v1/site-logs/activity-options?project_code={project_code}&organization_id={organization_id}&organization_contract_id={organization_contract_id}",
        headers=admin,
    )
    assert runtime_res.status_code == 200, runtime_res.text
    runtime_codes = [str(row.get("activity_code") or "") for row in runtime_res.json().get("data", [])]
    assert code_one in runtime_codes
    assert code_two not in runtime_codes


def test_site_log_activity_pms_mapping_snapshot_reapply_and_report_step() -> None:
    _assert_catalog_schema_ready()
    admin = admin_headers(client)
    project_code, discipline_code = ensure_project_discipline(client, admin)
    activity_code = f"PMS{uuid4().hex[:5].upper()}"
    activity = _upsert_activity_catalog_item(
        admin,
        project_code=project_code,
        activity_code=activity_code,
        activity_title="PMS mapped activity",
        default_location="Deck",
        default_unit="each",
    )
    activity_id = int((activity.get("item") or {}).get("id") or 0)
    assert activity_id > 0

    template_code = f"TPL{uuid4().hex[:5].upper()}"
    template_res = client.post(
        "/api/v1/settings/site-log-pms/templates/upsert",
        json={
            "code": template_code,
            "title": "Deck PMS",
            "sort_order": 10,
            "is_active": True,
            "steps": [
                {"step_code": "INSTALL", "step_title": "Install", "weight_pct": 80, "sort_order": 10, "is_active": True},
                {"step_code": "QC", "step_title": "QC Check", "weight_pct": 20, "sort_order": 20, "is_active": True},
            ],
        },
        headers=admin,
    )
    assert template_res.status_code == 200, template_res.text
    template = template_res.json().get("item") or {}
    template_id = int(template.get("id") or 0)
    assert template_id > 0
    assert template.get("version") == 1

    without_pms = client.get(
        f"/api/v1/settings/site-log-activity-catalog?project_code={project_code}&pms_status=none",
        headers=admin,
    )
    assert without_pms.status_code == 200, without_pms.text
    assert activity_code in {str(row.get("activity_code") or "") for row in without_pms.json().get("items", [])}

    apply_res = client.post(
        "/api/v1/settings/site-log-pms/mappings/apply",
        json={"activity_ids": [activity_id], "template_id": template_id, "overwrite": False},
        headers=admin,
    )
    assert apply_res.status_code == 200, apply_res.text
    mapped_item = (apply_res.json().get("items") or [])[0]
    mapping_id = int(mapped_item.get("pms_mapping_id") or 0)
    assert mapping_id > 0
    assert mapped_item.get("pms_status") == "mapped"
    assert mapped_item.get("pms_snapshot_version") == 1

    conflict_res = client.post(
        "/api/v1/settings/site-log-pms/mappings/apply",
        json={"activity_ids": [activity_id], "template_id": template_id, "overwrite": False},
        headers=admin,
    )
    assert conflict_res.status_code == 409, conflict_res.text

    runtime_res = client.get(f"/api/v1/site-logs/activity-options?project_code={project_code}", headers=admin)
    assert runtime_res.status_code == 200, runtime_res.text
    runtime_row = next(row for row in runtime_res.json().get("data", []) if row.get("activity_code") == activity_code)
    assert runtime_row.get("pms_mapping_id") == mapping_id
    assert [step.get("step_code") for step in runtime_row.get("pms_steps", [])] == ["INSTALL", "QC"]

    log_res = client.post(
        "/api/v1/site-logs/create",
        json={
            "log_type": "DAILY",
            "project_code": project_code,
            "discipline_code": discipline_code,
            "log_date": datetime.utcnow().strftime("%Y-%m-%dT00:00:00"),
            "current_work_summary": "PMS daily work",
            "activity_rows": [
                {
                    "activity_code": activity_code,
                    "activity_title": "PMS mapped activity",
                    "source_system": "CATALOG",
                    "external_ref": f"site_log_activity_catalog:{activity_id}",
                    "pms_mapping_id": mapping_id,
                    "pms_step_code": "INSTALL",
                    "block": "Deck",
                    "floor": "GEN",
                    "today_quantity": 350,
                    "unit": "each",
                    "sort_order": 0,
                }
            ],
        },
        headers=admin,
    )
    assert log_res.status_code == 200, log_res.text
    saved_activity = (log_res.json().get("data") or {}).get("activity_rows", [])[0]
    assert saved_activity.get("pms_template_code") == template_code
    assert saved_activity.get("pms_step_code") == "INSTALL"
    assert saved_activity.get("pms_step_title") == "Install"
    assert saved_activity.get("pms_step_weight_pct") == 80
    log_id = int((log_res.json().get("data") or {}).get("id") or 0)
    assert log_id > 0

    submit_res = client.post(f"/api/v1/site-logs/{log_id}/submit", json={}, headers=admin)
    assert submit_res.status_code == 200, submit_res.text

    bad_supervisor_pms = client.post(
        f"/api/v1/site-logs/{log_id}/review-draft",
        json={
            "activity_rows": [
                {
                    "sort_order": 0,
                    "pms_mapping_id": mapping_id,
                    "pms_step_code": "INSTALL",
                    "supervisor_pms_step_code": "NOT-A-STEP",
                }
            ]
        },
        headers=admin,
    )
    assert bad_supervisor_pms.status_code == 400, bad_supervisor_pms.text
    assert "Supervisor PMS step" in bad_supervisor_pms.text

    supervisor_pms = client.post(
        f"/api/v1/site-logs/{log_id}/review-draft",
        json={
            "activity_rows": [
                {
                    "sort_order": 0,
                    "pms_mapping_id": mapping_id,
                    "pms_step_code": "INSTALL",
                    "supervisor_pms_step_code": "QC",
                }
            ]
        },
        headers=admin,
    )
    assert supervisor_pms.status_code == 200, supervisor_pms.text
    reviewed_activity = (supervisor_pms.json().get("data") or {}).get("activity_rows", [])[0]
    assert reviewed_activity.get("supervisor_pms_step_code") == "QC"
    assert reviewed_activity.get("supervisor_pms_step_title") == "QC Check"
    assert reviewed_activity.get("supervisor_pms_step_weight_pct") == 20

    update_template = client.post(
        "/api/v1/settings/site-log-pms/templates/upsert",
        json={
            "id": template_id,
            "code": template_code,
            "title": "Deck PMS updated",
            "sort_order": 10,
            "is_active": True,
            "steps": [
                {"step_code": "INSTALL", "step_title": "Install", "weight_pct": 70, "sort_order": 10, "is_active": True},
                {"step_code": "QC", "step_title": "QC Check", "weight_pct": 30, "sort_order": 20, "is_active": True},
            ],
        },
        headers=admin,
    )
    assert update_template.status_code == 200, update_template.text
    assert (update_template.json().get("item") or {}).get("version") == 2

    stale_list = client.get(
        f"/api/v1/settings/site-log-activity-catalog?project_code={project_code}&pms_status=stale",
        headers=admin,
    )
    assert stale_list.status_code == 200, stale_list.text
    stale_row = next(row for row in stale_list.json().get("items", []) if row.get("activity_code") == activity_code)
    assert stale_row.get("pms_status") == "stale"

    reapply_res = client.post(
        "/api/v1/settings/site-log-pms/mappings/reapply",
        json={"activity_ids": [activity_id]},
        headers=admin,
    )
    assert reapply_res.status_code == 200, reapply_res.text
    reapplied = (reapply_res.json().get("items") or [])[0]
    assert reapplied.get("pms_status") == "mapped"
    assert reapplied.get("pms_snapshot_version") == 2


def test_site_log_activity_pms_mapping_apply_handles_large_selection() -> None:
    _assert_catalog_schema_ready()
    admin = admin_headers(client)
    project_code, _discipline_code = ensure_project_discipline(client, admin)

    template_code = f"TPL{uuid4().hex[:5].upper()}"
    template_res = client.post(
        "/api/v1/settings/site-log-pms/templates/upsert",
        json={
            "code": template_code,
            "title": "Large Bulk PMS",
            "sort_order": 10,
            "is_active": True,
            "steps": [
                {"step_code": "DONE", "step_title": "Done", "weight_pct": 100, "sort_order": 10, "is_active": True},
            ],
        },
        headers=admin,
    )
    assert template_res.status_code == 200, template_res.text
    template_id = int((template_res.json().get("item") or {}).get("id") or 0)
    assert template_id > 0

    batch_prefix = f"PB{uuid4().hex[:6].upper()}"
    with SessionLocal() as db:
        rows = [
            SiteLogActivityCatalog(
                project_code=project_code,
                activity_code=f"{batch_prefix}-{index:04d}",
                activity_title=f"Bulk PMS activity {index}",
                sort_order=index,
                is_active=True,
            )
            for index in range(1005)
        ]
        db.add_all(rows)
        db.commit()
        activity_ids = [int(row.id or 0) for row in rows]

    apply_res = client.post(
        "/api/v1/settings/site-log-pms/mappings/apply",
        json={"activity_ids": activity_ids, "template_id": template_id, "overwrite": False},
        headers=admin,
    )
    assert apply_res.status_code == 200, apply_res.text
    assert apply_res.json().get("applied") == len(activity_ids)

    with SessionLocal() as db:
        mapped_count = (
            db.query(SiteLogActivityPmsMapping.id)
            .join(SiteLogActivityCatalog, SiteLogActivityCatalog.id == SiteLogActivityPmsMapping.activity_catalog_id)
            .filter(SiteLogActivityCatalog.activity_code.like(f"{batch_prefix}-%"))
            .count()
        )
    assert mapped_count == len(activity_ids)


def test_site_log_shift_weather_catalog_validation_and_labels() -> None:
    _assert_catalog_schema_ready()
    admin = admin_headers(client)
    project_code, discipline_code = ensure_project_discipline(client, admin)
    contractor = create_scoped_user_and_login(
        client,
        admin,
        org_type="contractor",
        project_code=project_code,
        discipline_code=discipline_code,
        email_prefix=f"site_log_shift_weather_{uuid4().hex[:6]}",
        organization_role="manager",
    )
    headers = contractor["headers"]  # type: ignore[assignment]
    organization_id = int(contractor.get("organization_id") or 0)

    inactive_shift = f"OFF{uuid4().hex[:5].upper()}"
    _upsert_catalog_item(
        admin,
        catalog_type="shift",
        code=inactive_shift,
        label="Inactive shift",
        is_active=False,
    )

    payload = {
        "log_type": "DAILY",
        "project_code": project_code,
        "discipline_code": discipline_code,
        "organization_id": organization_id,
        "log_date": datetime.utcnow().strftime("%Y-%m-%dT00:00:00"),
        "shift": inactive_shift,
        "weather": "CLEAR",
        "current_work_summary": "Shift validation current",
        "next_plan_summary": "Shift validation next",
        "manpower_rows": [],
        "equipment_rows": [],
        "activity_rows": [],
        "material_rows": [],
        "issue_rows": [],
        "attachment_rows": [],
    }
    invalid_create = client.post("/api/v1/site-logs/create", json=payload, headers=headers)  # type: ignore[arg-type]
    assert invalid_create.status_code == 400, invalid_create.text

    invalid_issue_payload = dict(payload)
    invalid_issue_payload["shift"] = "DAY"
    invalid_issue_payload["issue_rows"] = [{"issue_type": "UNLISTED_ISSUE", "description": "Invalid issue type"}]
    invalid_issue_create = client.post("/api/v1/site-logs/create", json=invalid_issue_payload, headers=headers)  # type: ignore[arg-type]
    assert invalid_issue_create.status_code == 400, invalid_issue_create.text

    payload["shift"] = "DAY"
    payload["issue_rows"] = [{"issue_type": "MATERIAL", "description": "Material delivery blocked", "sort_order": 0}]
    created = client.post("/api/v1/site-logs/create", json=payload, headers=headers)  # type: ignore[arg-type]
    assert created.status_code == 200, created.text
    created_data = created.json().get("data") or {}
    assert created_data.get("shift") == "DAY"
    assert created_data.get("shift_label") in {"روز", "DAY"}
    assert created_data.get("weather") == "CLEAR"
    assert created_data.get("weather_label") in {"صاف", "CLEAR"}
    created_issue = (created_data.get("issue_rows") or [])[0]
    assert created_issue.get("issue_type") == "MATERIAL"
    assert created_issue.get("issue_type_label")
    log_id = int(created_data.get("id") or 0)

    with SessionLocal() as db:
        row = db.query(SiteLog).filter(SiteLog.id == log_id).first()
        assert row is not None
        row.shift = "LEGACY_SHIFT"
        row.weather = "LEGACY_WEATHER"
        db.commit()

    unchanged_legacy = client.put(
        f"/api/v1/site-logs/{log_id}",
        json={"shift": "LEGACY_SHIFT", "weather": "LEGACY_WEATHER"},
        headers=headers,  # type: ignore[arg-type]
    )
    assert unchanged_legacy.status_code == 200, unchanged_legacy.text
    unchanged_data = unchanged_legacy.json().get("data") or {}
    assert unchanged_data.get("shift") == "LEGACY_SHIFT"
    assert unchanged_data.get("shift_label") == "LEGACY_SHIFT"
    unchanged_issue = (unchanged_data.get("issue_rows") or [])[0]
    assert unchanged_issue.get("issue_type") == "MATERIAL"

    invalid_update = client.put(
        f"/api/v1/site-logs/{log_id}",
        json={"shift": inactive_shift},
        headers=headers,  # type: ignore[arg-type]
    )
    assert invalid_update.status_code == 400, invalid_update.text
