from __future__ import annotations

import uuid

from fastapi.testclient import TestClient

from app.db.models import Discipline, Organization, OrganizationApprovalRoute, PermitQcPermit, Project, SiteLogActivityCatalog
from app.db.session import SessionLocal
from app.main import app
from app.services.permit_qc.activity_scope_service import list_permit_activity_scope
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


def _seed_project_discipline_and_org() -> tuple[str, str, int]:
    project_code = f"PQ{uuid.uuid4().hex[:6]}".upper()
    discipline_code = f"PD{uuid.uuid4().hex[:4]}".upper()
    consultant_code = f"CONS_{uuid.uuid4().hex[:8]}".upper()

    with SessionLocal() as db:
        project = db.query(Project).filter(Project.code == project_code).first()
        if not project:
            db.add(
                Project(
                    code=project_code,
                    name_e=f"Permit QC {project_code}",
                    name_p=f"Permit QC {project_code}",
                    is_active=True,
                )
            )

        discipline = db.query(Discipline).filter(Discipline.code == discipline_code).first()
        if not discipline:
            db.add(
                Discipline(
                    code=discipline_code,
                    name_e=f"Permit QC {discipline_code}",
                    name_p=f"Permit QC {discipline_code}",
                )
            )

        consultant_org = db.query(Organization).filter(Organization.code == consultant_code).first()
        if not consultant_org:
            consultant_org = Organization(
                code=consultant_code,
                name=f"Permit Consultant {consultant_code}",
                org_type="consultant",
                is_active=True,
            )
            db.add(consultant_org)
        db.commit()
        db.refresh(consultant_org)
        return project_code, discipline_code, int(consultant_org.id)


def _seed_template(
    headers: dict[str, str],
    *,
    project_code: str,
    discipline_code: str,
    consultant_org_id: int,
) -> tuple[int, int, int]:
    template_code = f"TPL_{uuid.uuid4().hex[:7]}".upper()
    create_template = client.post(
        "/api/v1/permit-qc/templates/upsert",
        headers=headers,
        json={
            "code": template_code,
            "name": f"Template {template_code}",
            "description": "Core permit QC template",
            "project_code": project_code,
            "discipline_code": discipline_code,
            "is_active": True,
            "is_default": True,
        },
    )
    assert create_template.status_code == 200, create_template.text
    template = (create_template.json().get("data") or {})
    template_id = int(template.get("id") or 0)
    assert template_id > 0

    add_station = client.post(
        f"/api/v1/permit-qc/templates/{template_id}/stations/upsert",
        headers=headers,
        json={
            "station_key": "S1",
            "station_label": "Consultant Station",
            "organization_id": consultant_org_id,
            "is_required": True,
            "is_active": True,
            "sort_order": 1,
        },
    )
    assert add_station.status_code == 200, add_station.text
    station_rows = (add_station.json().get("data") or {}).get("stations") or []
    station_id = int(station_rows[0].get("id") or 0)
    assert station_id > 0

    add_check = client.post(
        f"/api/v1/permit-qc/templates/{template_id}/checks/upsert",
        headers=headers,
        json={
            "station_id": station_id,
            "check_code": "CHK_BOOL",
            "check_label": "Boolean check",
            "check_type": "BOOLEAN",
            "is_required": True,
            "is_active": True,
            "sort_order": 1,
        },
    )
    assert add_check.status_code == 200, add_check.text
    check_rows = (((add_check.json().get("data") or {}).get("stations") or [{}])[0].get("checks") or [])
    check_id = int(check_rows[0].get("id") or 0)
    assert check_id > 0
    return template_id, station_id, check_id


def _assign_template(
    headers: dict[str, str],
    *,
    template_id: int,
    project_code: str,
    discipline_code: str,
) -> int:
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
    assignment_id = int((assignment_res.json().get("data") or {}).get("id") or 0)
    assert assignment_id > 0
    return assignment_id


def test_permit_qc_activity_scope_matches_display_floor_and_block_labels() -> None:
    project_code = f"PA{uuid.uuid4().hex[:6]}".upper()
    work_package = f"{project_code}-PKG004"
    match_code = f"ACT{uuid.uuid4().hex[:6]}".upper()
    other_floor_code = f"ACT{uuid.uuid4().hex[:6]}".upper()
    other_block_code = f"ACT{uuid.uuid4().hex[:6]}".upper()

    with SessionLocal() as db:
        db.add(
            Project(
                code=project_code,
                name_e=f"Activity Scope {project_code}",
                name_p=f"Activity Scope {project_code}",
                is_active=True,
            )
        )
        db.add_all(
            [
                SiteLogActivityCatalog(
                    project_code=project_code,
                    activity_code=match_code,
                    activity_title="Matched floor and block",
                    work_package=work_package,
                    floor="L15",
                    default_location="A",
                    is_active=True,
                    sort_order=1,
                ),
                SiteLogActivityCatalog(
                    project_code=project_code,
                    activity_code=other_floor_code,
                    activity_title="Wrong floor",
                    work_package=work_package,
                    floor="L14",
                    default_location="A",
                    is_active=True,
                    sort_order=2,
                ),
                SiteLogActivityCatalog(
                    project_code=project_code,
                    activity_code=other_block_code,
                    activity_title="Wrong block",
                    work_package=work_package,
                    floor="L15",
                    default_location="B",
                    is_active=True,
                    sort_order=3,
                ),
            ]
        )
        db.commit()

        permit = PermitQcPermit(
            id=1_900_000_000 + int(uuid.uuid4().int % 1_000_000),
            permit_no=f"{project_code}-PERMIT-SCOPE",
            title="Display scope labels",
            project_code=project_code,
            discipline_code="PERMIT",
            status_code="DRAFT",
            work_package=work_package,
            floor_label="L15 - طبقه پانزدهم",
            wall_name="بلوک A",
        )
        result = list_permit_activity_scope(db, permit=permit, module_key="contractor")

    codes = {str(row.get("activity_code") or "") for row in result.get("data") or []}
    assert codes == {match_code}


def test_permit_qc_create_does_not_require_discipline_code() -> None:
    headers = _admin_headers()
    project_code, discipline_code, consultant_org_id = _seed_project_discipline_and_org()
    _ensure_permit_approval_route(headers, consultant_org_id=consultant_org_id, project_code=project_code)
    template_id, _, _ = _seed_template(
        headers,
        project_code=project_code,
        discipline_code=discipline_code,
        consultant_org_id=consultant_org_id,
    )
    assignment_res = client.post(
        "/api/v1/permit-qc/template-assignments/upsert",
        headers=headers,
        json={
            "template_id": template_id,
            "project_code": project_code,
            "priority": 100,
            "is_active": True,
        },
    )
    assert assignment_res.status_code == 200, assignment_res.text
    assignment_id = int((assignment_res.json().get("data") or {}).get("id") or 0)
    assert assignment_id > 0

    permit_no = f"{project_code}-PERMIT-{uuid.uuid4().hex[:6]}".upper()
    create_res = client.post(
        "/api/v1/permit-qc/create",
        headers=headers,
        json={
            "module_key": "contractor",
            "permit_no": permit_no,
            "permit_date": "2026-02-28T00:00:00",
            "title": "Permit without discipline",
            "project_code": project_code,
            "template_id": template_id,
            "template_assignment_id": assignment_id,
            "consultant_org_id": consultant_org_id,
        },
    )
    assert create_res.status_code == 200, create_res.text
    created = create_res.json().get("data") or {}
    assert int(created.get("id") or 0) > 0
    assert created.get("project_code") == project_code
    assert created.get("discipline_code") in (None, "")


def test_permit_qc_document_catalog_defaults_and_upsert() -> None:
    headers = _admin_headers()

    list_res = client.get("/api/v1/permit-qc/document-catalog", headers=headers)
    assert list_res.status_code == 200, list_res.text
    rows = list_res.json().get("data") or []
    assert any(row.get("code") == "VT" and row.get("is_default") is True for row in rows)

    code = f"QC{uuid.uuid4().hex[:6]}".upper()
    upsert_res = client.post(
        "/api/v1/permit-qc/document-catalog/upsert",
        headers=headers,
        json={
            "code": code,
            "label": f"Custom QC Document {code}",
            "description": "custom document",
            "sort_order": 501,
            "is_active": True,
        },
    )
    assert upsert_res.status_code == 200, upsert_res.text
    created = upsert_res.json().get("data") or {}
    assert created.get("code") == code
    assert created.get("is_default") is False

    inactive_res = client.post(
        "/api/v1/permit-qc/document-catalog/upsert",
        headers=headers,
        json={
            "id": created.get("id"),
            "code": code,
            "label": f"Custom QC Document {code}",
            "description": "custom document inactive",
            "sort_order": 501,
            "is_active": False,
        },
    )
    assert inactive_res.status_code == 200, inactive_res.text

    active_only_res = client.get("/api/v1/permit-qc/document-catalog", headers=headers)
    assert active_only_res.status_code == 200, active_only_res.text
    assert all(row.get("code") != code for row in active_only_res.json().get("data") or [])

    include_inactive_res = client.get("/api/v1/permit-qc/document-catalog?include_inactive=true", headers=headers)
    assert include_inactive_res.status_code == 200, include_inactive_res.text
    assert any(row.get("code") == code and row.get("is_active") is False for row in include_inactive_res.json().get("data") or [])


def test_permit_qc_core_flow_with_review_timeline_and_attachments() -> None:
    headers = _admin_headers()
    project_code, discipline_code, consultant_org_id = _seed_project_discipline_and_org()
    _ensure_permit_approval_route(headers, consultant_org_id=consultant_org_id, project_code=project_code)
    template_id, _, _ = _seed_template(
        headers,
        project_code=project_code,
        discipline_code=discipline_code,
        consultant_org_id=consultant_org_id,
    )
    _assign_template(
        headers,
        template_id=template_id,
        project_code=project_code,
        discipline_code=discipline_code,
    )

    permit_no = f"{project_code}-PERMIT-{uuid.uuid4().hex[:6]}".upper()
    create_res = client.post(
        "/api/v1/permit-qc/create",
        headers=headers,
        json={
            "module_key": "contractor",
            "permit_no": permit_no,
            "permit_date": "2026-02-28T00:00:00",
            "title": "Deck quality permit",
            "description": "initial draft",
            "project_code": project_code,
            "discipline_code": discipline_code,
            "template_id": template_id,
            "consultant_org_id": consultant_org_id,
        },
    )
    assert create_res.status_code == 200, create_res.text
    created = (create_res.json().get("data") or {})
    permit_id = int(created.get("id") or 0)
    assert permit_id > 0
    assert created.get("status_code") == "DRAFT"

    update_res = client.put(
        f"/api/v1/permit-qc/{permit_id}",
        headers=headers,
        json={"title": "Deck quality permit v2", "description": "updated in draft"},
    )
    assert update_res.status_code == 200, update_res.text
    assert (update_res.json().get("data") or {}).get("title") == "Deck quality permit v2"

    submit_res = client.post(f"/api/v1/permit-qc/{permit_id}/submit", headers=headers)
    assert submit_res.status_code == 200, submit_res.text
    submitted = (submit_res.json().get("data") or {})
    assert submitted.get("status_code") == "SUBMITTED"
    removed_endpoint_res = client.post(f"/api/v1/permit-qc/{permit_id}/re" + "submit", headers=headers)
    assert removed_endpoint_res.status_code == 404, removed_endpoint_res.text
    stations = submitted.get("stations") or []
    assert len(stations) == 1
    assert stations[0].get("status_code") == "CONTRACTOR_DRAFT"
    station_id = int(stations[0].get("id") or 0)
    station_checks = stations[0].get("checks") or []
    assert len(station_checks) == 1
    check_id = int(station_checks[0].get("id") or 0)

    review_before_request = client.post(
        f"/api/v1/permit-qc/{permit_id}/review",
        headers=headers,
        json={
            "station_id": station_id,
            "action": "RETURN",
            "note": "Cannot review before request",
            "checks": [{"check_id": check_id, "value_bool": False, "note": "failed"}],
        },
    )
    assert review_before_request.status_code == 409, review_before_request.text

    request_without_qc = client.post(
        f"/api/v1/permit-qc/{permit_id}/request-inspection",
        headers=headers,
        json={"station_id": station_id, "note": "missing contractor qc"},
    )
    assert request_without_qc.status_code == 400, request_without_qc.text

    contractor_qc_initial_res = client.post(
        f"/api/v1/permit-qc/{permit_id}/contractor-qc",
        headers=headers,
        json={
            "station_id": station_id,
            "checks": [{"check_id": check_id, "value_bool": True, "note": "ready for consultant"}],
        },
    )
    assert contractor_qc_initial_res.status_code == 200, contractor_qc_initial_res.text
    request_res = client.post(
        f"/api/v1/permit-qc/{permit_id}/request-inspection",
        headers=headers,
        json={"station_id": station_id, "note": "ready for inspection"},
    )
    assert request_res.status_code == 200, request_res.text
    request_data = request_res.json().get("data") or {}
    assert request_data.get("status_code") == "UNDER_REVIEW"
    assert ((request_data.get("stations") or [{}])[0] or {}).get("status_code") == "INSPECTION_REQUESTED"

    request_twice = client.post(
        f"/api/v1/permit-qc/{permit_id}/request-inspection",
        headers=headers,
        json={"station_id": station_id, "note": "duplicate request"},
    )
    assert request_twice.status_code == 409, request_twice.text

    return_res = client.post(
        f"/api/v1/permit-qc/{permit_id}/review",
        headers=headers,
        json={
            "station_id": station_id,
            "action": "RETURN",
            "note": "Need correction",
            "checks": [{"check_id": check_id, "value_bool": False, "note": "failed"}],
        },
    )
    assert return_res.status_code == 200, return_res.text
    returned_data = return_res.json().get("data") or {}
    assert returned_data.get("status_code") == "RETURNED"
    assert ((returned_data.get("stations") or [{}])[0] or {}).get("status_code") == "RETURNED_TO_CONTRACTOR"

    update_after_return = client.put(
        f"/api/v1/permit-qc/{permit_id}",
        headers=headers,
        json={"description": "corrected after return"},
    )
    assert update_after_return.status_code == 200, update_after_return.text

    contractor_qc_res = client.post(
        f"/api/v1/permit-qc/{permit_id}/contractor-qc",
        headers=headers,
        json={
            "station_id": station_id,
            "checks": [{"check_id": check_id, "value_bool": True, "note": "corrected by contractor"}],
        },
    )
    assert contractor_qc_res.status_code == 200, contractor_qc_res.text
    contractor_qc_data = contractor_qc_res.json().get("data") or {}
    contractor_qc_check = ((contractor_qc_data.get("stations") or [{}])[0].get("checks") or [{}])[0]
    assert contractor_qc_check.get("contractor_value_bool") is True
    assert contractor_qc_check.get("contractor_note") == "corrected by contractor"
    assert contractor_qc_check.get("value_bool") is False

    request_after_return = client.post(
        f"/api/v1/permit-qc/{permit_id}/request-inspection",
        headers=headers,
        json={"station_id": station_id, "note": "corrected and ready"},
    )
    assert request_after_return.status_code == 200, request_after_return.text
    assert (request_after_return.json().get("data") or {}).get("status_code") == "UNDER_REVIEW"

    approve_failed_check_res = client.post(
        f"/api/v1/permit-qc/{permit_id}/review",
        headers=headers,
        json={
            "station_id": station_id,
            "action": "APPROVE",
            "checks": [{"check_id": check_id, "value_bool": False, "note": "still failed"}],
        },
    )
    assert approve_failed_check_res.status_code == 400, approve_failed_check_res.text
    assert "مردود" in approve_failed_check_res.text

    approve_res = client.post(
        f"/api/v1/permit-qc/{permit_id}/review",
        headers=headers,
        json={
            "station_id": station_id,
            "action": "APPROVE",
            "checks": [{"check_id": check_id, "value_bool": True, "note": "ok"}],
        },
    )
    assert approve_res.status_code == 200, approve_res.text
    approved_data = approve_res.json().get("data") or {}
    assert approved_data.get("status_code") == "APPROVED"
    assert ((approved_data.get("stations") or [{}])[0] or {}).get("status_code") == "APPROVED_LOCKED"
    approved_check = ((approved_data.get("stations") or [{}])[0].get("checks") or [{}])[0]
    assert approved_check.get("contractor_value_bool") is True
    assert approved_check.get("contractor_note") == "corrected by contractor"
    assert approved_check.get("value_bool") is True
    assert approved_check.get("note") == "ok"

    edit_locked_res = client.post(
        f"/api/v1/permit-qc/{permit_id}/contractor-qc",
        headers=headers,
        json={
            "station_id": station_id,
            "checks": [{"check_id": check_id, "value_bool": True, "note": "should not edit locked"}],
        },
    )
    assert edit_locked_res.status_code == 409, edit_locked_res.text

    oversize_upload_res = client.post(
        f"/api/v1/permit-qc/{permit_id}/attachments",
        headers=headers,
        data={"module_key": "contractor", "file_kind": "attachment"},
        files={"file": ("too_large.bin", b"x" * (25 * 1024 * 1024 + 1), "application/octet-stream")},
    )
    assert oversize_upload_res.status_code == 413, oversize_upload_res.text

    upload_res = client.post(
        f"/api/v1/permit-qc/{permit_id}/attachments",
        headers=headers,
        data={"module_key": "contractor", "file_kind": "attachment"},
        files={"file": ("permit_qc_sample.pdf", b"%PDF-1.4 permit qc test", "application/pdf")},
    )
    assert upload_res.status_code == 200, upload_res.text
    attachment_id = int((upload_res.json().get("data") or {}).get("id") or 0)
    assert attachment_id > 0

    attachments_res = client.get(
        f"/api/v1/permit-qc/{permit_id}/attachments?module_key=contractor",
        headers=headers,
    )
    assert attachments_res.status_code == 200, attachments_res.text
    attachments = attachments_res.json().get("data") or []
    assert any(int(item.get("id") or 0) == attachment_id for item in attachments)

    download_res = client.get(
        f"/api/v1/permit-qc/attachments/{attachment_id}/download?module_key=contractor",
        headers=headers,
    )
    assert download_res.status_code == 200, download_res.text
    assert b"permit qc test" in download_res.content

    timeline_res = client.get(
        f"/api/v1/permit-qc/{permit_id}/timeline?module_key=contractor",
        headers=headers,
    )
    assert timeline_res.status_code == 200, timeline_res.text
    event_types = {str(item.get("event_type") or "") for item in (timeline_res.json().get("data") or [])}
    assert "CREATE" in event_types
    assert "SUBMIT" in event_types
    assert "INSPECTION_REQUEST" in event_types
    assert "REVIEW_RETURN" in event_types
    assert "REVIEW_APPROVE" in event_types
    assert "ATTACHMENT_UPLOAD" in event_types

    delete_attachment_res = client.delete(
        f"/api/v1/permit-qc/{permit_id}/attachments?module_key=contractor&attachment_id={attachment_id}",
        headers=headers,
    )
    assert delete_attachment_res.status_code == 200, delete_attachment_res.text
    assert delete_attachment_res.json().get("ok") is True

    attachments_after_delete = client.get(
        f"/api/v1/permit-qc/{permit_id}/attachments?module_key=contractor",
        headers=headers,
    )
    assert attachments_after_delete.status_code == 200, attachments_after_delete.text
    assert all(
        int(item.get("id") or 0) != attachment_id
        for item in (attachments_after_delete.json().get("data") or [])
    )

    download_after_delete = client.get(
        f"/api/v1/permit-qc/attachments/{attachment_id}/download?module_key=contractor",
        headers=headers,
    )
    assert download_after_delete.status_code == 404

    timeline_after_delete = client.get(
        f"/api/v1/permit-qc/{permit_id}/timeline?module_key=contractor",
        headers=headers,
    )
    assert timeline_after_delete.status_code == 200, timeline_after_delete.text
    event_types_after_delete = {
        str(item.get("event_type") or "")
        for item in (timeline_after_delete.json().get("data") or [])
    }
    assert "ATTACHMENT_DELETE" in event_types_after_delete


def test_permit_qc_station_required_documents_gate_request_inspection_and_lock_after_approve() -> None:
    headers = _admin_headers()
    project_code, discipline_code, consultant_org_id = _seed_project_discipline_and_org()
    _ensure_permit_approval_route(headers, consultant_org_id=consultant_org_id, project_code=project_code)
    template_id, template_station_id, _ = _seed_template(
        headers,
        project_code=project_code,
        discipline_code=discipline_code,
        consultant_org_id=consultant_org_id,
    )
    doc_res = client.post(
        f"/api/v1/permit-qc/templates/{template_id}/station-documents/upsert",
        headers=headers,
        json={
            "station_id": template_station_id,
            "document_code": "VT",
            "document_label": "Welding VT report",
            "is_required": True,
            "is_active": True,
            "sort_order": 1,
        },
    )
    assert doc_res.status_code == 200, doc_res.text
    template_station = ((doc_res.json().get("data") or {}).get("stations") or [{}])[0]
    template_documents = template_station.get("required_documents") or template_station.get("documents") or []
    assert len(template_documents) == 1
    assert template_documents[0].get("document_code") == "VT"

    _assign_template(
        headers,
        template_id=template_id,
        project_code=project_code,
        discipline_code=discipline_code,
    )
    create_res = client.post(
        "/api/v1/permit-qc/create",
        headers=headers,
        json={
            "module_key": "contractor",
            "permit_no": f"{project_code}-DOC-{uuid.uuid4().hex[:6]}".upper(),
            "permit_date": "2026-02-28T00:00:00",
            "title": "Permit with required station document",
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
    station = ((submit_res.json().get("data") or {}).get("stations") or [{}])[0]
    station_id = int(station.get("id") or 0)
    check_id = int(((station.get("checks") or [{}])[0]).get("id") or 0)
    station_documents = station.get("required_documents") or []
    assert station_id > 0
    assert check_id > 0
    assert len(station_documents) == 1
    station_document_id = int(station_documents[0].get("id") or 0)
    assert station_document_id > 0
    assert station_documents[0].get("is_satisfied") is False

    contractor_qc_res = client.post(
        f"/api/v1/permit-qc/{permit_id}/contractor-qc",
        headers=headers,
        json={
            "station_id": station_id,
            "checks": [{"check_id": check_id, "value_bool": True, "note": "done"}],
        },
    )
    assert contractor_qc_res.status_code == 200, contractor_qc_res.text

    missing_document_request = client.post(
        f"/api/v1/permit-qc/{permit_id}/request-inspection",
        headers=headers,
        json={"station_id": station_id, "note": "ready but missing doc"},
    )
    assert missing_document_request.status_code == 409, missing_document_request.text
    assert "مدارک الزامی" in missing_document_request.text

    invalid_upload = client.post(
        f"/api/v1/permit-qc/{permit_id}/attachments",
        headers=headers,
        data={
            "module_key": "contractor",
            "file_kind": "qc_document",
            "station_id": str(station_id),
            "station_document_id": str(station_document_id + 100000000),
        },
        files={"file": ("wrong-vt.pdf", b"%PDF invalid station document", "application/pdf")},
    )
    assert invalid_upload.status_code == 400, invalid_upload.text

    upload_res = client.post(
        f"/api/v1/permit-qc/{permit_id}/attachments",
        headers=headers,
        data={
            "module_key": "contractor",
            "file_kind": "qc_document",
            "station_id": str(station_id),
            "station_document_id": str(station_document_id),
        },
        files={"file": ("vt-report.pdf", b"%PDF station document", "application/pdf")},
    )
    assert upload_res.status_code == 200, upload_res.text
    uploaded = upload_res.json().get("data") or {}
    attachment_id = int(uploaded.get("id") or 0)
    assert attachment_id > 0
    assert uploaded.get("scope") == "document-level"
    assert int(uploaded.get("station_id") or 0) == station_id
    assert int(uploaded.get("station_document_id") or 0) == station_document_id

    detail_res = client.get(f"/api/v1/permit-qc/{permit_id}?module_key=contractor", headers=headers)
    assert detail_res.status_code == 200, detail_res.text
    detail_doc = (((detail_res.json().get("data") or {}).get("stations") or [{}])[0].get("required_documents") or [{}])[0]
    assert detail_doc.get("attachment_count") == 1
    assert detail_doc.get("is_satisfied") is True

    request_res = client.post(
        f"/api/v1/permit-qc/{permit_id}/request-inspection",
        headers=headers,
        json={"station_id": station_id, "note": "ready with station document"},
    )
    assert request_res.status_code == 200, request_res.text
    assert (request_res.json().get("data") or {}).get("status_code") == "UNDER_REVIEW"

    approve_res = client.post(
        f"/api/v1/permit-qc/{permit_id}/review",
        headers=headers,
        json={
            "station_id": station_id,
            "action": "APPROVE",
            "checks": [{"check_id": check_id, "value_bool": True, "note": "ok"}],
        },
    )
    assert approve_res.status_code == 200, approve_res.text
    assert (((approve_res.json().get("data") or {}).get("stations") or [{}])[0]).get("status_code") == "APPROVED_LOCKED"

    locked_upload = client.post(
        f"/api/v1/permit-qc/{permit_id}/attachments",
        headers=headers,
        data={
            "module_key": "contractor",
            "file_kind": "qc_document",
            "station_id": str(station_id),
            "station_document_id": str(station_document_id),
        },
        files={"file": ("late-vt.pdf", b"%PDF late station document", "application/pdf")},
    )
    assert locked_upload.status_code == 409, locked_upload.text

    locked_delete = client.delete(
        f"/api/v1/permit-qc/{permit_id}/attachments?module_key=contractor&attachment_id={attachment_id}",
        headers=headers,
    )
    assert locked_delete.status_code == 409, locked_delete.text

    permit_level_upload = client.post(
        f"/api/v1/permit-qc/{permit_id}/attachments",
        headers=headers,
        data={"module_key": "contractor", "file_kind": "attachment"},
        files={"file": ("general-note.pdf", b"%PDF permit-level attachment", "application/pdf")},
    )
    assert permit_level_upload.status_code == 200, permit_level_upload.text
    assert (permit_level_upload.json().get("data") or {}).get("scope") == "permit-level"


def test_permit_qc_sync_station_documents_only_adds_to_open_stations() -> None:
    headers = _admin_headers()
    project_code, discipline_code, consultant_org_id = _seed_project_discipline_and_org()
    _ensure_permit_approval_route(headers, consultant_org_id=consultant_org_id, project_code=project_code)
    template_id, template_station_id, _ = _seed_template(
        headers,
        project_code=project_code,
        discipline_code=discipline_code,
        consultant_org_id=consultant_org_id,
    )
    _assign_template(
        headers,
        template_id=template_id,
        project_code=project_code,
        discipline_code=discipline_code,
    )

    create_res = client.post(
        "/api/v1/permit-qc/create",
        headers=headers,
        json={
            "module_key": "contractor",
            "permit_no": f"{project_code}-SYNC-{uuid.uuid4().hex[:6]}".upper(),
            "permit_date": "2026-03-01T00:00:00",
            "title": "Permit sync station documents",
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
    station = ((submit_res.json().get("data") or {}).get("stations") or [{}])[0]
    station_id = int(station.get("id") or 0)
    check_id = int(((station.get("checks") or [{}])[0]).get("id") or 0)
    assert station_id > 0
    assert check_id > 0
    assert station.get("required_documents") == []

    late_doc_res = client.post(
        f"/api/v1/permit-qc/templates/{template_id}/station-documents/upsert",
        headers=headers,
        json={
            "station_id": template_station_id,
            "document_code": "LATE_VT",
            "document_label": "Late VT report",
            "is_required": False,
            "is_active": True,
            "sort_order": 1,
        },
    )
    assert late_doc_res.status_code == 200, late_doc_res.text

    sync_res = client.post(
        f"/api/v1/permit-qc/{permit_id}/sync-station-documents?module_key=contractor",
        headers=headers,
    )
    assert sync_res.status_code == 200, sync_res.text
    sync_payload = sync_res.json()
    assert (sync_payload.get("sync") or {}).get("added_count") == 1
    synced_docs = (((sync_payload.get("data") or {}).get("stations") or [{}])[0].get("required_documents") or [])
    assert len(synced_docs) == 1
    assert synced_docs[0].get("document_code") == "LATE_VT"

    contractor_qc_res = client.post(
        f"/api/v1/permit-qc/{permit_id}/contractor-qc",
        headers=headers,
        json={
            "station_id": station_id,
            "checks": [{"check_id": check_id, "value_bool": True, "note": "done"}],
        },
    )
    assert contractor_qc_res.status_code == 200, contractor_qc_res.text

    request_res = client.post(
        f"/api/v1/permit-qc/{permit_id}/request-inspection",
        headers=headers,
        json={"station_id": station_id, "note": "ready"},
    )
    assert request_res.status_code == 200, request_res.text

    approve_res = client.post(
        f"/api/v1/permit-qc/{permit_id}/review",
        headers=headers,
        json={
            "station_id": station_id,
            "action": "APPROVE",
            "checks": [{"check_id": check_id, "value_bool": True, "note": "ok"}],
        },
    )
    assert approve_res.status_code == 200, approve_res.text
    assert (((approve_res.json().get("data") or {}).get("stations") or [{}])[0]).get("status_code") == "APPROVED_LOCKED"

    locked_doc_res = client.post(
        f"/api/v1/permit-qc/templates/{template_id}/station-documents/upsert",
        headers=headers,
        json={
            "station_id": template_station_id,
            "document_code": "LOCKED_RT",
            "document_label": "Locked RT report",
            "is_required": True,
            "is_active": True,
            "sort_order": 2,
        },
    )
    assert locked_doc_res.status_code == 200, locked_doc_res.text

    locked_sync_res = client.post(
        f"/api/v1/permit-qc/{permit_id}/sync-station-documents?module_key=contractor",
        headers=headers,
    )
    assert locked_sync_res.status_code == 200, locked_sync_res.text
    locked_sync = locked_sync_res.json()
    assert (locked_sync.get("sync") or {}).get("added_count") == 0
    assert (locked_sync.get("sync") or {}).get("locked_station_count") == 1
    locked_docs = (((locked_sync.get("data") or {}).get("stations") or [{}])[0].get("required_documents") or [])
    assert [item.get("document_code") for item in locked_docs] == ["LATE_VT"]


def test_permit_qc_sync_station_checks_only_adds_to_open_stations() -> None:
    headers = _admin_headers()
    project_code, discipline_code, consultant_org_id = _seed_project_discipline_and_org()
    _ensure_permit_approval_route(headers, consultant_org_id=consultant_org_id, project_code=project_code)
    template_id, template_station_id, _ = _seed_template(
        headers,
        project_code=project_code,
        discipline_code=discipline_code,
        consultant_org_id=consultant_org_id,
    )
    _assign_template(
        headers,
        template_id=template_id,
        project_code=project_code,
        discipline_code=discipline_code,
    )

    create_res = client.post(
        "/api/v1/permit-qc/create",
        headers=headers,
        json={
            "module_key": "contractor",
            "permit_no": f"{project_code}-CHK-SYNC-{uuid.uuid4().hex[:6]}".upper(),
            "permit_date": "2026-03-02T00:00:00",
            "title": "Permit sync station checks",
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
    station = ((submit_res.json().get("data") or {}).get("stations") or [{}])[0]
    station_id = int(station.get("id") or 0)
    original_check_id = int(((station.get("checks") or [{}])[0]).get("id") or 0)
    assert station_id > 0
    assert original_check_id > 0
    assert len(station.get("checks") or []) == 1

    late_check_res = client.post(
        f"/api/v1/permit-qc/templates/{template_id}/checks/upsert",
        headers=headers,
        json={
            "station_id": template_station_id,
            "check_code": "LATE_CHK",
            "check_label": "Late extra control",
            "check_type": "BOOLEAN",
            "is_required": False,
            "is_active": True,
            "sort_order": 2,
        },
    )
    assert late_check_res.status_code == 200, late_check_res.text

    sync_res = client.post(
        f"/api/v1/permit-qc/{permit_id}/sync-station-checks?module_key=contractor",
        headers=headers,
    )
    assert sync_res.status_code == 200, sync_res.text
    assert (sync_res.json().get("sync") or {}).get("added_count") == 1
    updated_stations = (sync_res.json().get("sync") or {}).get("updated_stations") or []
    assert len(updated_stations) == 1
    assert int(updated_stations[0].get("station_id") or 0) == station_id
    assert updated_stations[0].get("added_count") == 1
    synced_checks = (((sync_res.json().get("data") or {}).get("stations") or [{}])[0].get("checks") or [])
    assert [item.get("check_code") for item in synced_checks] == ["CHK_BOOL", "LATE_CHK"]

    contractor_qc_res = client.post(
        f"/api/v1/permit-qc/{permit_id}/contractor-qc",
        headers=headers,
        json={
            "station_id": station_id,
            "checks": [{"check_id": original_check_id, "value_bool": True, "note": "done"}],
        },
    )
    assert contractor_qc_res.status_code == 200, contractor_qc_res.text

    request_res = client.post(
        f"/api/v1/permit-qc/{permit_id}/request-inspection",
        headers=headers,
        json={"station_id": station_id, "note": "ready"},
    )
    assert request_res.status_code == 200, request_res.text

    approve_res = client.post(
        f"/api/v1/permit-qc/{permit_id}/review",
        headers=headers,
        json={
            "station_id": station_id,
            "action": "APPROVE",
            "checks": [{"check_id": original_check_id, "value_bool": True, "note": "ok"}],
        },
    )
    assert approve_res.status_code == 200, approve_res.text
    assert (((approve_res.json().get("data") or {}).get("stations") or [{}])[0]).get("status_code") == "APPROVED_LOCKED"

    locked_check_res = client.post(
        f"/api/v1/permit-qc/templates/{template_id}/checks/upsert",
        headers=headers,
        json={
            "station_id": template_station_id,
            "check_code": "LOCKED_CHK",
            "check_label": "Locked extra control",
            "check_type": "BOOLEAN",
            "is_required": True,
            "is_active": True,
            "sort_order": 3,
        },
    )
    assert locked_check_res.status_code == 200, locked_check_res.text

    locked_sync_res = client.post(
        f"/api/v1/permit-qc/{permit_id}/sync-station-checks?module_key=contractor",
        headers=headers,
    )
    assert locked_sync_res.status_code == 200, locked_sync_res.text
    assert (locked_sync_res.json().get("sync") or {}).get("added_count") == 0
    assert (locked_sync_res.json().get("sync") or {}).get("updated_stations") == []
    assert (locked_sync_res.json().get("sync") or {}).get("locked_station_count") == 1
    locked_checks = (((locked_sync_res.json().get("data") or {}).get("stations") or [{}])[0].get("checks") or [])
    assert [item.get("check_code") for item in locked_checks] == ["CHK_BOOL", "LATE_CHK"]

    timeline_res = client.get(f"/api/v1/permit-qc/{permit_id}/timeline?module_key=contractor", headers=headers)
    assert timeline_res.status_code == 200, timeline_res.text
    assert "STATION_CHECK_SYNC" in {
        str(item.get("event_type") or "")
        for item in (timeline_res.json().get("data") or [])
    }


def test_permit_qc_reject_requires_note_and_finalizes_permit() -> None:
    headers = _admin_headers()
    project_code, discipline_code, consultant_org_id = _seed_project_discipline_and_org()
    _ensure_permit_approval_route(headers, consultant_org_id=consultant_org_id, project_code=project_code)
    template_id, _, _ = _seed_template(
        headers,
        project_code=project_code,
        discipline_code=discipline_code,
        consultant_org_id=consultant_org_id,
    )
    _assign_template(
        headers,
        template_id=template_id,
        project_code=project_code,
        discipline_code=discipline_code,
    )

    create_res = client.post(
        "/api/v1/permit-qc/create",
        headers=headers,
        json={
            "module_key": "contractor",
            "permit_no": f"{project_code}-REJECT-{uuid.uuid4().hex[:6]}".upper(),
            "permit_date": "2026-02-28T00:00:00",
            "title": "Reject case",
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
    first_station = ((submit_res.json().get("data") or {}).get("stations") or [{}])[0]
    station_id = int(first_station.get("id") or 0)
    check_id = int(((first_station.get("checks") or [{}])[0]).get("id") or 0)
    assert station_id > 0
    assert check_id > 0

    contractor_qc_res = client.post(
        f"/api/v1/permit-qc/{permit_id}/contractor-qc",
        headers=headers,
        json={
            "station_id": station_id,
            "checks": [{"check_id": check_id, "value_bool": True}],
        },
    )
    assert contractor_qc_res.status_code == 200, contractor_qc_res.text
    request_res = client.post(
        f"/api/v1/permit-qc/{permit_id}/request-inspection",
        headers=headers,
        json={"station_id": station_id},
    )
    assert request_res.status_code == 200, request_res.text

    station_reject_res = client.post(
        f"/api/v1/permit-qc/{permit_id}/review",
        headers=headers,
        json={
            "station_id": station_id,
            "action": "REJECT",
            "checks": [{"check_id": check_id, "value_bool": False}],
        },
    )
    assert station_reject_res.status_code == 400, station_reject_res.text

    reject_without_note = client.post(
        f"/api/v1/permit-qc/{permit_id}/reject",
        headers=headers,
        json={},
    )
    assert reject_without_note.status_code == 400, reject_without_note.text

    reject_res = client.post(
        f"/api/v1/permit-qc/{permit_id}/reject",
        headers=headers,
        json={"note": "Rejected by consultant"},
    )
    assert reject_res.status_code == 200, reject_res.text
    data = reject_res.json().get("data") or {}
    assert data.get("status_code") == "REJECTED"
    stations = data.get("stations") or []
    assert (stations[0] or {}).get("status_code") != "REJECTED"


def test_permit_qc_cancel_in_draft() -> None:
    headers = _admin_headers()
    project_code, discipline_code, consultant_org_id = _seed_project_discipline_and_org()
    _ensure_permit_approval_route(headers, consultant_org_id=consultant_org_id, project_code=project_code)
    permit_no = f"{project_code}-CAN-{uuid.uuid4().hex[:6]}".upper()

    template_id, _, _ = _seed_template(
        headers,
        project_code=project_code,
        discipline_code=discipline_code,
        consultant_org_id=consultant_org_id,
    )
    _assign_template(
        headers,
        template_id=template_id,
        project_code=project_code,
        discipline_code=discipline_code,
    )

    create_res = client.post(
        "/api/v1/permit-qc/create",
        headers=headers,
        json={
            "module_key": "contractor",
            "permit_no": permit_no,
            "permit_date": "2026-02-28T00:00:00",
            "title": "Cancel case",
            "project_code": project_code,
            "discipline_code": discipline_code,
            "template_id": template_id,
            "consultant_org_id": consultant_org_id,
        },
    )
    assert create_res.status_code == 200, create_res.text
    permit_id = int((create_res.json().get("data") or {}).get("id") or 0)
    assert permit_id > 0

    cancel_res = client.post(
        f"/api/v1/permit-qc/{permit_id}/cancel?note=cancelled%20by%20test",
        headers=headers,
    )
    assert cancel_res.status_code == 200, cancel_res.text
    cancelled = cancel_res.json().get("data") or {}
    assert cancelled.get("status_code") == "CANCELLED"


def test_permit_qc_contractor_create_generates_number_and_rejects_consultant_module() -> None:
    headers = _admin_headers()
    project_code, discipline_code, consultant_org_id = _seed_project_discipline_and_org()
    _ensure_permit_approval_route(headers, consultant_org_id=consultant_org_id, project_code=project_code)

    consultant_module_res = client.post(
        "/api/v1/permit-qc/create",
        headers=headers,
        json={
            "module_key": "consultant",
            "title": "Consultant module create should fail",
            "project_code": project_code,
            "discipline_code": discipline_code,
            "consultant_org_id": consultant_org_id,
        },
    )
    assert consultant_module_res.status_code == 403, consultant_module_res.text

    create_res = client.post(
        "/api/v1/permit-qc/create",
        headers=headers,
        json={
            "module_key": "contractor",
            "title": "Auto numbered permit",
            "project_code": project_code,
            "discipline_code": discipline_code,
            "consultant_org_id": consultant_org_id,
        },
    )
    assert create_res.status_code == 200, create_res.text
    created = create_res.json().get("data") or {}
    assert str(created.get("permit_no") or "").startswith(f"{project_code}-PERMIT-")
    assert created.get("permit_date")
    assert created.get("approver_org_id") == consultant_org_id
