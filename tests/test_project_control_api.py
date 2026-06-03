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
)


client = TestClient(app)


def _seed_activity_with_pms(
    headers: dict[str, str],
    *,
    project_code: str,
    organization_id: int,
    work_package: str | None = None,
) -> tuple[str, int, str]:
    activity_code = f"PCM{uuid4().hex[:5].upper()}"
    activity_res = client.post(
        "/api/v1/settings/site-log-activity-catalog/upsert",
        json={
            "project_code": project_code,
            "organization_id": organization_id,
            "activity_code": activity_code,
            "activity_title": "Project control measured activity",
            "default_location": "Deck A",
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

    template_code = f"PCPMS{uuid4().hex[:4].upper()}"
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
    discipline_code: str,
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
                "location": "Deck A",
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
    assert patched.get("supervisor_pms_step_code") == "QC"
    assert patched.get("supervisor_pms_step_title") == "QC Passed"
    assert float(patched.get("supervisor_pms_step_weight_pct") or 0) == 30.0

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
        f"/api/v1/project-control/activity-measurements/{row_id}",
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
