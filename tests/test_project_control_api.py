from __future__ import annotations

from datetime import datetime
from uuid import uuid4

from fastapi.testclient import TestClient

from app.db.models import (
    PermitQcPermit,
    PermitQcPermitStation,
    PermitQcTemplate,
    PermitQcTemplateAssignment,
    ProjectControlActivityQcFeedback,
)
from app.db.session import SessionLocal
from app.main import app
from tests.site_logs_helpers import (
    admin_headers,
    create_scoped_user_and_login,
    ensure_project_discipline,
    ensure_org,
)


client = TestClient(app)


def _seed_activity_with_pms(
    headers: dict[str, str],
    *,
    project_code: str,
    organization_id: int,
    work_package: str | None = None,
) -> tuple[str, int, str]:
    activity_code = f"PCM{uuid4().hex[:10].upper()}"
    activity_res = client.post(
        "/api/v1/settings/site-log-activity-catalog/upsert",
        json={
            "project_code": project_code,
            "organization_id": organization_id,
            "activity_code": activity_code,
            "activity_title": "Project control measured activity",
            "default_location": "Deck A",
            "default_quantity": 123.45,
            "default_unit": "m3",
            "work_package": work_package,
            "sort_order": 10,
            "is_active": True,
        },
        headers=headers,
    )
    assert activity_res.status_code == 200, activity_res.text
    activity_id = int((activity_res.json().get("item") or {}).get("id") or 0)
    assert activity_id > 0

    template_code = f"PCPMS{uuid4().hex[:10].upper()}"
    template_res = client.post(
        "/api/v1/settings/site-log-pms/templates/upsert",
        json={
            "code": template_code,
            "title": "Project Control PMS",
            "sort_order": 10,
            "is_active": True,
            "steps": [
                {"step_code": "WORK", "step_title": "Work Done", "weight_pct": 70, "sort_order": 10, "is_active": True},
                {"step_code": "QC", "step_title": "QC Passed", "weight_pct": 30, "sort_order": 20, "is_active": True},
            ],
        },
        headers=headers,
    )
    assert template_res.status_code == 200, template_res.text
    template_id = int((template_res.json().get("item") or {}).get("id") or 0)
    assert template_id > 0

    mapping_res = client.post(
        "/api/v1/settings/site-log-pms/mappings/apply",
        json={"activity_ids": [activity_id], "template_id": template_id, "overwrite": False},
        headers=headers,
    )
    assert mapping_res.status_code == 200, mapping_res.text
    mapping_id = int(((mapping_res.json().get("items") or [{}])[0]).get("pms_mapping_id") or 0)
    assert mapping_id > 0
    return activity_code, mapping_id, template_code


def _create_submitted_site_log(
    headers: dict[str, str],
    *,
    project_code: str,
    discipline_code: str | None,
    organization_id: int,
    activity_code: str,
    mapping_id: int,
    today_quantity: float = 12.5,
    cumulative_quantity: float = 44.0,
) -> int:
    payload = {
        "log_type": "DAILY",
        "project_code": project_code,
        "discipline_code": discipline_code,
        "organization_id": organization_id,
        "log_date": datetime.utcnow().strftime("%Y-%m-%dT00:00:00"),
        "weather": "CLEAR",
        "current_work_summary": "Contractor submitted activity measurement source.",
        "activity_rows": [
            {
                "activity_code": activity_code,
                "activity_title": "Project control measured activity",
                "source_system": "CATALOG",
                "pms_mapping_id": mapping_id,
                "pms_step_code": "WORK",
                "block": "Deck A",
                "floor": "L01",
                "unit": "m3",
                "today_quantity": today_quantity,
                "cumulative_quantity": cumulative_quantity,
                "claimed_progress_pct": 42.0,
                "sort_order": 0,
            }
        ],
    }
    create_res = client.post("/api/v1/site-logs/create", json=payload, headers=headers)
    assert create_res.status_code == 200, create_res.text
    log_id = int((create_res.json().get("data") or {}).get("id") or 0)
    assert log_id > 0

    submit_res = client.post(f"/api/v1/site-logs/{log_id}/submit", json={"note": "submitted"}, headers=headers)
    assert submit_res.status_code == 200, submit_res.text
    assert (submit_res.json().get("data") or {}).get("status_code") == "SUBMITTED"
    return log_id


def _seed_project_control_measurement(
    headers: dict[str, str],
    *,
    work_package: str | None = None,
) -> dict[str, object]:
    project_code, discipline_code = ensure_project_discipline(client, headers)
    contractor = create_scoped_user_and_login(
        client,
        headers,
        org_type="contractor",
        project_code=project_code,
        discipline_code=discipline_code,
        email_prefix="pc_contractor",
        organization_role="manager",
    )
    contractor_headers = contractor["headers"]  # type: ignore[assignment]
    organization_id = int(contractor.get("organization_id") or 0)
    activity_code, mapping_id, template_code = _seed_activity_with_pms(
        headers,
        project_code=project_code,
        organization_id=organization_id,
        work_package=work_package,
    )
    log_id = _create_submitted_site_log(
        contractor_headers,  # type: ignore[arg-type]
        project_code=project_code,
        discipline_code=discipline_code,
        organization_id=organization_id,
        activity_code=activity_code,
        mapping_id=mapping_id,
    )
    return {
        "project_code": project_code,
        "discipline_code": discipline_code,
        "organization_id": organization_id,
        "activity_code": activity_code,
        "mapping_id": mapping_id,
        "template_code": template_code,
        "log_id": log_id,
        "work_package": work_package,
        "contractor_headers": contractor_headers,
    }


def _measurement_row(headers: dict[str, str], *, project_code: str, activity_code: str) -> dict[str, object]:
    list_res = client.get(
        f"/api/v1/project-control/activity-measurements?project_code={project_code}&activity_code={activity_code}",
        headers=headers,
    )
    assert list_res.status_code == 200, list_res.text
    rows = list_res.json().get("data") or []
    assert len(rows) == 1
    return rows[0]


def _activity_catalog_row(headers: dict[str, str], *, project_code: str, activity_code: str) -> dict[str, object]:
    response = client.get(
        f"/api/v1/settings/site-log-activity-catalog?project_code={project_code}&search={activity_code}",
        headers=headers,
    )
    assert response.status_code == 200, response.text
    rows = response.json().get("items") or []
    match = next((row for row in rows if str(row.get("activity_code") or "").upper() == activity_code.upper()), None)
    assert match is not None
    return match


def _create_project(headers: dict[str, str], *, prefix: str = "PCP") -> str:
    code = f"{prefix}{uuid4().hex[:6].upper()}"
    response = client.post(
        "/api/v1/settings/projects/upsert",
        json={"code": code, "project_name": f"Project Control Project {code}", "is_active": True},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    return code


def _create_contract(headers: dict[str, str], project_code: str) -> tuple[int, int, str]:
    org_code = f"PCBOQORG{uuid4().hex[:6].upper()}"
    response = client.post(
        "/api/v1/settings/organizations/upsert",
        json={
            "code": org_code,
            "name": f"Project Control BOQ Organization {org_code}",
            "org_type": "contractor",
            "is_active": True,
            "contracts": [
                {
                    "contract_number": f"PC-BOQ-CNT-{uuid4().hex[:5].upper()}",
                    "subject": "Project control payment BOQ scoped contract",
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


def _seed_payment_boq(
    headers: dict[str, str],
    *,
    project_code: str,
    organization_id: int,
    organization_contract_id: int | None = None,
    title: str = "Verified payment work item",
    contract_quantity: float = 100.0,
    unit_rate: float = 250.0,
    unit: str = "m3",
    is_active: bool = True,
) -> int:
    response = client.post(
        "/api/v1/settings/payment-contract-items/upsert",
        json={
            "project_code": project_code,
            "organization_id": organization_id,
            "organization_contract_id": organization_contract_id,
            "item_code": f"BOQ-{uuid4().hex[:6].upper()}",
            "title": title,
            "unit": unit,
            "contract_quantity": contract_quantity,
            "unit_rate": unit_rate,
            "sort_order": 10,
            "is_active": is_active,
        },
        headers=headers,
    )
    assert response.status_code == 200, response.text
    item_id = int((response.json().get("item") or {}).get("id") or 0)
    assert item_id > 0
    return item_id


def _link_activity_boq(
    headers: dict[str, str],
    *,
    project_code: str,
    activity_code: str,
    payment_contract_item_id: int,
) -> dict[str, object]:
    activity = _activity_catalog_row(headers, project_code=project_code, activity_code=activity_code)
    response = client.post(
        "/api/v1/settings/site-log-activity-catalog/bulk-update",
        json={
            "activity_ids": [int(activity["id"])],
            "payment_contract_item_id": payment_contract_item_id,
        },
        headers=headers,
    )
    assert response.status_code == 200, response.text
    return activity


def _seed_and_link_payment_boq(
    headers: dict[str, str],
    *,
    project_code: str,
    organization_id: int,
    activity_code: str,
    title: str = "Verified payment work item",
    contract_quantity: float = 100.0,
    unit_rate: float = 250.0,
) -> int:
    item_id = _seed_payment_boq(
        headers,
        project_code=project_code,
        organization_id=organization_id,
        title=title,
        contract_quantity=contract_quantity,
        unit_rate=unit_rate,
    )
    _link_activity_boq(
        headers,
        project_code=project_code,
        activity_code=activity_code,
        payment_contract_item_id=item_id,
    )
    return item_id


def _payment_work_activity_row(headers: dict[str, str], *, project_code: str, activity_code: str) -> dict[str, object]:
    response = client.get(
        f"/api/v1/project-control/payment-work-activities?project_code={project_code}&activity_code={activity_code}",
        headers=headers,
    )
    assert response.status_code == 200, response.text
    rows = response.json().get("data") or []
    assert len(rows) == 1
    return rows[0]


def _seed_permit_qc_contract(
    *,
    project_code: str,
    discipline_code: str,
    work_package: str,
    assignment: bool,
    permits: list[dict[str, object]] | None = None,
) -> list[dict[str, object]]:
    created: list[dict[str, object]] = []
    with SessionLocal() as db:
        template = PermitQcTemplate(
            code=f"PCQT{uuid4().hex[:8].upper()}",
            name=f"Project Control QC {work_package}",
            project_code=project_code,
            discipline_code=discipline_code,
            is_active=True,
            is_default=False,
        )
        db.add(template)
        db.flush()
        if assignment:
            db.add(
                PermitQcTemplateAssignment(
                    template_id=int(template.id),
                    project_code=project_code,
                    discipline_code=discipline_code,
                    work_package=work_package,
                    priority=100,
                    is_active=True,
                )
            )
        for index, spec in enumerate(permits or [], start=1):
            status_code = str(spec.get("status_code") or "DRAFT").upper()
            permit = PermitQcPermit(
                permit_no=f"{project_code}-PCQ-{uuid4().hex[:6]}".upper(),
                permit_date=datetime.utcnow(),
                title=f"Project control linked permit {index}",
                status_code=status_code,
                project_code=project_code,
                discipline_code=discipline_code,
                work_package=work_package,
                template_id=int(template.id),
            )
            db.add(permit)
            db.flush()
            station_ids: list[int] = []
            for station_index, station_status in enumerate(spec.get("stations") or [], start=1):
                station = PermitQcPermitStation(
                    permit_id=int(permit.id),
                    station_key=f"S{station_index}",
                    station_label=f"Station {station_index}",
                    is_required=True,
                    sort_order=station_index,
                    status_code=str(station_status or "PENDING").upper(),
                )
                db.add(station)
                db.flush()
                station_ids.append(int(station.id))
            created.append({"permit_id": int(permit.id), "status_code": status_code, "station_ids": station_ids})
        db.commit()
    return created


def test_payment_work_activities_include_rows_without_boq_as_blocked() -> None:
    admin = admin_headers(client)
    context = _seed_project_control_measurement(admin)
    project_code = str(context["project_code"])
    activity_code = str(context["activity_code"])

    payment_row = _payment_work_activity_row(admin, project_code=project_code, activity_code=activity_code)
    row_id = int(payment_row.get("row_id") or 0)
    assert row_id > 0
    assert payment_row.get("boq_items") == []
    assert payment_row.get("boq_items_loaded") is True
    assert int(payment_row.get("boq_item_count") or 0) == 0
    assert payment_row.get("can_verify") is False
    assert any((item or {}).get("code") == "MISSING_BOQ" for item in payment_row.get("blockers") or [])

    detail_res = client.get(
        f"/api/v1/project-control/payment-work-activities/{row_id}/boq",
        headers=admin,
    )
    assert detail_res.status_code == 200, detail_res.text
    detail_row = detail_res.json().get("data") or {}
    assert detail_row.get("boq_items") == []
    assert detail_row.get("boq_items_loaded") is True
    assert int(detail_row.get("boq_item_count") or 0) == 0

    blocked = client.post(
        f"/api/v1/project-control/activity-measurements/{row_id}/transition",
        json={"target": "VERIFIED"},
        headers=admin,
    )
    assert blocked.status_code == 400, blocked.text
    assert "BOQ" in str((blocked.json() or {}).get("detail") or "")

    report_res = client.get(
        f"/api/v1/project-control/payment-work-report?project_code={project_code}&activity_code={activity_code}",
        headers=admin,
    )
    assert report_res.status_code == 200, report_res.text
    report = report_res.json()
    assert report.get("data") == []
    report_summary = report.get("summary") or {}
    assert report_summary.get("warning_count") == 1
    assert report_summary.get("missing_boq_count") == 1
    assert report_summary.get("unverified_source_count") == 1

    csv_res = client.get(
        f"/api/v1/project-control/payment-work-report.csv?project_code={project_code}&activity_code={activity_code}",
        headers=admin,
    )
    assert csv_res.status_code == 200, csv_res.text
    assert activity_code not in csv_res.content.decode("utf-8-sig")


def test_payment_work_quick_filter_applies_before_pagination() -> None:
    admin = admin_headers(client)
    work_package = f"WP-QF-{uuid4().hex[:6].upper()}"
    no_boq_context = _seed_project_control_measurement(admin, work_package=work_package)
    with_boq_context = _seed_project_control_measurement(admin, work_package=work_package)
    pending_boq_context = _seed_project_control_measurement(admin, work_package=work_package)
    ready_boq_context = _seed_project_control_measurement(admin, work_package=work_package)
    payment_item_id = _seed_and_link_payment_boq(
        admin,
        project_code=str(with_boq_context["project_code"]),
        organization_id=int(with_boq_context["organization_id"]),
        activity_code=str(with_boq_context["activity_code"]),
    )
    _seed_and_link_payment_boq(
        admin,
        project_code=str(pending_boq_context["project_code"]),
        organization_id=int(pending_boq_context["organization_id"]),
        activity_code=str(pending_boq_context["activity_code"]),
    )
    ready_payment_item_id = _seed_and_link_payment_boq(
        admin,
        project_code=str(ready_boq_context["project_code"]),
        organization_id=int(ready_boq_context["organization_id"]),
        activity_code=str(ready_boq_context["activity_code"]),
    )
    with_boq_measurement = _measurement_row(
        admin,
        project_code=str(with_boq_context["project_code"]),
        activity_code=str(with_boq_context["activity_code"]),
    )
    with_boq_row_id = int(with_boq_measurement.get("row_id") or 0)
    assert with_boq_row_id > 0
    qc_response = client.patch(
        f"/api/v1/project-control/activity-measurements/{with_boq_row_id}",
        json={"qc_status": "PASSED"},
        headers=admin,
    )
    assert qc_response.status_code == 200, qc_response.text
    boq_quantity_response = client.patch(
        f"/api/v1/project-control/payment-work-activities/{with_boq_row_id}/boq/{payment_item_id}",
        json={"supervisor_approved_quantity": 10.0},
        headers=admin,
    )
    assert boq_quantity_response.status_code == 200, boq_quantity_response.text
    verified_response = client.post(
        f"/api/v1/project-control/activity-measurements/{with_boq_row_id}/transition",
        json={"target": "VERIFIED"},
        headers=admin,
    )
    assert verified_response.status_code == 200, verified_response.text

    pending_boq_measurement = _measurement_row(
        admin,
        project_code=str(pending_boq_context["project_code"]),
        activity_code=str(pending_boq_context["activity_code"]),
    )
    pending_boq_row_id = int(pending_boq_measurement.get("row_id") or 0)
    assert pending_boq_row_id > 0
    failed_qc_response = client.patch(
        f"/api/v1/project-control/activity-measurements/{pending_boq_row_id}",
        json={"qc_status": "FAILED"},
        headers=admin,
    )
    assert failed_qc_response.status_code == 200, failed_qc_response.text

    ready_boq_measurement = _measurement_row(
        admin,
        project_code=str(ready_boq_context["project_code"]),
        activity_code=str(ready_boq_context["activity_code"]),
    )
    ready_boq_row_id = int(ready_boq_measurement.get("row_id") or 0)
    assert ready_boq_row_id > 0
    ready_qc_response = client.patch(
        f"/api/v1/project-control/activity-measurements/{ready_boq_row_id}",
        json={"qc_status": "PASSED"},
        headers=admin,
    )
    assert ready_qc_response.status_code == 200, ready_qc_response.text
    ready_boq_quantity_response = client.patch(
        f"/api/v1/project-control/payment-work-activities/{ready_boq_row_id}/boq/{ready_payment_item_id}",
        json={"supervisor_approved_quantity": 7.0},
        headers=admin,
    )
    assert ready_boq_quantity_response.status_code == 200, ready_boq_quantity_response.text

    response = client.get(
        f"/api/v1/project-control/payment-work-activities?work_package={work_package}&page_size=1&quick_filter=no_boq",
        headers=admin,
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    rows = payload.get("data") or []
    summary = payload.get("summary") or {}
    quick_counts = summary.get("quick_filter_counts") or {}

    assert payload.get("pagination", {}).get("total") == 1
    assert summary.get("source_total") == 4
    assert quick_counts.get("all") == 4
    assert quick_counts.get("no_boq") == 1
    assert len(rows) == 1
    assert rows[0].get("activity_code") == no_boq_context["activity_code"]
    assert rows[0].get("boq_item_count") == 0

    light_response = client.get(
        (
            f"/api/v1/project-control/payment-work-activities?work_package={work_package}"
            "&page_size=1&quick_filter=no_boq&include_summary=false"
        ),
        headers=admin,
    )
    assert light_response.status_code == 200, light_response.text
    light_payload = light_response.json()
    assert light_payload.get("summary") == {}
    assert light_payload.get("pagination", {}).get("total") == 1

    light_no_boq_response = client.get(
        (
            f"/api/v1/project-control/payment-work-activities?work_package={work_package}"
            "&page_size=1&quick_filter=no_boq&include_summary=false&include_boq_items=false"
        ),
        headers=admin,
    )
    assert light_no_boq_response.status_code == 200, light_no_boq_response.text
    light_no_boq_payload = light_no_boq_response.json()
    light_no_boq_rows = light_no_boq_payload.get("data") or []
    assert light_no_boq_payload.get("summary") == {}
    assert light_no_boq_payload.get("pagination", {}).get("total") == 1
    assert len(light_no_boq_rows) == 1
    assert light_no_boq_rows[0].get("activity_code") == no_boq_context["activity_code"]
    assert "boq_items" not in light_no_boq_rows[0]

    light_verified_response = client.get(
        (
            f"/api/v1/project-control/payment-work-activities?work_package={work_package}"
            "&page_size=1&quick_filter=verified&include_summary=false&include_boq_items=false"
        ),
        headers=admin,
    )
    assert light_verified_response.status_code == 200, light_verified_response.text
    light_verified_payload = light_verified_response.json()
    light_verified_rows = light_verified_payload.get("data") or []
    assert light_verified_payload.get("summary") == {}
    assert light_verified_payload.get("pagination", {}).get("total") == 1
    assert len(light_verified_rows) == 1
    assert light_verified_rows[0].get("activity_code") == with_boq_context["activity_code"]
    assert light_verified_rows[0].get("measurement_status") == "VERIFIED"
    assert "boq_items" not in light_verified_rows[0]

    light_verified_project_response = client.get(
        (
            f"/api/v1/project-control/payment-work-activities?project_code={with_boq_context['project_code']}"
            f"&work_package={work_package}"
            "&page_size=1&quick_filter=verified&include_summary=false&include_boq_items=false"
        ),
        headers=admin,
    )
    assert light_verified_project_response.status_code == 200, light_verified_project_response.text
    light_verified_project_payload = light_verified_project_response.json()
    light_verified_project_rows = light_verified_project_payload.get("data") or []
    assert light_verified_project_payload.get("pagination", {}).get("total") == 1
    assert len(light_verified_project_rows) == 1
    assert light_verified_project_rows[0].get("activity_code") == with_boq_context["activity_code"]
    assert light_verified_project_rows[0].get("measurement_status") == "VERIFIED"
    assert "boq_items" not in light_verified_project_rows[0]

    light_pending_response = client.get(
        (
            f"/api/v1/project-control/payment-work-activities?work_package={work_package}"
            "&page_size=1&quick_filter=pending&include_summary=false&include_boq_items=false"
        ),
        headers=admin,
    )
    assert light_pending_response.status_code == 200, light_pending_response.text
    light_pending_payload = light_pending_response.json()
    light_pending_rows = light_pending_payload.get("data") or []
    assert light_pending_payload.get("summary") == {}
    assert light_pending_payload.get("pagination", {}).get("total") == 1
    assert len(light_pending_rows) == 1
    assert light_pending_rows[0].get("activity_code") == pending_boq_context["activity_code"]
    assert light_pending_rows[0].get("effective_qc_status") == "FAILED"
    assert int(light_pending_rows[0].get("boq_item_count") or 0) == 1
    assert int(light_pending_rows[0].get("boq_supervisor_done_count") or 0) == 0
    assert "boq_items" not in light_pending_rows[0]

    light_pending_no_qc_response = client.get(
        (
            f"/api/v1/project-control/payment-work-activities?work_package={work_package}"
            "&page_size=1&quick_filter=pending&include_summary=false&include_boq_items=false&include_qc=false"
        ),
        headers=admin,
    )
    assert light_pending_no_qc_response.status_code == 200, light_pending_no_qc_response.text
    light_pending_no_qc_payload = light_pending_no_qc_response.json()
    light_pending_no_qc_rows = light_pending_no_qc_payload.get("data") or []
    assert len(light_pending_no_qc_rows) == 1
    assert light_pending_no_qc_rows[0].get("activity_code") == pending_boq_context["activity_code"]
    assert light_pending_no_qc_rows[0].get("qc_included") is False
    assert "effective_qc_status" not in light_pending_no_qc_rows[0]
    assert "qc_status" not in light_pending_no_qc_rows[0]
    assert "boq_items" not in light_pending_no_qc_rows[0]

    light_supervisor_done_response = client.get(
        (
            f"/api/v1/project-control/payment-work-activities?work_package={work_package}"
            "&page_size=10&quick_filter=supervisor_done&include_summary=false&include_boq_items=false"
        ),
        headers=admin,
    )
    assert light_supervisor_done_response.status_code == 200, light_supervisor_done_response.text
    light_supervisor_done_payload = light_supervisor_done_response.json()
    light_supervisor_done_rows = light_supervisor_done_payload.get("data") or []
    assert light_supervisor_done_payload.get("summary") == {}
    assert light_supervisor_done_payload.get("pagination", {}).get("total") == 2
    assert {row.get("activity_code") for row in light_supervisor_done_rows} == {
        with_boq_context["activity_code"],
        ready_boq_context["activity_code"],
    }
    assert all(int(row.get("boq_item_count") or 0) == 1 for row in light_supervisor_done_rows)
    assert all(int(row.get("boq_supervisor_done_count") or 0) == 1 for row in light_supervisor_done_rows)
    assert all("boq_items" not in row for row in light_supervisor_done_rows)

    light_ready_response = client.get(
        (
            f"/api/v1/project-control/payment-work-activities?work_package={work_package}"
            "&page_size=1&quick_filter=ready&include_summary=false&include_boq_items=false"
        ),
        headers=admin,
    )
    assert light_ready_response.status_code == 200, light_ready_response.text
    light_ready_payload = light_ready_response.json()
    light_ready_rows = light_ready_payload.get("data") or []
    assert light_ready_payload.get("summary") == {}
    assert light_ready_payload.get("pagination", {}).get("total") == 1
    assert len(light_ready_rows) == 1
    assert light_ready_rows[0].get("activity_code") == ready_boq_context["activity_code"]
    assert light_ready_rows[0].get("measurement_status") != "VERIFIED"
    assert light_ready_rows[0].get("can_verify") is True
    assert "boq_items" not in light_ready_rows[0]

    light_qc_failed_response = client.get(
        (
            f"/api/v1/project-control/payment-work-activities?work_package={work_package}"
            "&page_size=1&quick_filter=qc_failed&include_summary=false&include_boq_items=false&include_qc=false"
        ),
        headers=admin,
    )
    assert light_qc_failed_response.status_code == 200, light_qc_failed_response.text
    light_qc_failed_payload = light_qc_failed_response.json()
    light_qc_failed_rows = light_qc_failed_payload.get("data") or []
    assert light_qc_failed_payload.get("summary") == {}
    assert light_qc_failed_payload.get("pagination", {}).get("total") == 1
    assert len(light_qc_failed_rows) == 1
    assert light_qc_failed_rows[0].get("activity_code") == pending_boq_context["activity_code"]
    assert light_qc_failed_rows[0].get("qc_included") is True
    assert light_qc_failed_rows[0].get("effective_qc_status") == "FAILED"
    assert "boq_items" not in light_qc_failed_rows[0]

    light_warning_page_1 = client.get(
        (
            f"/api/v1/project-control/payment-work-activities?work_package={work_package}"
            "&page_size=1&quick_filter=warning&include_summary=false&include_boq_items=false&page=1"
        ),
        headers=admin,
    )
    light_warning_page_2 = client.get(
        (
            f"/api/v1/project-control/payment-work-activities?work_package={work_package}"
            "&page_size=1&quick_filter=warning&include_summary=false&include_boq_items=false&page=2"
        ),
        headers=admin,
    )
    assert light_warning_page_1.status_code == 200, light_warning_page_1.text
    assert light_warning_page_2.status_code == 200, light_warning_page_2.text
    light_warning_payload_1 = light_warning_page_1.json()
    light_warning_payload_2 = light_warning_page_2.json()
    assert light_warning_payload_1.get("summary") == {}
    assert light_warning_payload_1.get("pagination", {}).get("total") == 2
    light_warning_rows = (light_warning_payload_1.get("data") or []) + (light_warning_payload_2.get("data") or [])
    assert {row.get("activity_code") for row in light_warning_rows} == {
        no_boq_context["activity_code"],
        pending_boq_context["activity_code"],
    }
    assert all("boq_items" not in row for row in light_warning_rows)

    warning_page_work_package = f"WP-WARN-PAGE-{uuid4().hex[:6].upper()}"
    warning_page_contexts = [
        _seed_project_control_measurement(admin, work_package=warning_page_work_package)
        for _ in range(4)
    ]
    warning_page_1_response = client.get(
        (
            f"/api/v1/project-control/payment-work-activities?work_package={warning_page_work_package}"
            "&page_size=3&quick_filter=warning&include_summary=false&include_boq_items=false&page=1"
        ),
        headers=admin,
    )
    warning_page_2_response = client.get(
        (
            f"/api/v1/project-control/payment-work-activities?work_package={warning_page_work_package}"
            "&page_size=3&quick_filter=warning&include_summary=false&include_boq_items=false&page=2"
        ),
        headers=admin,
    )
    assert warning_page_1_response.status_code == 200, warning_page_1_response.text
    assert warning_page_2_response.status_code == 200, warning_page_2_response.text
    warning_page_1_payload = warning_page_1_response.json()
    warning_page_2_payload = warning_page_2_response.json()
    warning_page_1_rows = warning_page_1_payload.get("data") or []
    warning_page_2_rows = warning_page_2_payload.get("data") or []
    assert warning_page_1_payload.get("summary") == {}
    assert warning_page_1_payload.get("pagination", {}).get("total") == 4
    assert warning_page_1_payload.get("pagination", {}).get("has_next") is True
    assert len(warning_page_1_rows) == 3
    assert len(warning_page_2_rows) == 1
    assert {row.get("activity_code") for row in warning_page_1_rows + warning_page_2_rows} == {
        context["activity_code"] for context in warning_page_contexts
    }
    assert all("boq_items" not in row for row in warning_page_1_rows + warning_page_2_rows)

    light_all_page_1 = client.get(
        (
            f"/api/v1/project-control/payment-work-activities?work_package={work_package}"
            "&page_size=1&quick_filter=all&include_summary=false&include_boq_items=false&page=1"
        ),
        headers=admin,
    )
    light_all_page_2 = client.get(
        (
            f"/api/v1/project-control/payment-work-activities?work_package={work_package}"
            "&page_size=1&quick_filter=all&include_summary=false&include_boq_items=false&page=2"
        ),
        headers=admin,
    )
    light_all_page_3 = client.get(
        (
            f"/api/v1/project-control/payment-work-activities?work_package={work_package}"
            "&page_size=1&quick_filter=all&include_summary=false&include_boq_items=false&page=3"
        ),
        headers=admin,
    )
    light_all_page_4 = client.get(
        (
            f"/api/v1/project-control/payment-work-activities?work_package={work_package}"
            "&page_size=1&quick_filter=all&include_summary=false&include_boq_items=false&page=4"
        ),
        headers=admin,
    )
    assert light_all_page_1.status_code == 200, light_all_page_1.text
    assert light_all_page_2.status_code == 200, light_all_page_2.text
    assert light_all_page_3.status_code == 200, light_all_page_3.text
    assert light_all_page_4.status_code == 200, light_all_page_4.text
    light_all_payload_1 = light_all_page_1.json()
    light_all_payload_2 = light_all_page_2.json()
    light_all_payload_3 = light_all_page_3.json()
    light_all_payload_4 = light_all_page_4.json()
    assert light_all_payload_1.get("summary") == {}
    assert light_all_payload_1.get("pagination", {}).get("total") == 4
    assert light_all_payload_1.get("pagination", {}).get("pages") == 4
    light_all_rows = (
        (light_all_payload_1.get("data") or [])
        + (light_all_payload_2.get("data") or [])
        + (light_all_payload_3.get("data") or [])
        + (light_all_payload_4.get("data") or [])
    )
    assert len(light_all_rows) == 4
    assert {row.get("activity_code") for row in light_all_rows} == {
        no_boq_context["activity_code"],
        with_boq_context["activity_code"],
        pending_boq_context["activity_code"],
        ready_boq_context["activity_code"],
    }
    assert all("boq_items" not in row for row in light_all_rows)

    summary_response = client.get(
        (
            f"/api/v1/project-control/payment-work-activities/summary?work_package={work_package}"
            "&quick_filter=no_boq"
        ),
        headers=admin,
    )
    assert summary_response.status_code == 200, summary_response.text
    summary_payload = summary_response.json()
    summary_only = summary_payload.get("summary") or {}
    summary_quick_counts = summary_only.get("quick_filter_counts") or {}
    assert "data" not in summary_payload
    assert summary_only.get("total") == 1
    assert summary_only.get("source_total") == 4
    assert summary_quick_counts.get("all") == 4
    assert summary_quick_counts.get("no_boq") == 1
    assert summary_quick_counts.get("pending") == 1
    assert summary_quick_counts.get("supervisor_done") == 2
    assert summary_quick_counts.get("ready") == 1
    assert summary_quick_counts.get("qc_failed") == 1


def test_payment_work_verify_allows_qc_warning_and_zero_supervisor_quantity() -> None:
    admin = admin_headers(client)
    context = _seed_project_control_measurement(admin)
    project_code = str(context["project_code"])
    activity_code = str(context["activity_code"])
    payment_item_id = _seed_and_link_payment_boq(
        admin,
        project_code=project_code,
        organization_id=int(context["organization_id"]),
        activity_code=activity_code,
    )

    pending_row = _payment_work_activity_row(admin, project_code=project_code, activity_code=activity_code)
    row_id = int(pending_row.get("row_id") or 0)
    assert row_id > 0
    assert pending_row.get("can_verify") is False
    assert any((item or {}).get("code") == "MISSING_SUPERVISOR_QUANTITY" for item in pending_row.get("blockers") or [])
    assert any((item or {}).get("code") == "QC_PENDING" for item in pending_row.get("warnings") or [])

    zero_res = client.patch(
        f"/api/v1/project-control/payment-work-activities/{row_id}/boq/{payment_item_id}",
        json={"specialist_approved_quantity": 0, "supervisor_approved_quantity": 0},
        headers=admin,
    )
    assert zero_res.status_code == 200, zero_res.text
    zero_row = zero_res.json().get("data") or {}
    assert zero_row.get("can_verify") is True
    assert zero_row.get("blockers") == []
    assert any((item or {}).get("code") == "QC_PENDING" for item in zero_row.get("warnings") or [])
    zero_item = (zero_row.get("boq_items") or [])[0]
    assert zero_item.get("supervisor_approved_quantity") == 0
    assert zero_item.get("gross_amount") == 0

    verified_res = client.post(
        f"/api/v1/project-control/activity-measurements/{row_id}/transition",
        json={"target": "VERIFIED"},
        headers=admin,
    )
    assert verified_res.status_code == 200, verified_res.text
    verified_row = verified_res.json().get("data") or {}
    assert verified_row.get("measurement_status") == "VERIFIED"
    assert verified_row.get("effective_qc_status") == "PENDING"

    report_res = client.get(
        f"/api/v1/project-control/payment-work-report?project_code={project_code}&activity_code={activity_code}",
        headers=admin,
    )
    assert report_res.status_code == 200, report_res.text
    lines = report_res.json().get("data") or []
    assert len(lines) == 1
    assert int(lines[0].get("payment_contract_item_id") or 0) == payment_item_id
    assert lines[0].get("verified_quantity") == 0
    assert lines[0].get("gross_amount") == 0
    assert (report_res.json().get("summary") or {}).get("warning_count") == 0


def test_project_control_activity_measurement_flow_and_exports() -> None:
    admin = admin_headers(client)
    project_code, discipline_code = ensure_project_discipline(client, admin)
    contractor = create_scoped_user_and_login(
        client,
        admin,
        org_type="contractor",
        project_code=project_code,
        discipline_code=discipline_code,
        email_prefix="pc_contractor",
        organization_role="manager",
    )
    contractor_headers = contractor["headers"]  # type: ignore[assignment]
    organization_id = int(contractor.get("organization_id") or 0)

    activity_code, mapping_id, template_code = _seed_activity_with_pms(
        admin,
        project_code=project_code,
        organization_id=organization_id,
    )
    payment_item_id = _seed_and_link_payment_boq(
        admin,
        project_code=project_code,
        organization_id=organization_id,
        activity_code=activity_code,
    )
    log_id = _create_submitted_site_log(
        contractor_headers,  # type: ignore[arg-type]
        project_code=project_code,
        discipline_code=discipline_code,
        organization_id=organization_id,
        activity_code=activity_code,
        mapping_id=mapping_id,
    )

    list_res = client.get(
        f"/api/v1/project-control/activity-measurements?project_code={project_code}&activity_code={activity_code}",
        headers=admin,
    )
    assert list_res.status_code == 200, list_res.text
    body = list_res.json()
    assert body.get("ok") is True
    rows = body.get("data") or []
    assert len(rows) == 1
    row = rows[0]
    row_id = int(row.get("row_id") or 0)
    assert row_id > 0
    assert int(row.get("log_id") or 0) == log_id
    assert row.get("measurement_status") == "DRAFT"
    assert row.get("qc_status") == "PENDING"
    assert row.get("qc_source") == "MANUAL"
    assert row.get("effective_qc_status") == "PENDING"
    assert row.get("linked_count") == 0
    assert row.get("assignment_required") is False
    assert row.get("pms_template_code") == template_code
    assert row.get("block") == "Deck A"
    assert row.get("floor") == "L01"
    assert "location" not in row
    assert row.get("specialist_approved_quantity") is None
    assert row.get("specialist_approved_at") is None
    assert row.get("specialist_approved_by_user_id") is None
    assert row.get("supervisor_approved_quantity") is None
    assert row.get("supervisor_approved_at") is None
    assert row.get("supervisor_approved_by_user_id") is None
    assert row.get("supervisor_pms_step_code") is None
    assert [step.get("step_code") for step in row.get("pms_steps", [])] == ["WORK", "QC"]

    patch_res = client.patch(
        f"/api/v1/project-control/activity-measurements/{row_id}",
        json={
            "supervisor_today_quantity": 11.0,
            "supervisor_cumulative_quantity": 43.0,
            "supervisor_unit": "m3",
            "supervisor_pms_step_code": "QC",
            "verified_progress_pct": 40.0,
        },
        headers=admin,
    )
    assert patch_res.status_code == 200, patch_res.text
    patched = patch_res.json().get("data") or {}
    assert patched.get("measurement_status") == "MEASURED"
    assert float(patched.get("supervisor_today_quantity") or 0) == 11.0
    assert patched.get("specialist_approved_quantity") is None
    assert patched.get("supervisor_pms_step_code") == "QC"
    assert patched.get("supervisor_pms_step_title") == "QC Passed"
    assert float(patched.get("supervisor_pms_step_weight_pct") or 0) == 30.0

    payment_activity = _payment_work_activity_row(admin, project_code=project_code, activity_code=activity_code)
    boq_items = payment_activity.get("boq_items") or []
    assert len(boq_items) == 1
    assert int(boq_items[0].get("payment_contract_item_id") or 0) == payment_item_id
    assert boq_items[0].get("specialist_approved_quantity") is None
    assert boq_items[0].get("supervisor_approved_quantity") is None
    light_payment_res = client.get(
        (
            f"/api/v1/project-control/payment-work-activities?project_code={project_code}"
            f"&activity_code={activity_code}&include_boq_items=false"
        ),
        headers=admin,
    )
    assert light_payment_res.status_code == 200, light_payment_res.text
    light_payment_rows = light_payment_res.json().get("data") or []
    assert len(light_payment_rows) == 1
    light_payment_row = light_payment_rows[0]
    assert "boq_items" not in light_payment_row
    assert light_payment_row.get("boq_items_loaded") is False
    assert int(light_payment_row.get("boq_item_count") or 0) == 1
    light_payment_summary = light_payment_res.json().get("summary") or {}
    assert int(light_payment_summary.get("boq_item_count") or 0) == 1
    assert int(light_payment_summary.get("pending_boq_count") or 0) == 1
    assert int(light_payment_summary.get("missing_supervisor_quantity_count") or 0) == 1

    boq_detail_res = client.get(
        f"/api/v1/project-control/payment-work-activities/{row_id}/boq",
        headers=admin,
    )
    assert boq_detail_res.status_code == 200, boq_detail_res.text
    boq_detail = boq_detail_res.json().get("data") or {}
    assert boq_detail.get("boq_items_loaded") is True
    detail_items = boq_detail.get("boq_items") or []
    assert len(detail_items) == 1
    assert int(detail_items[0].get("payment_contract_item_id") or 0) == payment_item_id
    assert detail_items[0].get("measurement_count") == 1
    assert detail_items[0].get("measurement_length") is None
    assert detail_items[0].get("measurement_height") is None
    assert detail_items[0].get("measurement_width") is None
    assert detail_items[0].get("measurement_unit_weight") is None
    assert detail_items[0].get("deduction_quantity") is None

    blocked_transition = client.post(
        f"/api/v1/project-control/activity-measurements/{row_id}/transition",
        json={"target": "VERIFIED"},
        headers=admin,
    )
    assert blocked_transition.status_code == 400, blocked_transition.text

    qc_res = client.patch(
        f"/api/v1/project-control/activity-measurements/{row_id}",
        json={"qc_status": "PASSED", "qc_note": "Accepted after field check."},
        headers=admin,
    )
    assert qc_res.status_code == 200, qc_res.text
    qc_data = qc_res.json().get("data") or {}
    assert qc_data.get("qc_status") == "PASSED"
    assert qc_data.get("effective_qc_status") == "PASSED"

    specialist_only_transition = client.post(
        f"/api/v1/project-control/activity-measurements/{row_id}/transition",
        json={"target": "VERIFIED"},
        headers=admin,
    )
    assert specialist_only_transition.status_code == 400, specialist_only_transition.text
    assert "supervisor_approved_quantity" in str((specialist_only_transition.json() or {}).get("detail") or "")

    specialist_boq_res = client.patch(
        f"/api/v1/project-control/payment-work-activities/{row_id}/boq/{payment_item_id}",
        json={"specialist_approved_quantity": 42.0},
        headers=admin,
    )
    assert specialist_boq_res.status_code == 200, specialist_boq_res.text
    specialist_boq = (specialist_boq_res.json().get("data") or {}).get("boq_items") or []
    assert float(specialist_boq[0].get("specialist_approved_quantity") or 0) == 42.0
    assert specialist_boq[0].get("supervisor_approved_quantity") is None

    dimension_res = client.patch(
        f"/api/v1/project-control/payment-work-activities/{row_id}/boq/{payment_item_id}",
        json={
            "measurement_count": 2.0,
            "measurement_length": 3.0,
            "measurement_height": 4.0,
            "measurement_width": 5.0,
        },
        headers=admin,
    )
    assert dimension_res.status_code == 200, dimension_res.text
    dimension_boq = (dimension_res.json().get("data") or {}).get("boq_items") or []
    assert dimension_boq[0].get("measurement_count") == 2
    assert dimension_boq[0].get("measurement_length") == 3
    assert dimension_boq[0].get("measurement_height") == 4
    assert dimension_boq[0].get("measurement_width") == 5
    assert dimension_boq[0].get("measurement_unit_weight") is None
    assert dimension_boq[0].get("deduction_quantity") is None
    assert float(dimension_boq[0].get("supervisor_approved_quantity") or 0) == 120.0
    assert dimension_boq[0].get("status_code") == "SUPERVISOR_DONE"

    deduction_res = client.patch(
        f"/api/v1/project-control/payment-work-activities/{row_id}/boq/{payment_item_id}",
        json={"deduction_quantity": 10.0},
        headers=admin,
    )
    assert deduction_res.status_code == 200, deduction_res.text
    deduction_boq = (deduction_res.json().get("data") or {}).get("boq_items") or []
    assert float(deduction_boq[0].get("deduction_quantity") or 0) == 10.0
    assert float(deduction_boq[0].get("supervisor_approved_quantity") or 0) == 110.0

    excessive_deduction_res = client.patch(
        f"/api/v1/project-control/payment-work-activities/{row_id}/boq/{payment_item_id}",
        json={"deduction_quantity": 999.0},
        headers=admin,
    )
    assert excessive_deduction_res.status_code == 400, excessive_deduction_res.text

    reload_detail_res = client.get(
        f"/api/v1/project-control/payment-work-activities/{row_id}/boq",
        headers=admin,
    )
    assert reload_detail_res.status_code == 200, reload_detail_res.text
    reload_items = ((reload_detail_res.json().get("data") or {}).get("boq_items") or [])
    assert float(reload_items[0].get("deduction_quantity") or 0) == 10.0
    assert float(reload_items[0].get("supervisor_approved_quantity") or 0) == 110.0

    supervisor_res = client.patch(
        f"/api/v1/project-control/payment-work-activities/{row_id}/boq/{payment_item_id}",
        json={"supervisor_approved_quantity": 43.0},
        headers=admin,
    )
    assert supervisor_res.status_code == 200, supervisor_res.text
    supervisor_data = (supervisor_res.json().get("data") or {}).get("boq_items") or []
    assert float(supervisor_data[0].get("supervisor_approved_quantity") or 0) == 43.0
    assert supervisor_data[0].get("supervisor_approved_at")
    assert int(supervisor_data[0].get("supervisor_approved_by_user_id") or 0) > 0

    verified_res = client.post(
        f"/api/v1/project-control/activity-measurements/{row_id}/transition",
        json={"target": "VERIFIED"},
        headers=admin,
    )
    assert verified_res.status_code == 200, verified_res.text
    assert (verified_res.json().get("data") or {}).get("measurement_status") == "VERIFIED"

    source_res = client.get(f"/api/v1/project-control/activity-measurements/{row_id}/source-report", headers=admin)
    assert source_res.status_code == 200, source_res.text
    assert int((source_res.json().get("data") or {}).get("site_log", {}).get("id") or 0) == log_id

    wide_res = client.get(
        f"/api/v1/project-control/activity-measurements.csv?project_code={project_code}&activity_code={activity_code}&shape=wide",
        headers=admin,
    )
    assert wide_res.status_code == 200, wide_res.text
    wide_text = wide_res.content.decode("utf-8-sig")
    assert "row_id,log_id,log_no" in wide_text.splitlines()[0]
    assert "specialist_approved_quantity" in wide_text.splitlines()[0]
    assert "supervisor_approved_quantity" in wide_text.splitlines()[0]
    assert "block" in wide_text.splitlines()[0]
    assert "floor" in wide_text.splitlines()[0]
    assert "location" not in wide_text.splitlines()[0]
    assert activity_code in wide_text

    long_res = client.get(
        f"/api/v1/project-control/activity-measurements.csv?project_code={project_code}&activity_code={activity_code}&shape=long",
        headers=admin,
    )
    assert long_res.status_code == 200, long_res.text
    long_text = long_res.content.decode("utf-8-sig")
    assert "step_code" in long_text.splitlines()[0]
    assert long_text.count(activity_code) >= 2
    assert "WORK" in long_text and "QC" in long_text

    viewer = create_scoped_user_and_login(
        client,
        admin,
        org_type="consultant",
        project_code=project_code,
        discipline_code=discipline_code,
        email_prefix="pc_viewer",
        organization_role="viewer",
    )
    denied = client.patch(
        f"/api/v1/project-control/activity-measurements/{row_id}",
        json={"supervisor_today_quantity": 10.0},
        headers=viewer["headers"],  # type: ignore[arg-type]
    )
    assert denied.status_code == 403, denied.text


def test_project_control_admin_can_reopen_verified_activity_measurement() -> None:
    admin = admin_headers(client)
    context = _seed_project_control_measurement(admin)
    payment_item_id = _seed_and_link_payment_boq(
        admin,
        project_code=str(context["project_code"]),
        organization_id=int(context["organization_id"]),
        activity_code=str(context["activity_code"]),
    )
    row = _measurement_row(
        admin,
        project_code=str(context["project_code"]),
        activity_code=str(context["activity_code"]),
    )
    row_id = int(row.get("row_id") or 0)
    assert row_id > 0

    measured = client.patch(
        f"/api/v1/project-control/payment-work-activities/{row_id}/boq/{payment_item_id}",
        json={"specialist_approved_quantity": 42.0, "supervisor_approved_quantity": 44.0},
        headers=admin,
    )
    assert measured.status_code == 200, measured.text
    measured_data = measured.json().get("data") or {}
    assert measured_data.get("measurement_status") == "MEASURED"
    measured_boq = (measured_data.get("boq_items") or [])[0]
    assert float(measured_boq.get("specialist_approved_quantity") or 0) == 42.0
    assert float(measured_boq.get("supervisor_approved_quantity") or 0) == 44.0

    qc_res = client.patch(
        f"/api/v1/project-control/activity-measurements/{row_id}",
        json={"qc_status": "PASSED"},
        headers=admin,
    )
    assert qc_res.status_code == 200, qc_res.text

    verified = client.post(
        f"/api/v1/project-control/activity-measurements/{row_id}/transition",
        json={"target": "VERIFIED"},
        headers=admin,
    )
    assert verified.status_code == 200, verified.text
    assert (verified.json().get("data") or {}).get("measurement_status") == "VERIFIED"

    locked_edit = client.patch(
        f"/api/v1/project-control/payment-work-activities/{row_id}/boq/{payment_item_id}",
        json={"specialist_approved_quantity": 43.0},
        headers=admin,
    )
    assert locked_edit.status_code == 409, locked_edit.text

    reopened = client.post(
        f"/api/v1/project-control/activity-measurements/{row_id}/transition",
        json={"target": "REOPEN"},
        headers=admin,
    )
    assert reopened.status_code == 200, reopened.text
    reopened_data = reopened.json().get("data") or {}
    assert reopened_data.get("measurement_status") == "MEASURED"
    assert reopened_data.get("qc_status") == "PASSED"

    edit_after_reopen = client.patch(
        f"/api/v1/project-control/payment-work-activities/{row_id}/boq/{payment_item_id}",
        json={"specialist_approved_quantity": 43.0, "supervisor_approved_quantity": 45.0},
        headers=admin,
    )
    assert edit_after_reopen.status_code == 200, edit_after_reopen.text
    edited_data = edit_after_reopen.json().get("data") or {}
    assert edited_data.get("measurement_status") == "MEASURED"
    edited_boq = (edited_data.get("boq_items") or [])[0]
    assert float(edited_boq.get("specialist_approved_quantity") or 0) == 43.0
    assert float(edited_boq.get("supervisor_approved_quantity") or 0) == 45.0


def test_project_control_repeated_activity_reports_are_grouped_with_stable_consultant_measurement() -> None:
    admin = admin_headers(client)
    work_package = f"WP-{uuid4().hex[:6].upper()}"
    context = _seed_project_control_measurement(admin, work_package=work_package)
    contractor_headers = context["contractor_headers"]  # type: ignore[assignment]

    second_log_id = _create_submitted_site_log(
        contractor_headers,  # type: ignore[arg-type]
        project_code=str(context["project_code"]),
        discipline_code=str(context["discipline_code"]),
        organization_id=int(context["organization_id"]),
        activity_code=str(context["activity_code"]),
        mapping_id=int(context["mapping_id"]),
        today_quantity=7.5,
        cumulative_quantity=51.5,
    )
    assert second_log_id > int(context["log_id"])

    row = _measurement_row(
        admin,
        project_code=str(context["project_code"]),
        activity_code=str(context["activity_code"]),
    )
    row_id = int(row.get("row_id") or 0)
    assert row.get("work_package") == work_package
    assert row.get("source_log_count") == 2
    assert row.get("source_row_count") == 2
    assert len(row.get("source_reports") or []) == 2
    assert float(row.get("catalog_default_quantity") or 0) == 123.45
    assert float(row.get("contractor_today_quantity") or 0) == 7.5
    assert float(row.get("contractor_cumulative_quantity") or 0) == 51.5

    measured = client.patch(
        f"/api/v1/project-control/activity-measurements/{row_id}",
        json={"supervisor_approved_quantity": 48.0, "supervisor_unit": "m3"},
        headers=admin,
    )
    assert measured.status_code == 200, measured.text
    measured_data = measured.json().get("data") or {}
    assert measured_data.get("source_log_count") == 2
    assert float(measured_data.get("supervisor_approved_quantity") or 0) == 48.0

    third_log_id = _create_submitted_site_log(
        contractor_headers,  # type: ignore[arg-type]
        project_code=str(context["project_code"]),
        discipline_code=str(context["discipline_code"]),
        organization_id=int(context["organization_id"]),
        activity_code=str(context["activity_code"]),
        mapping_id=int(context["mapping_id"]),
        today_quantity=3.25,
        cumulative_quantity=54.75,
    )
    assert third_log_id > second_log_id

    reloaded = _measurement_row(
        admin,
        project_code=str(context["project_code"]),
        activity_code=str(context["activity_code"]),
    )
    assert reloaded.get("source_log_count") == 3
    assert reloaded.get("source_row_count") == 3
    assert float(reloaded.get("contractor_today_quantity") or 0) == 3.25
    assert float(reloaded.get("contractor_cumulative_quantity") or 0) == 54.75
    assert float(reloaded.get("supervisor_approved_quantity") or 0) == 48.0
    assert reloaded.get("measurement_status") == "MEASURED"

    source_res = client.get(f"/api/v1/project-control/activity-measurements/{row_id}/source-report", headers=admin)
    assert source_res.status_code == 200, source_res.text
    source_logs = (source_res.json().get("data") or {}).get("source_logs") or []
    assert len(source_logs) == 3


def test_project_control_measurement_state_allows_site_log_without_discipline() -> None:
    admin = admin_headers(client)
    project_code, discipline_code = ensure_project_discipline(client, admin)
    organization_id = ensure_org(client, admin, org_type="contractor", code_prefix="PC_NODISC")
    work_package = f"WP-{uuid4().hex[:6].upper()}"
    activity_code, mapping_id, _template_code = _seed_activity_with_pms(
        admin,
        project_code=project_code,
        organization_id=organization_id,
        work_package=work_package,
    )
    _create_submitted_site_log(
        admin,
        project_code=project_code,
        discipline_code=None,
        organization_id=organization_id,
        activity_code=activity_code,
        mapping_id=mapping_id,
    )

    row = _measurement_row(admin, project_code=project_code, activity_code=activity_code)
    assert row.get("discipline_code") in (None, "")
    row_id = int(row.get("row_id") or 0)
    assert row_id > 0

    qc_response = client.patch(
        f"/api/v1/project-control/activity-measurements/{row_id}",
        json={"qc_status": "PASSED"},
        headers=admin,
    )
    assert qc_response.status_code == 200, qc_response.text
    assert (qc_response.json().get("data") or {}).get("qc_status") == "PASSED"

    pms_response = client.patch(
        f"/api/v1/project-control/activity-measurements/{row_id}",
        json={"supervisor_pms_step_code": "QC"},
        headers=admin,
    )
    assert pms_response.status_code == 200, pms_response.text
    pms_data = pms_response.json().get("data") or {}
    assert pms_data.get("supervisor_pms_step_code") == "QC"
    assert pms_data.get("measurement_status") == "MEASURED"

    reloaded = _measurement_row(admin, project_code=project_code, activity_code=activity_code)
    assert reloaded.get("qc_status") == "PASSED"
    assert reloaded.get("supervisor_pms_step_code") == "QC"

    _seed_permit_qc_contract(
        project_code=project_code,
        discipline_code=discipline_code,
        work_package=work_package,
        assignment=True,
        permits=[{"status_code": "SUBMITTED", "stations": ["PENDING", "PENDING"]}],
    )
    permit_backed = _measurement_row(admin, project_code=project_code, activity_code=activity_code)
    assert permit_backed.get("qc_status") == "PASSED"
    assert permit_backed.get("qc_source") == "PERMIT_QC"
    assert permit_backed.get("qc_match_scope") == "PROJECT_PACKAGE"
    assert permit_backed.get("linked_count") == 1
    assert permit_backed.get("effective_qc_status") == "PENDING"
    summary = permit_backed.get("permit_qc_summary") or {}
    assert summary.get("pending_count") == 1
    payment_backed = _payment_work_activity_row(admin, project_code=project_code, activity_code=activity_code)
    assert payment_backed.get("qc_source") == "PERMIT_QC"
    assert payment_backed.get("qc_match_scope") == "PROJECT_PACKAGE"
    assert payment_backed.get("effective_qc_status") == "PENDING"
    detail_res = client.get(
        f"/api/v1/project-control/payment-work-activities/{int(payment_backed.get('row_id') or 0)}/boq",
        headers=admin,
    )
    assert detail_res.status_code == 200, detail_res.text
    detail_data = detail_res.json().get("data") or {}
    assert detail_data.get("qc_source") == "PERMIT_QC"
    assert detail_data.get("qc_match_scope") == "PROJECT_PACKAGE"
    assert detail_data.get("effective_qc_status") == "PENDING"


def test_project_control_qc_ignores_draft_cancelled_permits_without_assignment() -> None:
    admin = admin_headers(client)
    work_package = f"WP-{uuid4().hex[:6].upper()}"
    context = _seed_project_control_measurement(admin, work_package=work_package)
    _seed_permit_qc_contract(
        project_code=str(context["project_code"]),
        discipline_code=str(context["discipline_code"]),
        work_package=work_package,
        assignment=False,
        permits=[
            {"status_code": "DRAFT"},
            {"status_code": "CANCELLED"},
        ],
    )

    row = _measurement_row(
        admin,
        project_code=str(context["project_code"]),
        activity_code=str(context["activity_code"]),
    )
    assert row.get("work_package") == work_package
    assert row.get("qc_source") == "MANUAL"
    assert row.get("assignment_required") is False
    assert row.get("linked_count") == 0
    assert row.get("effective_qc_status") == "PENDING"

    patch_res = client.patch(
        f"/api/v1/project-control/activity-measurements/{int(row.get('row_id') or 0)}",
        json={"qc_status": "PASSED"},
        headers=admin,
    )
    assert patch_res.status_code == 200, patch_res.text
    patched = patch_res.json().get("data") or {}
    assert patched.get("qc_source") == "MANUAL"
    assert patched.get("effective_qc_status") == "PASSED"


def test_project_control_linked_assignment_blocks_manual_qc_patch_atomically() -> None:
    admin = admin_headers(client)
    work_package = f"WP-{uuid4().hex[:6].upper()}"
    context = _seed_project_control_measurement(admin, work_package=work_package)
    _seed_permit_qc_contract(
        project_code=str(context["project_code"]),
        discipline_code=str(context["discipline_code"]),
        work_package=work_package,
        assignment=True,
        permits=[],
    )

    row = _measurement_row(
        admin,
        project_code=str(context["project_code"]),
        activity_code=str(context["activity_code"]),
    )
    row_id = int(row.get("row_id") or 0)
    assert row.get("qc_source") == "PERMIT_QC"
    assert row.get("assignment_required") is True
    assert row.get("linked_count") == 0
    assert row.get("effective_qc_status") == "PENDING"
    assert row.get("supervisor_approved_quantity") is None
    assert (row.get("permit_qc_summary") or {}).get("station_count") == 0

    blocked = client.patch(
        f"/api/v1/project-control/activity-measurements/{row_id}",
        json={"supervisor_approved_quantity": 77.0, "qc_status": "PASSED"},
        headers=admin,
    )
    assert blocked.status_code == 400, blocked.text
    assert "linked Permit/QC" in str((blocked.json() or {}).get("detail") or "")

    reloaded = _measurement_row(
        admin,
        project_code=str(context["project_code"]),
        activity_code=str(context["activity_code"]),
    )
    assert reloaded.get("supervisor_approved_quantity") is None
    assert reloaded.get("measurement_status") == "DRAFT"

    blocked_note = client.patch(
        f"/api/v1/project-control/activity-measurements/{row_id}",
        json={"qc_note": "must stay on permit qc"},
        headers=admin,
    )
    assert blocked_note.status_code == 400, blocked_note.text

    allowed = client.patch(
        f"/api/v1/project-control/activity-measurements/{row_id}",
        json={"supervisor_approved_quantity": 77.0},
        headers=admin,
    )
    assert allowed.status_code == 200, allowed.text
    allowed_data = allowed.json().get("data") or {}
    assert float(allowed_data.get("supervisor_approved_quantity") or 0) == 77.0
    assert float(allowed_data.get("supervisor_cumulative_quantity") or 0) == 77.0
    assert allowed_data.get("qc_source") == "PERMIT_QC"


def test_project_control_activity_qc_feedback_records_permit_timeline_report_only() -> None:
    admin = admin_headers(client)
    work_package = f"WP-{uuid4().hex[:6].upper()}"
    context = _seed_project_control_measurement(admin, work_package=work_package)
    created_permits = _seed_permit_qc_contract(
        project_code=str(context["project_code"]),
        discipline_code=str(context["discipline_code"]),
        work_package=work_package,
        assignment=True,
        permits=[{"status_code": "SUBMITTED", "stations": ["PENDING"]}],
    )
    permit_id = int(created_permits[0]["permit_id"])
    station_id = int((created_permits[0]["station_ids"] or [0])[0])

    row = _measurement_row(
        admin,
        project_code=str(context["project_code"]),
        activity_code=str(context["activity_code"]),
    )
    row_id = int(row.get("row_id") or 0)
    assert row.get("qc_source") == "PERMIT_QC"
    assert row.get("effective_qc_status") == "PENDING"
    assert row.get("activity_qc_feedback") == []
    assert int(((row.get("permit_qc_links") or [{}])[0]).get("id") or 0) == permit_id
    assert int((((row.get("permit_qc_links") or [{}])[0]).get("stations") or [{}])[0].get("id") or 0) == station_id

    feedback_res = client.patch(
        f"/api/v1/project-control/activity-measurements/{row_id}/qc-feedback",
        json={
            "permit_station_id": station_id,
            "status_code": "APPROVED",
            "note": "Activity evidence checked from measurement table.",
        },
        headers=admin,
    )
    assert feedback_res.status_code == 200, feedback_res.text
    feedback_data = feedback_res.json().get("data") or {}
    feedback_rows = feedback_data.get("activity_qc_feedback") or []
    assert len(feedback_rows) == 1
    assert feedback_rows[0].get("status_code") == "APPROVED"
    assert int(feedback_rows[0].get("permit_station_id") or 0) == station_id
    feedback_summary = feedback_data.get("activity_qc_feedback_summary") or {}
    assert feedback_summary.get("complete") is True
    assert feedback_summary.get("total_activities") == 1
    assert feedback_summary.get("approved_count") == 1

    timeline_res = client.get(f"/api/v1/permit-qc/{permit_id}/timeline?module_key=consultant", headers=admin)
    assert timeline_res.status_code == 200, timeline_res.text
    timeline = timeline_res.json().get("data") or []
    event_types = [str(item.get("event_type") or "") for item in timeline]
    assert "MEASUREMENT_ACTIVITY_QC_APPROVED" in event_types
    assert "MEASUREMENT_ACTIVITY_QC_COMPLETE" in event_types
    approved_event = next(item for item in timeline if item.get("event_type") == "MEASUREMENT_ACTIVITY_QC_APPROVED")
    assert approved_event.get("station_id") == station_id
    assert (approved_event.get("payload") or {}).get("report_only") is True

    with SessionLocal() as db:
        station = db.query(PermitQcPermitStation).filter(PermitQcPermitStation.id == station_id).first()
        permit = db.query(PermitQcPermit).filter(PermitQcPermit.id == permit_id).first()
        feedback_count = (
            db.query(ProjectControlActivityQcFeedback)
            .filter(ProjectControlActivityQcFeedback.activity_row_id == row_id)
            .count()
        )
        assert station is not None
        assert permit is not None
        assert station.status_code == "PENDING"
        assert permit.status_code == "SUBMITTED"
        assert feedback_count == 1

    return_res = client.patch(
        f"/api/v1/project-control/activity-measurements/{row_id}/qc-feedback",
        json={"permit_station_id": station_id, "status_code": "RETURNED", "note": "Needs measurement note."},
        headers=admin,
    )
    assert return_res.status_code == 200, return_res.text
    return_data = return_res.json().get("data") or {}
    return_summary = return_data.get("activity_qc_feedback_summary") or {}
    assert return_summary.get("complete") is False
    assert return_summary.get("returned_count") == 1

    with SessionLocal() as db:
        station = db.query(PermitQcPermitStation).filter(PermitQcPermitStation.id == station_id).first()
        permit = db.query(PermitQcPermit).filter(PermitQcPermit.id == permit_id).first()
        assert station is not None and station.status_code == "PENDING"
        assert permit is not None and permit.status_code == "SUBMITTED"


def test_project_control_permit_qc_open_statuses_are_pending() -> None:
    admin = admin_headers(client)
    for status_code in ["SUBMITTED", "UNDER_REVIEW", "RETURNED"]:
        work_package = f"WP-{status_code[:3]}-{uuid4().hex[:6].upper()}"
        context = _seed_project_control_measurement(admin, work_package=work_package)
        _seed_permit_qc_contract(
            project_code=str(context["project_code"]),
            discipline_code=str(context["discipline_code"]),
            work_package=work_package,
            assignment=True,
            permits=[{"status_code": status_code, "stations": ["PENDING"]}],
        )

        row = _measurement_row(
            admin,
            project_code=str(context["project_code"]),
            activity_code=str(context["activity_code"]),
        )
        assert row.get("qc_source") == "PERMIT_QC"
        assert row.get("linked_count") == 1
        assert row.get("effective_qc_status") == "PENDING"
        summary = row.get("permit_qc_summary") or {}
        assert summary.get("pending_count") == 1
        assert summary.get("station_count") == 1
        assert summary.get("required_station_count") == 1
        assert summary.get("required_pending_station_count") == 1
        links = row.get("permit_qc_links") or []
        assert len(links) == 1
        stations = links[0].get("stations") or []
        assert len(stations) == 1
        assert stations[0].get("station_label") == "Station 1"
        assert stations[0].get("status_code") == "PENDING"


def test_project_control_permit_qc_failed_has_priority_over_passed() -> None:
    admin = admin_headers(client)
    work_package = f"WP-{uuid4().hex[:6].upper()}"
    context = _seed_project_control_measurement(admin, work_package=work_package)
    _seed_permit_qc_contract(
        project_code=str(context["project_code"]),
        discipline_code=str(context["discipline_code"]),
        work_package=work_package,
        assignment=True,
        permits=[
            {"status_code": "APPROVED", "stations": ["APPROVED"]},
            {"status_code": "UNDER_REVIEW", "stations": ["REJECTED"]},
        ],
    )

    row = _measurement_row(
        admin,
        project_code=str(context["project_code"]),
        activity_code=str(context["activity_code"]),
    )
    assert row.get("qc_source") == "PERMIT_QC"
    assert row.get("linked_count") == 2
    assert row.get("effective_qc_status") == "FAILED"
    summary = row.get("permit_qc_summary") or {}
    assert summary.get("approved_count") == 1
    assert summary.get("failed_count") == 1
    assert summary.get("station_count") == 2
    assert summary.get("approved_station_count") == 1
    assert summary.get("rejected_station_count") == 1
    links = row.get("permit_qc_links") or []
    assert len(links) == 2
    station_statuses = {
        station.get("status_code")
        for link in links
        for station in (link.get("stations") or [])
    }
    assert station_statuses == {"APPROVED", "REJECTED"}


def test_project_control_permit_qc_passed_ignores_draft_cancelled_alongside_approved() -> None:
    admin = admin_headers(client)
    work_package = f"WP-{uuid4().hex[:6].upper()}"
    context = _seed_project_control_measurement(admin, work_package=work_package)
    payment_item_id = _seed_and_link_payment_boq(
        admin,
        project_code=str(context["project_code"]),
        organization_id=int(context["organization_id"]),
        activity_code=str(context["activity_code"]),
    )
    _seed_permit_qc_contract(
        project_code=str(context["project_code"]),
        discipline_code=str(context["discipline_code"]),
        work_package=work_package,
        assignment=True,
        permits=[
            {"status_code": "APPROVED", "stations": ["APPROVED"]},
            {"status_code": "DRAFT", "stations": ["PENDING"]},
            {"status_code": "CANCELLED", "stations": ["REJECTED"]},
        ],
    )

    row = _measurement_row(
        admin,
        project_code=str(context["project_code"]),
        activity_code=str(context["activity_code"]),
    )
    assert row.get("qc_source") == "PERMIT_QC"
    assert row.get("linked_count") == 1
    assert row.get("effective_qc_status") == "PASSED"
    summary = row.get("permit_qc_summary") or {}
    assert summary.get("approved_count") == 1
    assert summary.get("pending_count") == 0
    assert summary.get("failed_count") == 0
    assert summary.get("station_count") == 1
    assert summary.get("required_approved_station_count") == 1
    links = row.get("permit_qc_links") or []
    assert len(links) == 1
    stations = links[0].get("stations") or []
    assert len(stations) == 1
    assert stations[0].get("station_key") == "S1"
    assert stations[0].get("status_code") == "APPROVED"

    row_id = int(row.get("row_id") or 0)
    measured = client.patch(
        f"/api/v1/project-control/payment-work-activities/{row_id}/boq/{payment_item_id}",
        json={"supervisor_approved_quantity": 44.0},
        headers=admin,
    )
    assert measured.status_code == 200, measured.text
    verified = client.post(
        f"/api/v1/project-control/activity-measurements/{row_id}/transition",
        json={"target": "VERIFIED"},
        headers=admin,
    )
    assert verified.status_code == 200, verified.text
    assert (verified.json().get("data") or {}).get("measurement_status") == "VERIFIED"


def test_project_control_payment_work_report_uses_verified_boq_activity() -> None:
    admin = admin_headers(client)
    context = _seed_project_control_measurement(admin)
    project_code = str(context["project_code"])
    activity_code = str(context["activity_code"])
    organization_id = int(context["organization_id"])

    boq_res = client.post(
        "/api/v1/settings/payment-contract-items/upsert",
        json={
            "project_code": project_code,
            "organization_id": organization_id,
            "item_code": f"BOQ-{uuid4().hex[:6].upper()}",
            "title": "Verified payment work item",
            "unit": "kg",
            "contract_quantity": 100.0,
            "unit_rate": 250.0,
            "sort_order": 10,
            "is_active": True,
        },
        headers=admin,
    )
    assert boq_res.status_code == 200, boq_res.text
    payment_item = boq_res.json().get("item") or {}
    payment_item_id = int(payment_item.get("id") or 0)
    assert payment_item_id > 0

    template_res = client.get("/api/v1/settings/payment-contract-items/template", headers=admin)
    assert template_res.status_code == 200, template_res.text
    export_res = client.get(f"/api/v1/settings/payment-contract-items/export?project_code={project_code}", headers=admin)
    assert export_res.status_code == 200, export_res.text

    activity = _activity_catalog_row(admin, project_code=project_code, activity_code=activity_code)
    update_activity_res = client.post(
        "/api/v1/settings/site-log-activity-catalog/upsert",
        json={
            "id": int(activity["id"]),
            "project_code": project_code,
            "organization_id": organization_id,
            "payment_contract_item_id": payment_item_id,
            "activity_code": activity_code,
            "activity_title": activity.get("activity_title") or "Project control measured activity",
            "default_unit": "m3",
            "work_package": activity.get("work_package"),
            "sort_order": int(activity.get("sort_order") or 10),
            "is_active": True,
        },
        headers=admin,
    )
    assert update_activity_res.status_code == 200, update_activity_res.text
    linked = update_activity_res.json().get("item") or {}
    assert int(linked.get("payment_contract_item_id") or 0) == payment_item_id

    row = _measurement_row(admin, project_code=project_code, activity_code=activity_code)
    row_id = int(row.get("row_id") or 0)
    work_activity = _payment_work_activity_row(admin, project_code=project_code, activity_code=activity_code)
    work_boq_items = work_activity.get("boq_items") or []
    assert len(work_boq_items) == 1
    assert int(work_boq_items[0].get("payment_contract_item_id") or 0) == payment_item_id
    assert work_boq_items[0].get("supervisor_approved_quantity") is None

    boq_patch_res = client.patch(
        f"/api/v1/project-control/payment-work-activities/{row_id}/boq/{payment_item_id}",
        json={"specialist_approved_quantity": 35.0, "supervisor_approved_quantity": 40.0},
        headers=admin,
    )
    assert boq_patch_res.status_code == 200, boq_patch_res.text
    boq_patch_items = (boq_patch_res.json().get("data") or {}).get("boq_items") or []
    assert float(boq_patch_items[0].get("specialist_approved_quantity") or 0) == 35.0
    assert float(boq_patch_items[0].get("supervisor_approved_quantity") or 0) == 40.0

    pre_verify_grouped_res = client.get(
        (
            f"/api/v1/project-control/payment-work-report?project_code={project_code}"
            f"&organization_id={organization_id}&payment_contract_item_id={payment_item_id}"
            f"&group_by=boq_item"
        ),
        headers=admin,
    )
    assert pre_verify_grouped_res.status_code == 200, pre_verify_grouped_res.text
    pre_verify_grouped_by_item = {
        int(line.get("payment_contract_item_id") or 0): line
        for line in (pre_verify_grouped_res.json().get("data") or [])
    }
    assert payment_item_id in pre_verify_grouped_by_item
    assert float(pre_verify_grouped_by_item[payment_item_id].get("verified_quantity") or 0) == 40.0
    assert float(pre_verify_grouped_by_item[payment_item_id].get("gross_amount") or 0) == 10000.0

    patch_res = client.patch(
        f"/api/v1/project-control/activity-measurements/{row_id}",
        json={
            "supervisor_unit": "m3",
            "qc_status": "PASSED",
        },
        headers=admin,
    )
    assert patch_res.status_code == 200, patch_res.text
    transition_res = client.post(
        f"/api/v1/project-control/activity-measurements/{row_id}/transition",
        json={"target": "VERIFIED"},
        headers=admin,
    )
    assert transition_res.status_code == 200, transition_res.text

    report_res = client.get(
        f"/api/v1/project-control/payment-work-report?project_code={project_code}&activity_code={activity_code}",
        headers=admin,
    )
    assert report_res.status_code == 200, report_res.text
    report = report_res.json()
    assert report.get("ok") is True
    lines = report.get("data") or []
    assert len(lines) == 1
    assert int(lines[0].get("payment_contract_item_id") or 0) == payment_item_id
    assert float(lines[0].get("verified_quantity") or 0) == 40.0
    assert float(lines[0].get("gross_amount") or 0) == 10000.0
    assert "UNIT_MISMATCH" not in str(lines[0].get("warnings") or "")
    assert (report.get("summary") or {}).get("gross_amount") == 10000.0
    assert (report.get("summary") or {}).get("unit_mismatch_count") == 0

    grouped_res = client.get(
        (
            f"/api/v1/project-control/payment-work-report?project_code={project_code}"
            f"&activity_code={activity_code}&group_by=boq_item"
        ),
        headers=admin,
    )
    assert grouped_res.status_code == 200, grouped_res.text
    grouped_report = grouped_res.json()
    assert grouped_report.get("group_by") == "boq_item"
    grouped_lines = grouped_report.get("data") or []
    assert len(grouped_lines) == 1
    assert int(grouped_lines[0].get("payment_contract_item_id") or 0) == payment_item_id
    assert float(grouped_lines[0].get("verified_quantity") or 0) == 40.0
    assert float(grouped_lines[0].get("remaining_quantity") or 0) == 60.0
    assert float(grouped_lines[0].get("progress_pct") or 0) == 40.0
    assert float(grouped_lines[0].get("contract_amount") or 0) == 25000.0
    assert float(grouped_lines[0].get("gross_amount") or 0) == 10000.0
    assert int(grouped_lines[0].get("activity_count") or 0) == 1
    assert "UNIT_MISMATCH" not in str(grouped_lines[0].get("warnings") or "")

    empty_boq_res = client.post(
        "/api/v1/settings/payment-contract-items/upsert",
        json={
            "project_code": project_code,
            "organization_id": organization_id,
            "item_code": f"BOQ-{uuid4().hex[:6].upper()}",
            "title": "Unworked payment work item",
            "unit": "m3",
            "contract_quantity": 75.0,
            "unit_rate": 10.0,
            "sort_order": 15,
            "is_active": True,
        },
        headers=admin,
    )
    assert empty_boq_res.status_code == 200, empty_boq_res.text
    empty_payment_item_id = int((empty_boq_res.json().get("item") or {}).get("id") or 0)
    assert empty_payment_item_id > 0

    grouped_with_empty_res = client.get(
        (
            f"/api/v1/project-control/payment-work-report?project_code={project_code}"
            f"&activity_code={activity_code}&group_by=boq_item&include_empty_boq=true&page_size=1000"
        ),
        headers=admin,
    )
    assert grouped_with_empty_res.status_code == 200, grouped_with_empty_res.text
    grouped_with_empty_lines = grouped_with_empty_res.json().get("data") or []
    grouped_with_empty_by_item = {
        int(line.get("payment_contract_item_id") or 0): line
        for line in grouped_with_empty_lines
    }
    assert payment_item_id in grouped_with_empty_by_item
    assert empty_payment_item_id not in grouped_with_empty_by_item

    all_grouped_with_empty_res = client.get(
        (
            f"/api/v1/project-control/payment-work-report?project_code={project_code}"
            f"&group_by=boq_item&include_empty_boq=true&page_size=1000"
        ),
        headers=admin,
    )
    assert all_grouped_with_empty_res.status_code == 200, all_grouped_with_empty_res.text
    all_grouped_by_item = {
        int(line.get("payment_contract_item_id") or 0): line
        for line in (all_grouped_with_empty_res.json().get("data") or [])
    }
    assert empty_payment_item_id in all_grouped_by_item
    empty_line = all_grouped_by_item[empty_payment_item_id]
    assert float(empty_line.get("verified_quantity") or 0) == 0.0
    assert float(empty_line.get("remaining_quantity") or 0) == 75.0
    assert float(empty_line.get("progress_pct") or 0) == 0.0
    assert float(empty_line.get("contract_amount") or 0) == 750.0
    assert float(empty_line.get("gross_amount") or 0) == 0.0
    assert int(empty_line.get("activity_count") or 0) == 0

    csv_res = client.get(
        f"/api/v1/project-control/payment-work-report.csv?project_code={project_code}&activity_code={activity_code}",
        headers=admin,
    )
    assert csv_res.status_code == 200, csv_res.text
    assert "BOQ Code" in csv_res.text

    grouped_csv_res = client.get(
        (
            f"/api/v1/project-control/payment-work-report.csv?project_code={project_code}"
            f"&activity_code={activity_code}&group_by=boq_item"
        ),
        headers=admin,
    )
    assert grouped_csv_res.status_code == 200, grouped_csv_res.text
    assert "Remaining Qty" in grouped_csv_res.text.splitlines()[0]
    assert "Contract Amount" in grouped_csv_res.text.splitlines()[0]
    assert "Verified Activity Count" in grouped_csv_res.text.splitlines()[0]

    second_boq_res = client.post(
        "/api/v1/settings/payment-contract-items/upsert",
        json={
            "project_code": project_code,
            "organization_id": organization_id,
            "item_code": f"BOQ-{uuid4().hex[:6].upper()}",
            "title": "Second verified payment work item",
            "unit": "m3",
            "contract_quantity": 200.0,
            "unit_rate": 100.0,
            "sort_order": 20,
            "is_active": True,
        },
        headers=admin,
    )
    assert second_boq_res.status_code == 200, second_boq_res.text
    second_payment_item_id = int((second_boq_res.json().get("item") or {}).get("id") or 0)
    assert second_payment_item_id > 0

    add_second_boq_res = client.post(
        "/api/v1/settings/site-log-activity-catalog/bulk-update",
        json={
            "activity_ids": [int(activity["id"])],
            "payment_contract_item_id": second_payment_item_id,
        },
        headers=admin,
    )
    assert add_second_boq_res.status_code == 200, add_second_boq_res.text

    locked_second_patch = client.patch(
        f"/api/v1/project-control/payment-work-activities/{row_id}/boq/{second_payment_item_id}",
        json={"supervisor_approved_quantity": 0},
        headers=admin,
    )
    assert locked_second_patch.status_code == 409, locked_second_patch.text

    reopen_res = client.post(
        f"/api/v1/project-control/activity-measurements/{row_id}/transition",
        json={"target": "REOPEN"},
        headers=admin,
    )
    assert reopen_res.status_code == 200, reopen_res.text

    zero_second_res = client.patch(
        f"/api/v1/project-control/payment-work-activities/{row_id}/boq/{second_payment_item_id}",
        json={"specialist_approved_quantity": 0, "supervisor_approved_quantity": 0},
        headers=admin,
    )
    assert zero_second_res.status_code == 200, zero_second_res.text
    zero_items = (zero_second_res.json().get("data") or {}).get("boq_items") or []
    second_zero = next(item for item in zero_items if int(item.get("payment_contract_item_id") or 0) == second_payment_item_id)
    assert second_zero.get("specialist_approved_quantity") == 0
    assert second_zero.get("supervisor_approved_quantity") == 0
    assert second_zero.get("gross_amount") == 0

    verify_again_res = client.post(
        f"/api/v1/project-control/activity-measurements/{row_id}/transition",
        json={"target": "VERIFIED"},
        headers=admin,
    )
    assert verify_again_res.status_code == 200, verify_again_res.text

    multi_report_res = client.get(
        f"/api/v1/project-control/payment-work-report?project_code={project_code}&activity_code={activity_code}",
        headers=admin,
    )
    assert multi_report_res.status_code == 200, multi_report_res.text
    multi_lines = multi_report_res.json().get("data") or []
    multi_by_item = {int(line.get("payment_contract_item_id") or 0): line for line in multi_lines}
    assert set(multi_by_item) == {payment_item_id, second_payment_item_id}
    assert float(multi_by_item[payment_item_id].get("verified_quantity") or 0) == 40.0
    assert float(multi_by_item[second_payment_item_id].get("verified_quantity") or 0) == 0.0
    assert float(multi_by_item[second_payment_item_id].get("gross_amount") or 0) == 0.0
    assert sum(float(line.get("gross_amount") or 0) for line in multi_lines) == 10000.0

    delete_second_link_res = client.post(
        "/api/v1/settings/site-log-activity-catalog/boq/delete",
        json={"activity_id": int(activity["id"]), "payment_contract_item_id": second_payment_item_id},
        headers=admin,
    )
    assert delete_second_link_res.status_code == 200, delete_second_link_res.text

    delete_res = client.post(
        "/api/v1/settings/payment-contract-items/delete",
        json={"id": payment_item_id},
        headers=admin,
    )
    assert delete_res.status_code == 200, delete_res.text
    inactive_report_res = client.get(
        f"/api/v1/project-control/payment-work-report?project_code={project_code}&activity_code={activity_code}",
        headers=admin,
    )
    assert inactive_report_res.status_code == 200, inactive_report_res.text
    inactive_report = inactive_report_res.json()
    assert inactive_report.get("data") == []
    assert any((warning or {}).get("code") == "INACTIVE_BOQ_ITEM" for warning in inactive_report.get("warnings") or [])


def test_project_control_payment_work_summary_empty_boq_filters_and_amounts() -> None:
    admin = admin_headers(client)
    project_code = _create_project(admin)
    other_project_code = _create_project(admin)
    organization_id, contract_id, _org_code = _create_contract(admin, project_code)
    other_organization_id, other_contract_id, _other_org_code = _create_contract(admin, project_code)
    other_project_organization_id, other_project_contract_id, _other_project_org_code = _create_contract(
        admin,
        other_project_code,
    )

    empty_item_id = _seed_payment_boq(
        admin,
        project_code=project_code,
        organization_id=organization_id,
        organization_contract_id=contract_id,
        title="Empty BOQ item for payment summary",
        contract_quantity=75.0,
        unit_rate=10.0,
    )
    zero_quantity_item_id = _seed_payment_boq(
        admin,
        project_code=project_code,
        organization_id=organization_id,
        organization_contract_id=contract_id,
        title="Zero quantity BOQ item for payment summary",
        contract_quantity=0.0,
        unit_rate=99.0,
    )
    other_contract_item_id = _seed_payment_boq(
        admin,
        project_code=project_code,
        organization_id=other_organization_id,
        organization_contract_id=other_contract_id,
        title="Other contract empty BOQ item",
        contract_quantity=12.0,
        unit_rate=5.0,
    )
    other_project_item_id = _seed_payment_boq(
        admin,
        project_code=other_project_code,
        organization_id=other_project_organization_id,
        organization_contract_id=other_project_contract_id,
        title="Other project empty BOQ item",
        contract_quantity=20.0,
        unit_rate=5.0,
    )
    inactive_item_id = _seed_payment_boq(
        admin,
        project_code=project_code,
        organization_id=organization_id,
        organization_contract_id=contract_id,
        title="Inactive empty BOQ item",
        contract_quantity=30.0,
        unit_rate=2.0,
        is_active=False,
    )

    without_empty_res = client.get(
        (
            f"/api/v1/project-control/payment-work-report?project_code={project_code}"
            f"&group_by=boq_item&include_empty_boq=false&page_size=1000"
        ),
        headers=admin,
    )
    assert without_empty_res.status_code == 200, without_empty_res.text
    without_empty_by_item = {
        int(line.get("payment_contract_item_id") or 0): line
        for line in (without_empty_res.json().get("data") or [])
    }
    assert empty_item_id not in without_empty_by_item
    assert zero_quantity_item_id not in without_empty_by_item
    assert other_contract_item_id not in without_empty_by_item

    with_empty_res = client.get(
        (
            f"/api/v1/project-control/payment-work-report?project_code={project_code}"
            f"&group_by=boq_item&include_empty_boq=true&page_size=1000"
        ),
        headers=admin,
    )
    assert with_empty_res.status_code == 200, with_empty_res.text
    with_empty_body = with_empty_res.json()
    assert any((column or {}).get("key") == "contract_amount" for column in with_empty_body.get("columns") or [])
    with_empty_by_item = {
        int(line.get("payment_contract_item_id") or 0): line
        for line in (with_empty_body.get("data") or [])
    }
    assert empty_item_id in with_empty_by_item
    assert zero_quantity_item_id in with_empty_by_item
    assert other_contract_item_id in with_empty_by_item
    assert inactive_item_id not in with_empty_by_item
    assert other_project_item_id not in with_empty_by_item

    empty_line = with_empty_by_item[empty_item_id]
    assert float(empty_line.get("contract_quantity") or 0) == 75.0
    assert float(empty_line.get("verified_quantity") or 0) == 0.0
    assert float(empty_line.get("remaining_quantity") or 0) == 75.0
    assert float(empty_line.get("progress_pct") or 0) == 0.0
    assert float(empty_line.get("unit_rate") or 0) == 10.0
    assert float(empty_line.get("contract_amount") or 0) == 750.0
    assert float(empty_line.get("gross_amount") or 0) == 0.0

    zero_line = with_empty_by_item[zero_quantity_item_id]
    assert float(zero_line.get("contract_quantity") or 0) == 0.0
    assert float(zero_line.get("verified_quantity") or 0) == 0.0
    assert float(zero_line.get("remaining_quantity") or 0) == 0.0
    assert zero_line.get("progress_pct") is None
    assert float(zero_line.get("contract_amount") or 0) == 0.0

    organization_filtered_res = client.get(
        (
            f"/api/v1/project-control/payment-work-report?project_code={project_code}"
            f"&organization_id={organization_id}&group_by=boq_item&include_empty_boq=true&page_size=1000"
        ),
        headers=admin,
    )
    assert organization_filtered_res.status_code == 200, organization_filtered_res.text
    organization_filtered_ids = {
        int(line.get("payment_contract_item_id") or 0)
        for line in (organization_filtered_res.json().get("data") or [])
    }
    assert empty_item_id in organization_filtered_ids
    assert zero_quantity_item_id in organization_filtered_ids
    assert other_contract_item_id not in organization_filtered_ids
    assert inactive_item_id not in organization_filtered_ids

    multi_organization_filtered_res = client.get(
        (
            f"/api/v1/project-control/payment-work-report?project_code={project_code}"
            f"&organization_ids={organization_id},{other_organization_id}"
            f"&group_by=boq_item&include_empty_boq=true&page_size=1000"
        ),
        headers=admin,
    )
    assert multi_organization_filtered_res.status_code == 200, multi_organization_filtered_res.text
    multi_organization_filtered_ids = {
        int(line.get("payment_contract_item_id") or 0)
        for line in (multi_organization_filtered_res.json().get("data") or [])
    }
    assert empty_item_id in multi_organization_filtered_ids
    assert zero_quantity_item_id in multi_organization_filtered_ids
    assert other_contract_item_id in multi_organization_filtered_ids
    assert inactive_item_id not in multi_organization_filtered_ids
    assert other_project_item_id not in multi_organization_filtered_ids

    contract_filtered_res = client.get(
        (
            f"/api/v1/project-control/payment-work-report?project_code={project_code}"
            f"&organization_contract_id={contract_id}&group_by=boq_item&include_empty_boq=true&page_size=1000"
        ),
        headers=admin,
    )
    assert contract_filtered_res.status_code == 200, contract_filtered_res.text
    contract_filtered_ids = {
        int(line.get("payment_contract_item_id") or 0)
        for line in (contract_filtered_res.json().get("data") or [])
    }
    assert contract_filtered_ids == {empty_item_id, zero_quantity_item_id}

    other_contract_filtered_res = client.get(
        (
            f"/api/v1/project-control/payment-work-report?project_code={project_code}"
            f"&organization_contract_id={other_contract_id}&group_by=boq_item&include_empty_boq=true&page_size=1000"
        ),
        headers=admin,
    )
    assert other_contract_filtered_res.status_code == 200, other_contract_filtered_res.text
    other_contract_filtered_ids = {
        int(line.get("payment_contract_item_id") or 0)
        for line in (other_contract_filtered_res.json().get("data") or [])
    }
    assert other_contract_filtered_ids == {other_contract_item_id}


def test_payment_statement_reserves_verified_boq_sources_and_locks_submitted_reopen() -> None:
    admin = admin_headers(client)
    context = _seed_project_control_measurement(admin)
    project_code = str(context["project_code"])
    activity_code = str(context["activity_code"])
    organization_id = int(context["organization_id"])

    payment_item_id = _seed_and_link_payment_boq(
        admin,
        project_code=project_code,
        organization_id=organization_id,
        activity_code=activity_code,
        title="Statement eligible BOQ item",
        contract_quantity=100.0,
        unit_rate=20.0,
    )
    row = _measurement_row(admin, project_code=project_code, activity_code=activity_code)
    row_id = int(row.get("row_id") or 0)

    pre_verify_res = client.get(
        f"/api/v1/payment-statements/eligible-lines?project_code={project_code}&payment_contract_item_id={payment_item_id}",
        headers=admin,
    )
    assert pre_verify_res.status_code == 200, pre_verify_res.text
    assert pre_verify_res.json().get("data") == []

    patch_res = client.patch(
        f"/api/v1/project-control/payment-work-activities/{row_id}/boq/{payment_item_id}",
        json={"specialist_approved_quantity": 10.0, "supervisor_approved_quantity": 12.5},
        headers=admin,
    )
    assert patch_res.status_code == 200, patch_res.text

    measured_res = client.get(
        (
            f"/api/v1/payment-statements/eligible-lines?project_code={project_code}"
            f"&payment_contract_item_id={payment_item_id}&source_status=MEASURED"
        ),
        headers=admin,
    )
    assert measured_res.status_code == 200, measured_res.text
    measured_rows = measured_res.json().get("data") or []
    assert len(measured_rows) == 1
    assert measured_rows[0].get("source_status") == "MEASURED"
    assert measured_rows[0].get("measurement_status") == "MEASURED"
    assert measured_rows[0].get("is_draft_ready") is True

    verify_res = client.post(
        f"/api/v1/project-control/activity-measurements/{row_id}/transition",
        json={"target": "VERIFIED"},
        headers=admin,
    )
    assert verify_res.status_code == 200, verify_res.text

    eligible_res = client.get(
        f"/api/v1/payment-statements/eligible-lines?project_code={project_code}&payment_contract_item_id={payment_item_id}",
        headers=admin,
    )
    assert eligible_res.status_code == 200, eligible_res.text
    eligible_rows = eligible_res.json().get("data") or []
    assert len(eligible_rows) == 1
    assert float(eligible_rows[0].get("quantity") or 0) == 12.5
    assert float(eligible_rows[0].get("gross_amount") or 0) == 250.0
    assert eligible_rows[0].get("source_status") == "READY"
    assert eligible_rows[0].get("is_draft_ready") is True

    create_res = client.post(
        "/api/v1/payment-statements",
        json={
            "project_code": project_code,
            "organization_id": organization_id,
            "source_keys": [eligible_rows[0]["source_key"]],
        },
        headers=admin,
    )
    assert create_res.status_code == 200, create_res.text
    statement = create_res.json().get("data") or {}
    statement_id = int(statement.get("id") or 0)
    assert statement_id > 0
    assert statement.get("status_code") == "DRAFT"
    assert len(statement.get("lines") or []) == 1
    assert float((statement.get("lines") or [{}])[0].get("period_quantity") or 0) == 12.5

    reserved_res = client.get(
        f"/api/v1/payment-statements/eligible-lines?project_code={project_code}&payment_contract_item_id={payment_item_id}",
        headers=admin,
    )
    assert reserved_res.status_code == 200, reserved_res.text
    assert reserved_res.json().get("data") == []

    reserved_source_res = client.get(
        (
            f"/api/v1/payment-statements/eligible-lines?project_code={project_code}"
            f"&payment_contract_item_id={payment_item_id}&source_status=RESERVED"
        ),
        headers=admin,
    )
    assert reserved_source_res.status_code == 200, reserved_source_res.text
    reserved_rows = reserved_source_res.json().get("data") or []
    assert len(reserved_rows) == 1
    assert reserved_rows[0].get("source_status") == "RESERVED"
    assert reserved_rows[0].get("is_draft_ready") is False

    submit_res = client.post(
        f"/api/v1/payment-statements/{statement_id}/transition",
        json={"target": "SUBMITTED"},
        headers=admin,
    )
    assert submit_res.status_code == 200, submit_res.text
    assert (submit_res.json().get("data") or {}).get("status_code") == "SUBMITTED"

    reopen_res = client.post(
        f"/api/v1/project-control/activity-measurements/{row_id}/transition",
        json={"target": "REOPEN"},
        headers=admin,
    )
    assert reopen_res.status_code == 409, reopen_res.text


def test_payment_statement_creates_draft_from_measured_boq_source() -> None:
    admin = admin_headers(client)
    context = _seed_project_control_measurement(admin)
    project_code = str(context["project_code"])
    activity_code = str(context["activity_code"])
    organization_id = int(context["organization_id"])

    payment_item_id = _seed_and_link_payment_boq(
        admin,
        project_code=project_code,
        organization_id=organization_id,
        activity_code=activity_code,
        title="Statement measured BOQ item",
        contract_quantity=100.0,
        unit_rate=20.0,
    )
    row = _measurement_row(admin, project_code=project_code, activity_code=activity_code)
    row_id = int(row.get("row_id") or 0)

    patch_res = client.patch(
        f"/api/v1/project-control/payment-work-activities/{row_id}/boq/{payment_item_id}",
        json={"specialist_approved_quantity": 10.0, "supervisor_approved_quantity": 12.5},
        headers=admin,
    )
    assert patch_res.status_code == 200, patch_res.text

    measured_res = client.get(
        (
            f"/api/v1/payment-statements/eligible-lines?project_code={project_code}"
            f"&payment_contract_item_id={payment_item_id}&source_status=MEASURED"
        ),
        headers=admin,
    )
    assert measured_res.status_code == 200, measured_res.text
    measured_rows = measured_res.json().get("data") or []
    assert len(measured_rows) == 1
    assert measured_rows[0].get("source_status") == "MEASURED"
    assert measured_rows[0].get("is_draft_ready") is True
    assert "PENDING_VERIFY" in str(measured_rows[0].get("warnings") or "")

    create_res = client.post(
        "/api/v1/payment-statements",
        json={
            "project_code": project_code,
            "organization_id": organization_id,
            "source_keys": [measured_rows[0]["source_key"]],
            "filters": {"source_status": "MEASURED"},
        },
        headers=admin,
    )
    assert create_res.status_code == 200, create_res.text
    statement = create_res.json().get("data") or {}
    assert statement.get("status_code") == "DRAFT"
    assert float((statement.get("lines") or [{}])[0].get("period_quantity") or 0) == 12.5

    ready_res = client.get(
        f"/api/v1/payment-statements/eligible-lines?project_code={project_code}&payment_contract_item_id={payment_item_id}",
        headers=admin,
    )
    assert ready_res.status_code == 200, ready_res.text
    assert ready_res.json().get("data") == []

    reserved_res = client.get(
        (
            f"/api/v1/payment-statements/eligible-lines?project_code={project_code}"
            f"&payment_contract_item_id={payment_item_id}&source_status=RESERVED"
        ),
        headers=admin,
    )
    assert reserved_res.status_code == 200, reserved_res.text
    reserved_rows = reserved_res.json().get("data") or []
    assert len(reserved_rows) == 1
    assert reserved_rows[0].get("source_status") == "RESERVED"
    assert reserved_rows[0].get("is_draft_ready") is False


def test_payment_statement_pms_unlock_rules_gate_sources_and_submit() -> None:
    admin = admin_headers(client)
    context = _seed_project_control_measurement(admin)
    project_code = str(context["project_code"])
    activity_code = str(context["activity_code"])
    organization_id = int(context["organization_id"])

    payment_item_id = _seed_and_link_payment_boq(
        admin,
        project_code=project_code,
        organization_id=organization_id,
        activity_code=activity_code,
        title="PMS unlocked BOQ item",
        contract_quantity=100.0,
        unit_rate=20.0,
    )
    row = _measurement_row(admin, project_code=project_code, activity_code=activity_code)
    row_id = int(row.get("row_id") or 0)

    options_res = client.get(f"/api/v1/settings/payment-contract-items/{payment_item_id}/pms-options", headers=admin)
    assert options_res.status_code == 200, options_res.text
    options = options_res.json()
    template = (options.get("templates") or [])[0]
    template_id = int(template.get("pms_template_id") or 0)
    assert template_id > 0
    assert {step.get("step_code") for step in template.get("steps") or []} >= {"WORK", "QC"}

    save_rules_res = client.post(
        f"/api/v1/settings/payment-contract-items/{payment_item_id}/pms-rules",
        json={"rules": [{"pms_template_id": template_id, "unlock_step_code": "QC"}]},
        headers=admin,
    )
    assert save_rules_res.status_code == 200, save_rules_res.text
    active_rules = save_rules_res.json().get("active_rules") or []
    assert len(active_rules) == 1
    rule_id = int(active_rules[0].get("id") or 0)
    assert rule_id > 0
    assert active_rules[0].get("unlock_step_code") == "QC"

    patch_boq_res = client.patch(
        f"/api/v1/project-control/payment-work-activities/{row_id}/boq/{payment_item_id}",
        json={"specialist_approved_quantity": 10.0, "supervisor_approved_quantity": 12.5},
        headers=admin,
    )
    assert patch_boq_res.status_code == 200, patch_boq_res.text

    work_step_res = client.patch(
        f"/api/v1/project-control/activity-measurements/{row_id}",
        json={"supervisor_pms_step_code": "WORK"},
        headers=admin,
    )
    assert work_step_res.status_code == 200, work_step_res.text

    measured_res = client.get(
        (
            f"/api/v1/payment-statements/eligible-lines?project_code={project_code}"
            f"&payment_contract_item_id={payment_item_id}&source_status=MEASURED"
        ),
        headers=admin,
    )
    assert measured_res.status_code == 200, measured_res.text
    assert measured_res.json().get("data") == []

    review_res = client.get(
        (
            f"/api/v1/payment-statements/eligible-lines?project_code={project_code}"
            f"&payment_contract_item_id={payment_item_id}&source_status=REVIEW"
        ),
        headers=admin,
    )
    assert review_res.status_code == 200, review_res.text
    review_rows = review_res.json().get("data") or []
    assert len(review_rows) == 1
    assert review_rows[0].get("pms_gate_status") == "NOT_UNLOCKED"
    assert review_rows[0].get("is_draft_ready") is False

    blocked_create_res = client.post(
        "/api/v1/payment-statements",
        json={
            "project_code": project_code,
            "organization_id": organization_id,
            "source_keys": [review_rows[0]["source_key"]],
            "filters": {"source_status": "REVIEW"},
        },
        headers=admin,
    )
    assert blocked_create_res.status_code == 400, blocked_create_res.text

    or_rules_res = client.post(
        f"/api/v1/settings/payment-contract-items/{payment_item_id}/pms-rules",
        json={
            "rules": [
                {"pms_template_id": template_id, "unlock_step_code": "WORK"},
                {"pms_template_id": template_id, "unlock_step_code": "QC"},
            ]
        },
        headers=admin,
    )
    assert or_rules_res.status_code == 200, or_rules_res.text
    assert len(or_rules_res.json().get("active_rules") or []) == 2
    or_unlocked_res = client.get(
        (
            f"/api/v1/payment-statements/eligible-lines?project_code={project_code}"
            f"&payment_contract_item_id={payment_item_id}&source_status=MEASURED"
        ),
        headers=admin,
    )
    assert or_unlocked_res.status_code == 200, or_unlocked_res.text
    or_rows = or_unlocked_res.json().get("data") or []
    assert len(or_rows) == 1
    assert or_rows[0].get("pms_gate_status") == "UNLOCKED"

    restore_qc_rule_res = client.post(
        f"/api/v1/settings/payment-contract-items/{payment_item_id}/pms-rules",
        json={"rules": [{"pms_template_id": template_id, "unlock_step_code": "QC"}]},
        headers=admin,
    )
    assert restore_qc_rule_res.status_code == 200, restore_qc_rule_res.text
    restored_payload = restore_qc_rule_res.json()
    assert len(restored_payload.get("active_rules") or []) == 1
    assert any(rule.get("unlock_step_code") == "WORK" and rule.get("is_active") is False for rule in restored_payload.get("rules") or [])

    qc_step_res = client.patch(
        f"/api/v1/project-control/activity-measurements/{row_id}",
        json={"supervisor_pms_step_code": "QC"},
        headers=admin,
    )
    assert qc_step_res.status_code == 200, qc_step_res.text

    previous_stage_item_id = _seed_and_link_payment_boq(
        admin,
        project_code=project_code,
        organization_id=organization_id,
        activity_code=activity_code,
        title="Previous PMS stage BOQ item",
        contract_quantity=100.0,
        unit_rate=10.0,
    )
    previous_rule_res = client.post(
        f"/api/v1/settings/payment-contract-items/{previous_stage_item_id}/pms-rules",
        json={"rules": [{"pms_template_id": template_id, "unlock_step_code": "WORK"}]},
        headers=admin,
    )
    assert previous_rule_res.status_code == 200, previous_rule_res.text
    previous_boq_patch_res = client.patch(
        f"/api/v1/project-control/payment-work-activities/{row_id}/boq/{previous_stage_item_id}",
        json={"specialist_approved_quantity": 4.0, "supervisor_approved_quantity": 4.0},
        headers=admin,
    )
    assert previous_boq_patch_res.status_code == 200, previous_boq_patch_res.text
    previous_stage_res = client.get(
        (
            f"/api/v1/payment-statements/eligible-lines?project_code={project_code}"
            f"&payment_contract_item_id={previous_stage_item_id}&source_status=MEASURED"
        ),
        headers=admin,
    )
    assert previous_stage_res.status_code == 200, previous_stage_res.text
    previous_rows = previous_stage_res.json().get("data") or []
    assert len(previous_rows) == 1
    assert previous_rows[0].get("pms_gate_status") == "UNLOCKED"
    assert float(previous_rows[0].get("gross_amount") or 0) == 40.0

    unlocked_res = client.get(
        (
            f"/api/v1/payment-statements/eligible-lines?project_code={project_code}"
            f"&payment_contract_item_id={payment_item_id}&source_status=MEASURED"
        ),
        headers=admin,
    )
    assert unlocked_res.status_code == 200, unlocked_res.text
    unlocked_rows = unlocked_res.json().get("data") or []
    assert len(unlocked_rows) == 1
    assert unlocked_rows[0].get("pms_gate_status") == "UNLOCKED"
    assert int(unlocked_rows[0].get("pms_rule_id") or 0) == rule_id
    assert int(unlocked_rows[0].get("pms_mapping_id") or 0) == int(context["mapping_id"])
    assert float(unlocked_rows[0].get("gross_amount") or 0) == 250.0

    create_res = client.post(
        "/api/v1/payment-statements",
        json={
            "project_code": project_code,
            "organization_id": organization_id,
            "source_keys": [unlocked_rows[0]["source_key"]],
            "filters": {"source_status": "MEASURED"},
        },
        headers=admin,
    )
    assert create_res.status_code == 200, create_res.text
    statement = create_res.json().get("data") or {}
    statement_id = int(statement.get("id") or 0)
    assert statement_id > 0
    source_snapshot = ((statement.get("lines") or [{}])[0].get("sources") or [{}])[0]
    assert int(source_snapshot.get("pms_rule_id") or 0) == rule_id
    assert int(source_snapshot.get("pms_mapping_id") or 0) == int(context["mapping_id"])
    assert source_snapshot.get("pms_gate_status") == "UNLOCKED"

    reverted_step_res = client.patch(
        f"/api/v1/project-control/activity-measurements/{row_id}",
        json={"supervisor_pms_step_code": "WORK"},
        headers=admin,
    )
    assert reverted_step_res.status_code == 200, reverted_step_res.text
    blocked_submit_res = client.post(
        f"/api/v1/payment-statements/{statement_id}/transition",
        json={"target": "SUBMITTED"},
        headers=admin,
    )
    assert blocked_submit_res.status_code == 409, blocked_submit_res.text

    restored_step_res = client.patch(
        f"/api/v1/project-control/activity-measurements/{row_id}",
        json={"supervisor_pms_step_code": "QC"},
        headers=admin,
    )
    assert restored_step_res.status_code == 200, restored_step_res.text
    submit_res = client.post(
        f"/api/v1/payment-statements/{statement_id}/transition",
        json={"target": "SUBMITTED"},
        headers=admin,
    )
    assert submit_res.status_code == 200, submit_res.text
    assert (submit_res.json().get("data") or {}).get("status_code") == "SUBMITTED"
