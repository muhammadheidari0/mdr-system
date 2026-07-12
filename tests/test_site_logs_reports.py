from __future__ import annotations

import csv
from datetime import datetime
from io import StringIO
from urllib.parse import urlencode
from uuid import uuid4

from fastapi.testclient import TestClient

from app.db.models import SiteLog, SiteLogMaterialCatalog
from app.db.session import SessionLocal
from app.main import app
from tests.site_logs_helpers import (
    admin_headers,
    create_scoped_user_and_login,
    ensure_project_discipline,
)


client = TestClient(app)


def _upsert_material_catalog(
    code: str,
    *,
    label: str,
    category: str,
    main_group: str,
    technical_specs: str,
    unit: str,
) -> None:
    db = SessionLocal()
    try:
        row = db.query(SiteLogMaterialCatalog).filter(SiteLogMaterialCatalog.code == code).first()
        if row is None:
            row = SiteLogMaterialCatalog(code=code)
            db.add(row)
        row.label = label
        row.category = category
        row.main_group = main_group
        row.subgroup = technical_specs
        row.unit = unit
        row.is_active = True
        db.commit()
    finally:
        db.close()


def _create_log(
    headers: dict[str, str],
    *,
    project_code: str,
    discipline_code: str,
    organization_id: int,
    log_type: str,
    claimed_count: int,
    claimed_hours: float,
    claimed_progress: float,
    log_date: datetime | None = None,
    summary: str | None = None,
    activity_title: str = "Execution",
    material_title: str = "Cement",
    issue_description: str = "Material delivery delayed",
) -> int:
    payload = {
        "log_type": log_type,
        "project_code": project_code,
        "discipline_code": discipline_code,
        "organization_id": int(organization_id),
        "log_date": (log_date or datetime.utcnow()).strftime("%Y-%m-%dT00:00:00"),
        "weather": "CLEAR",
        "summary": summary or f"{log_type} report",
        "manpower_rows": [
            {
                "role_code": "WORKER",
                "role_label": "Worker",
                "work_location": "Zone M",
                "work_floor": "B1",
                "claimed_count": claimed_count,
                "claimed_hours": claimed_hours,
                "sort_order": 0,
            }
        ],
        "equipment_rows": [
            {
                "equipment_code": "CRN",
                "equipment_label": "Crane",
                "work_location": "North bay",
                "work_floor": "L2",
                "claimed_count": 3,
                "claimed_status": "ACTIVE",
                "claimed_hours": 6.0,
                "sort_order": 0,
            }
        ],
        "activity_rows": [
            {
                "activity_code": "A-1",
                "activity_title": activity_title,
                "block": "Block B",
                "floor": "B2",
                "claimed_progress_pct": claimed_progress,
                "sort_order": 0,
            }
        ],
        "material_rows": [
            {
                "material_code": "CEM",
                "title": material_title,
                "consumption_location": "Batching plant",
                "consumption_floor": "B3",
                "unit": "bag",
                "consumed_quantity": 2,
                "cumulative_quantity": 12,
                "sort_order": 0,
            }
        ],
        "issue_rows": [
            {
                "issue_type": "MATERIAL",
                "description": issue_description,
                "responsible_party": "Contractor",
                "due_date": datetime.utcnow().strftime("%Y-%m-%dT00:00:00"),
                "status": "OPEN",
                "note": "Procurement follow-up",
                "sort_order": 0,
            }
        ],
    }
    res = client.post("/api/v1/site-logs/create", json=payload, headers=headers)
    assert res.status_code == 200, res.text
    return int(res.json().get("data", {}).get("id") or 0)


COMMON_REPORT_COLUMNS = [
    "log_no",
    "log_date",
    "project_code",
    "discipline_code",
    "organization_name",
    "contract_number",
    "contract_subject",
    "contract_block",
    "log_type_label",
    "work_status_label",
    "shift_label",
    "status_label",
]

REPORT_SECTION_COLUMNS = {
    "general": COMMON_REPORT_COLUMNS
    + [
        "claimed_manpower_count",
        "verified_manpower_count",
        "manpower_count_delta",
        "claimed_manpower_hours",
        "verified_manpower_hours",
        "manpower_hours_delta",
        "claimed_equipment_count",
        "verified_equipment_count",
        "equipment_count_delta",
        "claimed_equipment_hours",
        "verified_equipment_hours",
        "equipment_hours_delta",
        "activity_count",
        "claimed_avg_progress_pct",
        "verified_avg_progress_pct",
        "progress_delta_pct",
        "qc_test_count",
        "qc_inspection_count",
        "qc_open_ncr_count",
        "qc_open_punch_count",
        "issue_count",
        "attachment_count",
        "log_id",
    ],
    "manpower": COMMON_REPORT_COLUMNS
    + [
        "work_section_label",
        "work_location",
        "work_floor",
        "role_code",
        "role_label",
        "claimed_count",
        "verified_count",
        "count_delta",
        "claimed_hours",
        "verified_hours",
        "hours_delta",
        "note",
        "row_attachment_count",
        "log_id",
        "row_id",
    ],
    "equipment": COMMON_REPORT_COLUMNS
    + [
        "equipment_code",
        "equipment_label",
        "work_location",
        "work_floor",
        "claimed_count",
        "verified_count",
        "count_delta",
        "claimed_status",
        "verified_status",
        "claimed_hours",
        "verified_hours",
        "hours_delta",
        "note",
        "row_attachment_count",
        "log_id",
        "row_id",
    ],
    "material": COMMON_REPORT_COLUMNS
    + [
        "material_code",
        "material_title",
        "category",
        "main_group",
        "technical_specs",
        "consumption_location",
        "consumption_floor",
        "unit",
        "consumed_quantity",
        "cumulative_quantity",
        "note",
        "row_attachment_count",
        "log_id",
        "row_id",
    ],
    "activity": COMMON_REPORT_COLUMNS
    + [
        "block",
        "floor",
        "activity_code",
        "activity_title",
        "pms_step_title",
        "unit",
        "today_quantity",
        "cumulative_quantity",
        "personnel_count",
        "claimed_progress_pct",
        "verified_progress_pct",
        "progress_delta_pct",
        "activity_status",
        "stop_reason",
        "note",
        "row_attachment_count",
        "log_id",
        "row_id",
    ],
    "issue": COMMON_REPORT_COLUMNS
    + [
        "issue_type",
        "issue_type_label",
        "description",
        "responsible_party",
        "due_date",
        "status",
        "note",
        "review_note",
        "reviewed_by_name",
        "reviewed_at",
        "row_attachment_count",
        "log_id",
        "row_id",
    ],
}


def _column_keys(payload: dict) -> list[str]:
    return [str(column.get("key") or "") for column in payload.get("columns", [])]


def _report_url(params: dict[str, object]) -> str:
    return f"/api/v1/site-logs/reports/table?{urlencode(params)}"


def _csv_url(params: dict[str, object]) -> str:
    return f"/api/v1/site-logs/reports/table.csv?{urlencode(params)}"


def _csv_header(response_content: bytes) -> list[str]:
    text = response_content.decode("utf-8-sig")
    return next(csv.reader(StringIO(text)))


def test_site_logs_reports_volume_variance_progress() -> None:
    admin = admin_headers(client)
    project_code, discipline_code = ensure_project_discipline(client, admin)
    _upsert_material_catalog(
        "CEM",
        label="Cement",
        category="Civil",
        main_group="Concrete",
        technical_specs="Portland type 2",
        unit="bag",
    )

    contractor = create_scoped_user_and_login(
        client,
        admin,
        org_type="contractor",
        project_code=project_code,
        discipline_code=discipline_code,
        email_prefix="rp_contractor",
        organization_role="manager",
    )
    consultant = create_scoped_user_and_login(
        client,
        admin,
        org_type="consultant",
        project_code=project_code,
        discipline_code=discipline_code,
        email_prefix="rp_consultant",
        organization_role="manager",
    )
    contractor_headers = contractor["headers"]  # type: ignore[assignment]
    consultant_headers = consultant["headers"]  # type: ignore[assignment]

    daily_id = _create_log(
        contractor_headers,  # type: ignore[arg-type]
        project_code=project_code,
        discipline_code=discipline_code,
        organization_id=int(contractor.get("organization_id") or 0),
        log_type="DAILY",
        claimed_count=10,
        claimed_hours=80.0,
        claimed_progress=25.0,
    )
    assert daily_id > 0
    submit_daily = client.post(f"/api/v1/site-logs/{daily_id}/submit", json={"note": "submit daily"}, headers=contractor_headers)  # type: ignore[arg-type]
    assert submit_daily.status_code == 200, submit_daily.text
    verify_daily = client.post(
        f"/api/v1/site-logs/{daily_id}/verify",
        json={
            "manpower_rows": [{"sort_order": 0, "verified_count": 8, "verified_hours": 76.0}],
            "equipment_rows": [{"sort_order": 0, "verified_count": 2, "verified_status": "IDLE", "verified_hours": 4.0}],
            "activity_rows": [{"sort_order": 0, "verified_progress_pct": 22.5}],
            "issue_rows": [{"sort_order": 0, "review_note": "Consultant asks for a recovery plan"}],
            "note": "verified",
        },
        headers=consultant_headers,  # type: ignore[arg-type]
    )
    assert verify_daily.status_code == 200, verify_daily.text
    db = SessionLocal()
    try:
        daily_row = db.query(SiteLog).filter(SiteLog.id == daily_id).first()
        assert daily_row is not None
        daily_row.work_status = "LEGACY_WORK_STATUS"
        db.commit()
    finally:
        db.close()

    weekly_id = _create_log(
        contractor_headers,  # type: ignore[arg-type]
        project_code=project_code,
        discipline_code=discipline_code,
        organization_id=int(contractor.get("organization_id") or 0),
        log_type="WEEKLY",
        claimed_count=14,
        claimed_hours=96.0,
        claimed_progress=31.0,
    )
    assert weekly_id > 0
    submit_weekly = client.post(f"/api/v1/site-logs/{weekly_id}/submit", json={"note": "submit weekly"}, headers=contractor_headers)  # type: ignore[arg-type]
    assert submit_weekly.status_code == 200, submit_weekly.text

    volume_res = client.get(
        f"/api/v1/site-logs/reports/volume?project_code={project_code}&discipline_code={discipline_code}",
        headers=admin,
    )
    assert volume_res.status_code == 200, volume_res.text
    volume_body = volume_res.json()
    assert volume_body.get("ok") is True
    by_type = volume_body.get("summary", {}).get("by_type", {})
    assert int(by_type.get("DAILY", 0)) >= 1
    assert int(by_type.get("WEEKLY", 0)) >= 1

    variance_res = client.get(
        f"/api/v1/site-logs/reports/variance?project_code={project_code}&discipline_code={discipline_code}",
        headers=admin,
    )
    assert variance_res.status_code == 200, variance_res.text
    variance_body = variance_res.json()
    assert variance_body.get("ok") is True
    assert int(variance_body.get("count", 0)) >= 1
    variance_rows = variance_body.get("data", [])
    assert any(str(row.get("log_no", "")).strip() for row in variance_rows)
    assert any(abs(float(row.get("manpower_count_delta", 0))) > 0 for row in variance_rows)
    assert any(abs(float(row.get("equipment_count_delta", 0))) > 0 for row in variance_rows)

    progress_res = client.get(
        f"/api/v1/site-logs/reports/progress?project_code={project_code}&discipline_code={discipline_code}",
        headers=admin,
    )
    assert progress_res.status_code == 200, progress_res.text
    progress_body = progress_res.json()
    assert progress_body.get("ok") is True
    assert int(progress_body.get("count", 0)) >= 1
    summary = progress_body.get("summary", {})
    assert "claimed_avg_progress_pct" in summary
    assert "verified_avg_progress_pct" in summary

    table_res = client.get(
        f"/api/v1/site-logs/reports/table?project_code={project_code}&discipline_code={discipline_code}&sort_by=log_no&sort_dir=asc&page_size=5000",
        headers=admin,
    )
    assert table_res.status_code == 200, table_res.text
    table_body = table_res.json()
    assert table_body.get("ok") is True
    assert table_body.get("columns")
    assert int(table_body.get("pagination", {}).get("total", 0)) >= 2
    table_rows = table_body.get("data", [])
    assert any(int(row.get("log_id") or 0) == daily_id for row in table_rows)
    daily_row = next(row for row in table_rows if int(row.get("log_id") or 0) == daily_id)
    assert daily_row.get("log_no")
    assert daily_row.get("status_code") == "VERIFIED"
    assert float(daily_row.get("claimed_manpower_count") or 0) == 10
    assert float(daily_row.get("verified_manpower_count") or 0) == 8
    assert float(daily_row.get("manpower_count_delta") or 0) == -2
    assert float(daily_row.get("verified_avg_progress_pct") or 0) == 22.5
    table_summary = table_body.get("summary", {})
    assert int(table_summary.get("total", 0)) >= 2
    assert int(table_summary.get("verified", 0)) >= 1

    manpower_res = client.get(
        f"/api/v1/site-logs/reports/table?project_code={project_code}&discipline_code={discipline_code}&report_section=manpower&page_size=5000",
        headers=admin,
    )
    assert manpower_res.status_code == 200, manpower_res.text
    manpower_body = manpower_res.json()
    assert manpower_body.get("report_section") == "manpower"
    assert any(column.get("key") == "role_label" for column in manpower_body.get("columns", []))
    assert any(column.get("key") == "work_location" for column in manpower_body.get("columns", []))
    assert any(column.get("key") == "work_floor" for column in manpower_body.get("columns", []))
    manpower_rows = manpower_body.get("data", [])
    assert any(
        int(row.get("log_id") or 0) == daily_id
        and row.get("role_label") == "Worker"
        and row.get("work_location") == "Zone M"
        and row.get("work_floor") == "B1"
        for row in manpower_rows
    )
    assert float(manpower_body.get("summary", {}).get("claimed_count") or 0) >= 24

    equipment_res = client.get(
        f"/api/v1/site-logs/reports/table?project_code={project_code}&discipline_code={discipline_code}&report_section=equipment&page_size=5000",
        headers=admin,
    )
    assert equipment_res.status_code == 200, equipment_res.text
    equipment_body = equipment_res.json()
    assert equipment_body.get("report_section") == "equipment"
    assert any(column.get("key") == "equipment_label" for column in equipment_body.get("columns", []))
    assert any(column.get("key") == "work_location" for column in equipment_body.get("columns", []))
    assert any(column.get("key") == "work_floor" for column in equipment_body.get("columns", []))
    assert any(
        row.get("equipment_label") == "Crane" and row.get("work_location") == "North bay" and row.get("work_floor") == "L2"
        for row in equipment_body.get("data", [])
    )

    material_res = client.get(
        f"/api/v1/site-logs/reports/table?project_code={project_code}&discipline_code={discipline_code}&report_section=material&page_size=5000",
        headers=admin,
    )
    assert material_res.status_code == 200, material_res.text
    material_body = material_res.json()
    assert material_body.get("report_section") == "material"
    assert any(column.get("key") == "material_title" for column in material_body.get("columns", []))
    assert any(column.get("key") == "category" for column in material_body.get("columns", []))
    assert any(column.get("key") == "main_group" for column in material_body.get("columns", []))
    assert any(column.get("key") == "technical_specs" for column in material_body.get("columns", []))
    assert any(column.get("key") == "consumption_location" for column in material_body.get("columns", []))
    assert any(column.get("key") == "consumption_floor" for column in material_body.get("columns", []))
    assert all(column.get("key") != "incoming_quantity" for column in material_body.get("columns", []))
    assert any(
        row.get("material_title") == "Cement"
        and row.get("category") == "Civil"
        and row.get("main_group") == "Concrete"
        and row.get("technical_specs") == "Portland type 2"
        and row.get("consumption_location") == "Batching plant"
        and row.get("consumption_floor") == "B3"
        for row in material_body.get("data", [])
    )
    assert "incoming_quantity" not in material_body.get("summary", {})
    assert float(material_body.get("summary", {}).get("consumed_quantity") or 0) >= 4

    activity_res = client.get(
        f"/api/v1/site-logs/reports/table?project_code={project_code}&discipline_code={discipline_code}&report_section=activity&page_size=5000",
        headers=admin,
    )
    assert activity_res.status_code == 200, activity_res.text
    activity_body = activity_res.json()
    assert activity_body.get("report_section") == "activity"
    activity_column_keys = [column.get("key") for column in activity_body.get("columns", [])]
    assert "location" not in activity_column_keys
    assert "block" in activity_column_keys
    assert any(column.get("key") == "activity_title" for column in activity_body.get("columns", []))
    assert any(column.get("key") == "floor" for column in activity_body.get("columns", []))
    assert any(
        row.get("activity_title") == "Execution" and row.get("block") == "Block B" and row.get("floor") == "B2"
        for row in activity_body.get("data", [])
    )

    issue_res = client.get(
        f"/api/v1/site-logs/reports/table?project_code={project_code}&discipline_code={discipline_code}&report_section=issue&page_size=5000",
        headers=admin,
    )
    assert issue_res.status_code == 200, issue_res.text
    issue_body = issue_res.json()
    assert issue_body.get("report_section") == "issue"
    assert any(column.get("key") == "description" for column in issue_body.get("columns", []))
    assert any(column.get("key") == "review_note" for column in issue_body.get("columns", []))
    assert any(
        row.get("description") == "Material delivery delayed"
        and row.get("status") == "OPEN"
        and str(row.get("review_note") or "").startswith("Consultant asks")
        for row in issue_body.get("data", [])
    )
    assert int(issue_body.get("summary", {}).get("issue_reviewed_count") or 0) >= 1

    verified_filter_res = client.get(
        f"/api/v1/site-logs/reports/table?project_code={project_code}&discipline_code={discipline_code}&status_code=VERIFIED&organization_id={contractor.get('organization_id')}&page_size=5000",
        headers=admin,
    )
    assert verified_filter_res.status_code == 200, verified_filter_res.text
    verified_rows = verified_filter_res.json().get("data", [])
    assert any(int(row.get("log_id") or 0) == daily_id for row in verified_rows)
    assert all(row.get("status_code") == "VERIFIED" for row in verified_rows)

    csv_res = client.get(
        f"/api/v1/site-logs/reports/table.csv?project_code={project_code}&discipline_code={discipline_code}",
        headers=admin,
    )
    assert csv_res.status_code == 200, csv_res.text
    assert "text/csv" in csv_res.headers.get("content-type", "")
    csv_text = csv_res.content.decode("utf-8-sig")
    header_line = csv_text.splitlines()[0]
    assert "log_no" in header_line
    assert "claimed_manpower_count" in header_line
    assert "verified_avg_progress_pct" in header_line
    assert "log_id" in header_line


def test_site_logs_report_table_and_csv_contracts() -> None:
    admin = admin_headers(client)
    project_code, discipline_code = ensure_project_discipline(client, admin)

    contractor = create_scoped_user_and_login(
        client,
        admin,
        org_type="contractor",
        project_code=project_code,
        discipline_code=discipline_code,
        email_prefix="contract_report",
        organization_role="manager",
    )
    consultant = create_scoped_user_and_login(
        client,
        admin,
        org_type="consultant",
        project_code=project_code,
        discipline_code=discipline_code,
        email_prefix="contract_report_consultant",
        organization_role="manager",
    )
    contractor_headers = contractor["headers"]  # type: ignore[assignment]
    consultant_headers = consultant["headers"]  # type: ignore[assignment]
    organization_id = int(contractor.get("organization_id") or 0)
    token = f"REPORTCONTRACT{uuid4().hex[:8].upper()}"

    draft_id = _create_log(
        contractor_headers,  # type: ignore[arg-type]
        project_code=project_code,
        discipline_code=discipline_code,
        organization_id=organization_id,
        log_type="DAILY",
        claimed_count=5,
        claimed_hours=40.0,
        claimed_progress=12.0,
        log_date=datetime(2026, 6, 20),
        summary=f"{token} draft report",
        activity_title=f"{token} draft activity",
        material_title=f"{token} draft material",
        issue_description=f"{token} draft issue",
    )
    submitted_id = _create_log(
        contractor_headers,  # type: ignore[arg-type]
        project_code=project_code,
        discipline_code=discipline_code,
        organization_id=organization_id,
        log_type="WEEKLY",
        claimed_count=7,
        claimed_hours=56.0,
        claimed_progress=24.0,
        log_date=datetime(2026, 6, 21),
        summary=f"{token} submitted report",
        activity_title=f"{token} submitted activity",
        material_title=f"{token} submitted material",
        issue_description=f"{token} submitted issue",
    )
    verified_id = _create_log(
        contractor_headers,  # type: ignore[arg-type]
        project_code=project_code,
        discipline_code=discipline_code,
        organization_id=organization_id,
        log_type="DAILY",
        claimed_count=9,
        claimed_hours=72.0,
        claimed_progress=36.0,
        log_date=datetime(2026, 6, 22),
        summary=f"{token} verified report",
        activity_title=f"{token} verified activity",
        material_title=f"{token} verified material",
        issue_description=f"{token} verified issue",
    )

    submit_submitted = client.post(
        f"/api/v1/site-logs/{submitted_id}/submit",
        json={"note": f"{token} submit"},
        headers=contractor_headers,  # type: ignore[arg-type]
    )
    assert submit_submitted.status_code == 200, submit_submitted.text
    submit_verified = client.post(
        f"/api/v1/site-logs/{verified_id}/submit",
        json={"note": f"{token} submit verified"},
        headers=contractor_headers,  # type: ignore[arg-type]
    )
    assert submit_verified.status_code == 200, submit_verified.text
    verify_res = client.post(
        f"/api/v1/site-logs/{verified_id}/verify",
        json={
            "manpower_rows": [{"sort_order": 0, "verified_count": 8, "verified_hours": 70.0}],
            "equipment_rows": [{"sort_order": 0, "verified_count": 2, "verified_status": "ACTIVE", "verified_hours": 5.5}],
            "activity_rows": [{"sort_order": 0, "verified_progress_pct": 34.0}],
            "issue_rows": [{"sort_order": 0, "review_note": f"{token} reviewed"}],
            "note": f"{token} verify",
        },
        headers=consultant_headers,  # type: ignore[arg-type]
    )
    assert verify_res.status_code == 200, verify_res.text

    json_without_auth = client.get("/api/v1/site-logs/reports/table")
    assert json_without_auth.status_code in {401, 403}, json_without_auth.text
    csv_without_auth = client.get("/api/v1/site-logs/reports/table.csv")
    assert csv_without_auth.status_code == 401, csv_without_auth.text
    bad_section = client.get(
        _report_url({"report_section": "unknown"}),
        headers=admin,
    )
    assert bad_section.status_code == 400, bad_section.text

    base_params: dict[str, object] = {
        "project_code": project_code,
        "discipline_code": discipline_code,
        "organization_id": organization_id,
        "search": token,
    }
    first_page = client.get(
        _report_url({**base_params, "page": 1, "page_size": 2, "sort_by": "log_date", "sort_dir": "asc"}),
        headers=admin,
    )
    assert first_page.status_code == 200, first_page.text
    first_page_body = first_page.json()
    assert first_page_body.get("report_section") == "general"
    assert int(first_page_body.get("pagination", {}).get("total") or 0) == 3
    assert int(first_page_body.get("pagination", {}).get("pages") or 0) == 2
    assert first_page_body.get("pagination", {}).get("has_next") is True
    assert [int(row.get("log_id") or 0) for row in first_page_body.get("data", [])] == [draft_id, submitted_id]

    second_page = client.get(
        _report_url({**base_params, "page": 2, "page_size": 2, "sort_by": "log_date", "sort_dir": "asc"}),
        headers=admin,
    )
    assert second_page.status_code == 200, second_page.text
    second_page_body = second_page.json()
    assert second_page_body.get("pagination", {}).get("has_prev") is True
    assert [int(row.get("log_id") or 0) for row in second_page_body.get("data", [])] == [verified_id]

    sorted_by_log_no = client.get(
        _report_url({**base_params, "page_size": 5000, "sort_by": "log_no", "sort_dir": "desc"}),
        headers=admin,
    )
    assert sorted_by_log_no.status_code == 200, sorted_by_log_no.text
    log_numbers = [str(row.get("log_no") or "") for row in sorted_by_log_no.json().get("data", [])]
    assert log_numbers == sorted(log_numbers, reverse=True)

    submitted_filter = client.get(
        _report_url({**base_params, "status_code": "SUBMITTED", "page_size": 5000}),
        headers=admin,
    )
    assert submitted_filter.status_code == 200, submitted_filter.text
    submitted_rows = submitted_filter.json().get("data", [])
    assert [int(row.get("log_id") or 0) for row in submitted_rows] == [submitted_id]
    assert all(row.get("status_code") == "SUBMITTED" for row in submitted_rows)

    empty_search = client.get(
        _report_url({**base_params, "search": f"{token}-NO-MATCH", "page_size": 5000}),
        headers=admin,
    )
    assert empty_search.status_code == 200, empty_search.text
    empty_body = empty_search.json()
    assert int(empty_body.get("pagination", {}).get("total") or 0) == 0
    assert empty_body.get("data") == []

    for section, expected_columns in REPORT_SECTION_COLUMNS.items():
        params = {**base_params, "report_section": section, "page_size": 5000, "sort_by": "log_no", "sort_dir": "asc"}
        table_res = client.get(_report_url(params), headers=admin)
        assert table_res.status_code == 200, table_res.text
        table_body = table_res.json()
        assert table_body.get("report_section") == section
        assert _column_keys(table_body) == expected_columns
        assert int(table_body.get("pagination", {}).get("total") or 0) == 3
        assert table_body.get("summary", {}).get("total") == 3
        first_row = table_body.get("data", [])[0]
        assert first_row.get("status_code") in {"DRAFT", "SUBMITTED", "VERIFIED"}
        assert int(first_row.get("log_id") or 0) > 0
        if section != "general":
            assert int(first_row.get("row_id") or 0) > 0

        csv_res = client.get(_csv_url(params), headers=admin)
        assert csv_res.status_code == 200, csv_res.text
        assert "text/csv" in csv_res.headers.get("content-type", "")
        assert f"site-log-report-{section}-" in csv_res.headers.get("content-disposition", "")
        assert _csv_header(csv_res.content) == expected_columns

    bi_csv_res = client.get(
        _csv_url(
            {
                **base_params,
                "report_section": "activity",
                "format": "bi",
                "page_size": 5000,
                "sort_by": "log_date",
                "sort_dir": "asc",
            }
        ),
        headers=admin,
    )
    assert bi_csv_res.status_code == 200, bi_csv_res.text
    bi_csv_text = bi_csv_res.content.decode("utf-8-sig")
    bi_rows = list(csv.DictReader(StringIO(bi_csv_text)))
    assert bi_rows
    first_bi_row = bi_rows[0]
    assert first_bi_row["log_date"] == "2026-06-20"
    assert first_bi_row["claimed_progress_pct"] == "12"
    assert float(first_bi_row["claimed_progress_pct"]) == 12.0
    assert all(ch not in first_bi_row["claimed_progress_pct"] for ch in "۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩")
    assert "/" not in first_bi_row["log_date"]

    invalid_csv_format = client.get(_csv_url({**base_params, "report_section": "general", "format": "display"}), headers=admin)
    assert invalid_csv_format.status_code == 400, invalid_csv_format.text
