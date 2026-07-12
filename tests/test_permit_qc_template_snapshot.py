from __future__ import annotations

import uuid

from fastapi.testclient import TestClient

from app.db.models import Discipline, Organization, OrganizationApprovalRoute, Project
from app.db.session import SessionLocal
from app.main import app
from tests.auth_helpers import get_auth_headers


client = TestClient(app)


def _admin_headers() -> dict[str, str]:
    return get_auth_headers(client)


def _current_user_org_id(headers: dict[str, str]) -> int:
    res = client.get("/api/v1/auth/me", headers=headers)
    assert res.status_code == 200, res.text
    return int(res.json().get("organization_id") or 0)


def _ensure_permit_approval_route(headers: dict[str, str], *, consultant_org_id: int, project_code: str) -> None:
    contractor_org_id = _current_user_org_id(headers)
    assert contractor_org_id > 0
    with SessionLocal() as db:
        row = (
            db.query(OrganizationApprovalRoute)
            .filter(
                OrganizationApprovalRoute.contractor_org_id == contractor_org_id,
                OrganizationApprovalRoute.approver_org_id == int(consultant_org_id),
                OrganizationApprovalRoute.project_code == str(project_code).upper(),
                OrganizationApprovalRoute.organization_contract_id.is_(None),
            )
            .first()
        )
        if row is None:
            row = OrganizationApprovalRoute(
                contractor_org_id=contractor_org_id,
                approver_org_id=int(consultant_org_id),
                project_code=str(project_code).upper(),
                organization_contract_id=None,
                sort_order=1,
            )
            db.add(row)
        row.applies_to_permit_qc = True
        row.applies_to_site_log = False
        row.applies_to_comm_items = False
        row.is_default = True
        row.is_active = True
        db.commit()


def _seed_project_discipline_org() -> tuple[str, str, int]:
    project_code = f"PS{uuid.uuid4().hex[:6]}".upper()
    discipline_code = f"PS{uuid.uuid4().hex[:4]}".upper()
    org_code = f"PCONS_{uuid.uuid4().hex[:7]}".upper()
    with SessionLocal() as db:
        if not db.query(Project).filter(Project.code == project_code).first():
            db.add(Project(code=project_code, name_e=project_code, name_p=project_code, is_active=True))
        if not db.query(Discipline).filter(Discipline.code == discipline_code).first():
            db.add(Discipline(code=discipline_code, name_e=discipline_code, name_p=discipline_code))
        org = db.query(Organization).filter(Organization.code == org_code).first()
        if not org:
            org = Organization(code=org_code, name=org_code, org_type="consultant", is_active=True)
            db.add(org)
            db.flush()
        db.commit()
        db.refresh(org)
        return project_code, discipline_code, int(org.id)


def _create_template_with_single_check(
    headers: dict[str, str],
    *,
    project_code: str,
    discipline_code: str,
    consultant_org_id: int,
    check_label: str,
) -> tuple[int, int, int]:
    template_code = f"SNAP_{uuid.uuid4().hex[:6]}".upper()
    template_res = client.post(
        "/api/v1/permit-qc/templates/upsert",
        headers=headers,
        json={
            "code": template_code,
            "name": f"Template {template_code}",
            "project_code": project_code,
            "discipline_code": discipline_code,
            "is_active": True,
            "is_default": True,
        },
    )
    assert template_res.status_code == 200, template_res.text
    template_id = int((template_res.json().get("data") or {}).get("id") or 0)
    assert template_id > 0

    station_res = client.post(
        f"/api/v1/permit-qc/templates/{template_id}/stations/upsert",
        headers=headers,
        json={
            "station_key": "SNAP_STAGE",
            "station_label": "Snapshot Stage",
            "organization_id": consultant_org_id,
            "is_required": True,
            "is_active": True,
            "sort_order": 1,
        },
    )
    assert station_res.status_code == 200, station_res.text
    station_id = int((((station_res.json().get("data") or {}).get("stations") or [{}])[0].get("id") or 0))
    assert station_id > 0

    check_res = client.post(
        f"/api/v1/permit-qc/templates/{template_id}/checks/upsert",
        headers=headers,
        json={
            "station_id": station_id,
            "check_code": "SNAP_BOOL",
            "check_label": check_label,
            "check_type": "BOOLEAN",
            "is_required": True,
            "is_active": True,
            "sort_order": 1,
        },
    )
    assert check_res.status_code == 200, check_res.text
    check_rows = ((((check_res.json().get("data") or {}).get("stations") or [{}])[0].get("checks") or []))
    check_id = int((check_rows[0].get("id") or 0))
    assert check_id > 0

    assignment_res = client.post(
        "/api/v1/permit-qc/template-assignments/upsert",
        headers=headers,
        json={
            "template_id": template_id,
            "project_code": project_code,
            "discipline_code": discipline_code,
            "priority": 100,
            "is_active": True,
        },
    )
    assert assignment_res.status_code == 200, assignment_res.text

    return template_id, station_id, check_id


def _create_and_submit_permit(
    headers: dict[str, str],
    *,
    project_code: str,
    discipline_code: str,
    template_id: int,
    consultant_org_id: int,
    title: str,
) -> dict:
    permit_no = f"{project_code}-SNAP-{uuid.uuid4().hex[:6]}".upper()
    create_res = client.post(
        "/api/v1/permit-qc/create",
        headers=headers,
        json={
            "module_key": "contractor",
            "permit_no": permit_no,
            "permit_date": "2026-02-28T00:00:00",
            "title": title,
            "project_code": project_code,
            "discipline_code": discipline_code,
            "template_id": template_id,
            "consultant_org_id": consultant_org_id,
        },
    )
    assert create_res.status_code == 200, create_res.text
    permit_id = int((create_res.json().get("data") or {}).get("id") or 0)
    assert permit_id > 0

    submit_res = client.post(f"/api/v1/permit-qc/{permit_id}/submit", headers=headers)
    assert submit_res.status_code == 200, submit_res.text
    return submit_res.json().get("data") or {}


def test_permit_qc_template_snapshot_is_immutable_after_first_submit() -> None:
    headers = _admin_headers()
    project_code, discipline_code, consultant_org_id = _seed_project_discipline_org()
    template_id, station_id, check_id = _create_template_with_single_check(
        headers,
        project_code=project_code,
        discipline_code=discipline_code,
        consultant_org_id=consultant_org_id,
        check_label="Initial Snapshot Label",
    )
    _ensure_permit_approval_route(headers, consultant_org_id=consultant_org_id, project_code=project_code)

    first_permit = _create_and_submit_permit(
        headers,
        project_code=project_code,
        discipline_code=discipline_code,
        template_id=template_id,
        consultant_org_id=consultant_org_id,
        title="First permit before template update",
    )
    first_checks = (((first_permit.get("stations") or [{}])[0].get("checks") or []))
    assert first_checks
    assert first_checks[0].get("check_label") == "Initial Snapshot Label"

    update_check_res = client.post(
        f"/api/v1/permit-qc/templates/{template_id}/checks/upsert",
        headers=headers,
        json={
            "id": check_id,
            "station_id": station_id,
            "check_code": "SNAP_BOOL",
            "check_label": "Updated Template Label",
            "check_type": "BOOLEAN",
            "is_required": True,
            "is_active": True,
            "sort_order": 1,
        },
    )
    assert update_check_res.status_code == 200, update_check_res.text

    first_detail_res = client.get(
        f"/api/v1/permit-qc/{int(first_permit.get('id') or 0)}?module_key=contractor",
        headers=headers,
    )
    assert first_detail_res.status_code == 200, first_detail_res.text
    first_detail_checks = (((first_detail_res.json().get("data") or {}).get("stations") or [{}])[0].get("checks") or [])
    assert first_detail_checks[0].get("check_label") == "Initial Snapshot Label"

    second_permit = _create_and_submit_permit(
        headers,
        project_code=project_code,
        discipline_code=discipline_code,
        template_id=template_id,
        consultant_org_id=consultant_org_id,
        title="Second permit after template update",
    )
    second_checks = (((second_permit.get("stations") or [{}])[0].get("checks") or []))
    assert second_checks
    assert second_checks[0].get("check_label") == "Updated Template Label"


def test_permit_qc_hold_point_station_is_required_snapshotted_and_released() -> None:
    headers = _admin_headers()
    project_code, discipline_code, consultant_org_id = _seed_project_discipline_org()
    template_id, station_id, _check_id = _create_template_with_single_check(
        headers,
        project_code=project_code,
        discipline_code=discipline_code,
        consultant_org_id=consultant_org_id,
        check_label="Hold point required check",
    )
    _ensure_permit_approval_route(headers, consultant_org_id=consultant_org_id, project_code=project_code)

    hold_note = "Stop before cover approval"
    station_res = client.post(
        f"/api/v1/permit-qc/templates/{template_id}/stations/upsert",
        headers=headers,
        json={
            "id": station_id,
            "station_key": "SNAP_STAGE",
            "station_label": "Hold Point Stage",
            "organization_id": consultant_org_id,
            "is_required": False,
            "is_hold_point": True,
            "hold_point_note": hold_note,
            "is_active": True,
            "sort_order": 1,
        },
    )
    assert station_res.status_code == 200, station_res.text
    template_station = (((station_res.json().get("data") or {}).get("stations") or [{}])[0])
    assert template_station.get("is_hold_point") is True
    assert template_station.get("is_required") is True
    assert template_station.get("hold_point_note") == hold_note

    submitted = _create_and_submit_permit(
        headers,
        project_code=project_code,
        discipline_code=discipline_code,
        template_id=template_id,
        consultant_org_id=consultant_org_id,
        title="Hold point permit",
    )
    station = (submitted.get("stations") or [{}])[0]
    checks = station.get("checks") or []
    assert station.get("is_hold_point") is True
    assert station.get("is_required") is True
    assert station.get("hold_point_note") == hold_note
    assert station.get("hold_point_status") == "PENDING_RELEASE"
    assert checks

    contractor_qc = client.post(
        f"/api/v1/permit-qc/{int(submitted.get('id') or 0)}/contractor-qc",
        headers=headers,
        json={
            "station_id": int(station.get("id") or 0),
            "checks": [{"check_id": int(checks[0].get("id") or 0), "value_bool": True}],
        },
    )
    assert contractor_qc.status_code == 200, contractor_qc.text
    request_res = client.post(
        f"/api/v1/permit-qc/{int(submitted.get('id') or 0)}/request-inspection",
        headers=headers,
        json={"station_id": int(station.get("id") or 0)},
    )
    assert request_res.status_code == 200, request_res.text

    review_res = client.post(
        f"/api/v1/permit-qc/{int(submitted.get('id') or 0)}/review",
        headers=headers,
        json={
            "station_id": int(station.get("id") or 0),
            "action": "APPROVE",
            "checks": [
                {
                    "check_id": int(checks[0].get("id") or 0),
                    "value_bool": True,
                }
            ],
        },
    )
    assert review_res.status_code == 200, review_res.text
    reviewed_station = ((review_res.json().get("data") or {}).get("stations") or [{}])[0]
    assert reviewed_station.get("status_code") == "APPROVED_LOCKED"
    assert reviewed_station.get("is_hold_point") is True
    assert reviewed_station.get("hold_point_status") == "RELEASED"


def test_permit_qc_pending_hold_point_blocks_later_station_until_released() -> None:
    headers = _admin_headers()
    project_code, discipline_code, consultant_org_id = _seed_project_discipline_org()
    template_id, hold_template_station_id, _check_id = _create_template_with_single_check(
        headers,
        project_code=project_code,
        discipline_code=discipline_code,
        consultant_org_id=consultant_org_id,
        check_label="Hold point check",
    )
    _ensure_permit_approval_route(headers, consultant_org_id=consultant_org_id, project_code=project_code)

    hold_station_res = client.post(
        f"/api/v1/permit-qc/templates/{template_id}/stations/upsert",
        headers=headers,
        json={
            "id": hold_template_station_id,
            "station_key": "HOLD_STAGE",
            "station_label": "Hold Point Stage",
            "organization_id": consultant_org_id,
            "is_required": True,
            "is_hold_point": True,
            "hold_point_note": "Stop before next station",
            "is_active": True,
            "sort_order": 1,
        },
    )
    assert hold_station_res.status_code == 200, hold_station_res.text

    later_station_res = client.post(
        f"/api/v1/permit-qc/templates/{template_id}/stations/upsert",
        headers=headers,
        json={
            "station_key": "AFTER_HOLD",
            "station_label": "After Hold Stage",
            "organization_id": consultant_org_id,
            "is_required": True,
            "is_active": True,
            "sort_order": 2,
        },
    )
    assert later_station_res.status_code == 200, later_station_res.text
    later_template_station = next(
        row
        for row in ((later_station_res.json().get("data") or {}).get("stations") or [])
        if row.get("station_key") == "AFTER_HOLD"
    )
    later_template_station_id = int(later_template_station.get("id") or 0)
    assert later_template_station_id > 0

    later_check_res = client.post(
        f"/api/v1/permit-qc/templates/{template_id}/checks/upsert",
        headers=headers,
        json={
            "station_id": later_template_station_id,
            "check_code": "AFTER_BOOL",
            "check_label": "Later station check",
            "check_type": "BOOLEAN",
            "is_required": True,
            "is_active": True,
            "sort_order": 1,
        },
    )
    assert later_check_res.status_code == 200, later_check_res.text

    submitted = _create_and_submit_permit(
        headers,
        project_code=project_code,
        discipline_code=discipline_code,
        template_id=template_id,
        consultant_org_id=consultant_org_id,
        title="Hold point blocking permit",
    )
    permit_id = int(submitted.get("id") or 0)
    stations = submitted.get("stations") or []
    hold_station = next(row for row in stations if row.get("station_key") == "HOLD_STAGE")
    later_station = next(row for row in stations if row.get("station_key") == "AFTER_HOLD")
    hold_check = (hold_station.get("checks") or [{}])[0]
    later_check = (later_station.get("checks") or [{}])[0]

    blocked_save = client.post(
        f"/api/v1/permit-qc/{permit_id}/contractor-qc",
        headers=headers,
        json={
            "station_id": int(later_station.get("id") or 0),
            "checks": [{"check_id": int(later_check.get("id") or 0), "value_bool": True}],
        },
    )
    assert blocked_save.status_code == 409, blocked_save.text
    assert "Hold Point" in blocked_save.text

    blocked_request = client.post(
        f"/api/v1/permit-qc/{permit_id}/request-inspection",
        headers=headers,
        json={"station_id": int(later_station.get("id") or 0)},
    )
    assert blocked_request.status_code == 409, blocked_request.text
    assert "Hold Point" in blocked_request.text

    hold_qc = client.post(
        f"/api/v1/permit-qc/{permit_id}/contractor-qc",
        headers=headers,
        json={
            "station_id": int(hold_station.get("id") or 0),
            "checks": [{"check_id": int(hold_check.get("id") or 0), "value_bool": True}],
        },
    )
    assert hold_qc.status_code == 200, hold_qc.text
    hold_request = client.post(
        f"/api/v1/permit-qc/{permit_id}/request-inspection",
        headers=headers,
        json={"station_id": int(hold_station.get("id") or 0)},
    )
    assert hold_request.status_code == 200, hold_request.text
    hold_review = client.post(
        f"/api/v1/permit-qc/{permit_id}/review",
        headers=headers,
        json={
            "station_id": int(hold_station.get("id") or 0),
            "action": "APPROVE",
            "checks": [{"check_id": int(hold_check.get("id") or 0), "value_bool": True}],
        },
    )
    assert hold_review.status_code == 200, hold_review.text

    later_save = client.post(
        f"/api/v1/permit-qc/{permit_id}/contractor-qc",
        headers=headers,
        json={
            "station_id": int(later_station.get("id") or 0),
            "checks": [{"check_id": int(later_check.get("id") or 0), "value_bool": True}],
        },
    )
    assert later_save.status_code == 200, later_save.text
    later_request = client.post(
        f"/api/v1/permit-qc/{permit_id}/request-inspection",
        headers=headers,
        json={"station_id": int(later_station.get("id") or 0)},
    )
    assert later_request.status_code == 200, later_request.text
    refreshed_later = next(
        row for row in ((later_request.json().get("data") or {}).get("stations") or []) if row.get("station_key") == "AFTER_HOLD"
    )
    assert refreshed_later.get("status_code") == "INSPECTION_REQUESTED"
