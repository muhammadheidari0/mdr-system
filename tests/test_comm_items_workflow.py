from __future__ import annotations

from datetime import datetime, timedelta
from uuid import uuid4

from fastapi.testclient import TestClient

from app.db.models import (
    OrganizationApprovalRoute,
    RoleCategoryDisciplineScope,
    RoleCategoryProjectScope,
    UserDisciplineScope,
    UserProjectScope,
)
from app.db.session import SessionLocal
from app.main import app
from app.services.permit_qc.approval_route_service import approval_route_candidates
from tests.auth_helpers import get_auth_headers
from tests.site_logs_helpers import create_scoped_user_and_login


client = TestClient(app)


def _admin_headers() -> dict[str, str]:
    return get_auth_headers(client)


def _ensure_context(headers: dict[str, str]) -> tuple[str, str, int]:
    projects = client.get("/api/v1/settings/projects", headers=headers).json().get("items", [])
    if not projects:
        code = f"WFP{uuid4().hex[:4].upper()}"
        res = client.post(
            "/api/v1/settings/projects/upsert",
            json={"code": code, "name_e": f"Project {code}", "is_active": True},
            headers=headers,
        )
        assert res.status_code == 200, res.text
        project_code = code
    else:
        project_code = str(projects[0].get("code") or projects[0].get("project_code") or "").strip().upper()

    disciplines = client.get("/api/v1/settings/disciplines", headers=headers).json().get("items", [])
    if not disciplines:
        code = f"WD{uuid4().hex[:3].upper()}"
        res = client.post(
            "/api/v1/settings/disciplines/upsert",
            json={"code": code, "name_e": f"Discipline {code}"},
            headers=headers,
        )
        assert res.status_code == 200, res.text
        discipline_code = code
    else:
        discipline_code = str(disciplines[0].get("code") or "").strip().upper()

    orgs = client.get("/api/v1/settings/organizations", headers=headers).json().get("items", [])
    if not orgs:
        code = f"WORG{uuid4().hex[:4].upper()}"
        res = client.post(
            "/api/v1/settings/organizations/upsert",
            json={"code": code, "name": f"Org {code}", "org_type": "contractor", "is_active": True},
            headers=headers,
        )
        assert res.status_code == 200, res.text
        org_id = int(res.json().get("id") or 0)
    else:
        org_id = int(orgs[0].get("id") or 0)

    assert project_code and discipline_code and org_id > 0
    return project_code, discipline_code, org_id


def _ensure_scoped_context(headers: dict[str, str]) -> tuple[str, str, int]:
    with SessionLocal() as db:
        scoped_project = (
            db.query(RoleCategoryProjectScope.project_code)
            .filter(RoleCategoryProjectScope.category == "consultant", RoleCategoryProjectScope.role == "user")
            .first()
        )
        scoped_discipline = (
            db.query(RoleCategoryDisciplineScope.discipline_code)
            .filter(RoleCategoryDisciplineScope.category == "consultant", RoleCategoryDisciplineScope.role == "user")
            .first()
        )

    project_code = str(scoped_project[0] if scoped_project else "").strip().upper()
    discipline_code = str(scoped_discipline[0] if scoped_discipline else "").strip().upper()
    if not project_code or not discipline_code:
        return _ensure_context(headers)

    project_res = client.post(
        "/api/v1/settings/projects/upsert",
        json={"code": project_code, "name_e": f"Project {project_code}", "is_active": True},
        headers=headers,
    )
    assert project_res.status_code == 200, project_res.text
    discipline_res = client.post(
        "/api/v1/settings/disciplines/upsert",
        json={"code": discipline_code, "name_e": f"Discipline {discipline_code}"},
        headers=headers,
    )
    assert discipline_res.status_code == 200, discipline_res.text

    _fallback_project, _fallback_discipline, org_id = _ensure_context(headers)
    return project_code, discipline_code, org_id


def _create_valid_rfi(headers: dict[str, str], project_code: str, discipline_code: str, org_id: int) -> int:
    payload = {
        "item_type": "RFI",
        "project_code": project_code,
        "discipline_code": discipline_code,
        "title": f"RFI wf {uuid4().hex[:6]}",
        "status_code": "DRAFT",
        "priority": "NORMAL",
        "response_due_date": (datetime.utcnow() + timedelta(days=3)).strftime("%Y-%m-%dT00:00:00"),
        "recipient_org_id": org_id,
        "rfi": {
            "question_text": "Please provide full technical clarification for this request item.",
        },
    }
    res = client.post("/api/v1/comm-items/create", json=payload, headers=headers)
    assert res.status_code == 200, res.text
    return int(res.json().get("data", {}).get("id") or 0)


def _ensure_comm_approval_route(contractor_org_id: int, approver_org_id: int, project_code: str | None = None) -> None:
    with SessionLocal() as db:
        row = (
            db.query(OrganizationApprovalRoute)
            .filter(
                OrganizationApprovalRoute.contractor_org_id == int(contractor_org_id),
                OrganizationApprovalRoute.approver_org_id == int(approver_org_id),
                OrganizationApprovalRoute.project_code == (str(project_code).strip().upper() if project_code else None),
                OrganizationApprovalRoute.organization_contract_id.is_(None),
            )
            .first()
        )
        if row is None:
            row = OrganizationApprovalRoute(
                contractor_org_id=int(contractor_org_id),
                approver_org_id=int(approver_org_id),
                project_code=str(project_code).strip().upper() if project_code else None,
                organization_contract_id=None,
                sort_order=0,
            )
            db.add(row)
        row.applies_to_comm_items = True
        row.is_active = True
        row.is_default = True
        db.commit()


def _create_unique_scoped_user(
    headers: dict[str, str],
    *,
    org_type: str,
    project_code: str,
    discipline_code: str,
    email_prefix: str,
    role: str = "user",
    organization_role: str = "user",
) -> dict:
    org_code = f"{email_prefix}_{uuid4().hex[:6]}".upper()
    org_res = client.post(
        "/api/v1/settings/organizations/upsert",
        json={"code": org_code, "name": f"{org_type.title()} {org_code}", "org_type": org_type, "is_active": True},
        headers=headers,
    )
    assert org_res.status_code == 200, org_res.text
    org_body = org_res.json()
    organization_id = int(org_body.get("id") or org_body.get("item", {}).get("id") or 0)
    assert organization_id > 0

    email = f"{email_prefix}_{uuid4().hex[:8]}@mdr.local"
    password = f"Pwd!{uuid4().hex[:10]}"
    user_res = client.post(
        "/api/v1/users/",
        json={
            "email": email,
            "password": password,
            "full_name": email_prefix.title(),
            "role": role,
            "organization_id": organization_id,
            "organization_role": organization_role,
            "is_active": True,
        },
        headers=headers,
    )
    assert user_res.status_code == 200, user_res.text
    user_id = int(user_res.json().get("id") or 0)
    assert user_id > 0

    with SessionLocal() as db:
        db.add(UserProjectScope(user_id=user_id, project_code=str(project_code).upper()))
        db.add(UserDisciplineScope(user_id=user_id, discipline_code=str(discipline_code).upper()))
        db.commit()

    login_res = client.post(
        "/api/v1/auth/login",
        data={"username": email, "password": password},
        headers={"content-type": "application/x-www-form-urlencoded"},
    )
    assert login_res.status_code == 200, login_res.text
    token = str(login_res.json().get("access_token") or "").strip()
    assert token
    return {
        "email": email,
        "user_id": user_id,
        "organization_id": organization_id,
        "headers": {"Authorization": f"Bearer {token}"},
    }


def _scoped_party_users(headers: dict[str, str], project_code: str, discipline_code: str) -> tuple[dict, dict]:
    suffix = uuid4().hex[:6]
    contractor = create_scoped_user_and_login(
        client,
        headers,
        org_type="contractor",
        project_code=project_code,
        discipline_code=discipline_code,
        email_prefix=f"ci_contractor_{suffix}",
        role="user",
        organization_role="user",
    )
    consultant = create_scoped_user_and_login(
        client,
        headers,
        org_type="consultant",
        project_code=project_code,
        discipline_code=discipline_code,
        email_prefix=f"ci_consultant_{suffix}",
        role="user",
        organization_role="user",
    )
    _ensure_comm_approval_route(contractor["organization_id"], consultant["organization_id"], project_code)
    return contractor, consultant


def test_rfi_submitted_without_question_text_rejected() -> None:
    headers = _admin_headers()
    project_code, discipline_code, org_id = _ensure_context(headers)

    payload = {
        "item_type": "RFI",
        "project_code": project_code,
        "discipline_code": discipline_code,
        "title": f"RFI invalid {uuid4().hex[:6]}",
        "status_code": "SUBMITTED",
        "priority": "NORMAL",
        "response_due_date": (datetime.utcnow() + timedelta(days=7)).strftime("%Y-%m-%dT00:00:00"),
        "recipient_org_id": org_id,
        "rfi": {
            "question_text": "",
        },
    }

    res = client.post("/api/v1/comm-items/create", json=payload, headers=headers)
    assert res.status_code == 400, res.text


def test_requester_cannot_create_rfi_with_response_fields() -> None:
    headers = _admin_headers()
    project_code, discipline_code, _org_id = _ensure_scoped_context(headers)
    contractor, consultant = _scoped_party_users(headers, project_code, discipline_code)

    payload = {
        "item_type": "RFI",
        "project_code": project_code,
        "discipline_code": discipline_code,
        "organization_id": contractor["organization_id"],
        "recipient_org_id": consultant["organization_id"],
        "title": f"RFI field guard {uuid4().hex[:6]}",
        "status_code": "DRAFT",
        "priority": "NORMAL",
        "rfi": {
            "question_text": "Please clarify the approved work sequence for this field guard case.",
            "answer_text": "Requester must not be able to prefill consultant answer.",
        },
    }

    res = client.post("/api/v1/comm-items/create", json=payload, headers=contractor["headers"])
    assert res.status_code == 403, res.text
    assert "rfi.answer_text" in res.text


def test_requester_cannot_update_ncr_response_or_approval_fields() -> None:
    headers = _admin_headers()
    project_code, discipline_code, _org_id = _ensure_scoped_context(headers)
    contractor, consultant = _scoped_party_users(headers, project_code, discipline_code)

    create_payload = {
        "item_type": "NCR",
        "project_code": project_code,
        "discipline_code": discipline_code,
        "organization_id": contractor["organization_id"],
        "recipient_org_id": consultant["organization_id"],
        "title": f"NCR field guard {uuid4().hex[:6]}",
        "status_code": "DRAFT",
        "priority": "NORMAL",
        "ncr": {
            "kind": "NCR",
            "severity": "MINOR",
            "nonconformance_text": "The installed work does not match the approved detail for this field guard case.",
            "containment_action": "Hold affected work area pending clarification.",
        },
    }
    create_res = client.post("/api/v1/comm-items/create", json=create_payload, headers=headers)
    assert create_res.status_code == 200, create_res.text
    item_id = int(create_res.json().get("data", {}).get("id") or 0)
    assert item_id > 0

    update_res = client.put(
        f"/api/v1/comm-items/{item_id}",
        json={
            "ncr": {
                "rectification_method": "Repair method should be entered by responder.",
                "verification_note": "Requester must not write approval note.",
            }
        },
        headers=contractor["headers"],
    )
    assert update_res.status_code == 403, update_res.text
    assert "ncr.rectification_method" in update_res.text
    assert "ncr.verification_note" in update_res.text


def test_recipient_can_answer_rfi_through_response_action() -> None:
    headers = _admin_headers()
    project_code, discipline_code, _org_id = _ensure_scoped_context(headers)
    contractor, consultant = _scoped_party_users(headers, project_code, discipline_code)

    payload = {
        "item_type": "RFI",
        "project_code": project_code,
        "discipline_code": discipline_code,
        "organization_id": contractor["organization_id"],
        "recipient_org_id": consultant["organization_id"],
        "title": f"RFI response path {uuid4().hex[:6]}",
        "status_code": "DRAFT",
        "priority": "NORMAL",
        "response_due_date": (datetime.utcnow() + timedelta(days=4)).strftime("%Y-%m-%dT00:00:00"),
        "rfi": {
            "question_text": "Please clarify the interface detail and provide consultant response through action.",
        },
    }
    create_res = client.post("/api/v1/comm-items/create", json=payload, headers=contractor["headers"])
    assert create_res.status_code == 200, create_res.text
    item_id = int(create_res.json().get("data", {}).get("id") or 0)
    assert item_id > 0

    submit_res = client.post(
        f"/api/v1/comm-items/{item_id}/transition",
        json={"to_status_code": "SUBMITTED"},
        headers=contractor["headers"],
    )
    assert submit_res.status_code == 200, submit_res.text

    response_text = "Consultant answer is recorded only through the response action."
    respond_res = client.post(
        f"/api/v1/comm-items/{item_id}/respond",
        json={"answer_text": response_text},
        headers=consultant["headers"],
    )
    assert respond_res.status_code == 200, respond_res.text
    data = respond_res.json().get("data", {})
    assert data.get("status_code") == "RESPONDED"
    assert data.get("rfi", {}).get("answer_text") == response_text


def test_response_attachment_upload_is_limited_to_recipient() -> None:
    headers = _admin_headers()
    project_code, discipline_code, _org_id = _ensure_scoped_context(headers)
    contractor, consultant = _scoped_party_users(headers, project_code, discipline_code)

    payload = {
        "item_type": "RFI",
        "project_code": project_code,
        "discipline_code": discipline_code,
        "organization_id": contractor["organization_id"],
        "recipient_org_id": consultant["organization_id"],
        "title": f"RFI response attachment guard {uuid4().hex[:6]}",
        "status_code": "DRAFT",
        "priority": "NORMAL",
        "response_due_date": (datetime.utcnow() + timedelta(days=4)).strftime("%Y-%m-%dT00:00:00"),
        "rfi": {
            "question_text": "Please clarify the attachment ownership rule for response files.",
        },
    }
    create_res = client.post("/api/v1/comm-items/create", json=payload, headers=contractor["headers"])
    assert create_res.status_code == 200, create_res.text
    item_id = int(create_res.json().get("data", {}).get("id") or 0)
    assert item_id > 0

    requester_reference_upload = client.post(
        f"/api/v1/comm-items/{item_id}/attachments",
        data={
            "file_kind": "attachment",
            "scope_code": "REFERENCE",
            "slot_code": "RFI_REFERENCE",
            "note": "question reference",
        },
        files={"file": ("reference.txt", b"request reference", "text/plain")},
        headers=contractor["headers"],
    )
    assert requester_reference_upload.status_code == 200, requester_reference_upload.text

    submit_res = client.post(
        f"/api/v1/comm-items/{item_id}/transition",
        json={"to_status_code": "SUBMITTED"},
        headers=contractor["headers"],
    )
    assert submit_res.status_code == 200, submit_res.text

    requester_late_reference_upload = client.post(
        f"/api/v1/comm-items/{item_id}/attachments",
        data={
            "file_kind": "attachment",
            "scope_code": "REFERENCE",
            "slot_code": "RFI_REFERENCE",
            "note": "late question reference",
        },
        files={"file": ("reference.txt", b"late request reference", "text/plain")},
        headers=contractor["headers"],
    )
    assert requester_late_reference_upload.status_code == 403, requester_late_reference_upload.text

    requester_response_upload = client.post(
        f"/api/v1/comm-items/{item_id}/attachments",
        data={
            "file_kind": "attachment",
            "scope_code": "RESPONSE",
            "slot_code": "RFI_RESPONSE",
            "note": "requester response attempt",
        },
        files={"file": ("response.txt", b"requester response", "text/plain")},
        headers=contractor["headers"],
    )
    assert requester_response_upload.status_code == 403, requester_response_upload.text
    assert "active turn" in requester_response_upload.text

    recipient_response_upload = client.post(
        f"/api/v1/comm-items/{item_id}/attachments",
        data={
            "file_kind": "attachment",
            "scope_code": "RESPONSE",
            "slot_code": "RFI_RESPONSE",
            "note": "consultant response file",
        },
        files={"file": ("response.txt", b"consultant response", "text/plain")},
        headers=consultant["headers"],
    )
    assert recipient_response_upload.status_code == 200, recipient_response_upload.text
    response_body = recipient_response_upload.json().get("data", {})
    assert response_body.get("scope_code") == "RESPONSE"
    assert response_body.get("slot_code") == "RFI_RESPONSE"


def test_returned_rfi_turn_controls_requester_and_responder_edits() -> None:
    headers = _admin_headers()
    project_code, discipline_code, _org_id = _ensure_scoped_context(headers)
    contractor, consultant = _scoped_party_users(headers, project_code, discipline_code)

    payload = {
        "item_type": "RFI",
        "project_code": project_code,
        "discipline_code": discipline_code,
        "organization_id": contractor["organization_id"],
        "recipient_org_id": consultant["organization_id"],
        "title": f"RFI returned turn {uuid4().hex[:6]}",
        "status_code": "DRAFT",
        "priority": "NORMAL",
        "response_due_date": (datetime.utcnow() + timedelta(days=4)).strftime("%Y-%m-%dT00:00:00"),
        "rfi": {
            "question_text": "Please clarify the returned turn ownership for requester and responder edits.",
        },
    }
    create_res = client.post("/api/v1/comm-items/create", json=payload, headers=contractor["headers"])
    assert create_res.status_code == 200, create_res.text
    item_id = int(create_res.json().get("data", {}).get("id") or 0)
    assert item_id > 0

    submit_res = client.post(
        f"/api/v1/comm-items/{item_id}/transition",
        json={"to_status_code": "SUBMITTED"},
        headers=contractor["headers"],
    )
    assert submit_res.status_code == 200, submit_res.text

    returned_to_requester = client.post(
        f"/api/v1/comm-items/{item_id}/transition",
        json={"to_status_code": "RETURNED", "note": "Clarify the question."},
        headers=consultant["headers"],
    )
    assert returned_to_requester.status_code == 200, returned_to_requester.text
    requester_context = returned_to_requester.json().get("data", {}).get("workflow_context", {})
    assert requester_context.get("active_party") == "requester"
    assert requester_context.get("request_form_editable") is False

    requester_update = client.put(
        f"/api/v1/comm-items/{item_id}",
        json={"rfi": {"question_text": "Updated requester clarification after consultant return."}},
        headers=contractor["headers"],
    )
    assert requester_update.status_code == 200, requester_update.text
    requester_context = requester_update.json().get("data", {}).get("workflow_context", {})
    assert requester_context.get("active_party") == "requester"
    assert requester_context.get("request_form_editable") is True
    assert requester_context.get("response_editable") is False

    responder_too_early = client.post(
        f"/api/v1/comm-items/{item_id}/respond",
        json={"answer_text": "Responder cannot answer until requester resubmits."},
        headers=consultant["headers"],
    )
    assert responder_too_early.status_code == 409, responder_too_early.text

    resubmit_res = client.post(
        f"/api/v1/comm-items/{item_id}/transition",
        json={"to_status_code": "SUBMITTED"},
        headers=contractor["headers"],
    )
    assert resubmit_res.status_code == 200, resubmit_res.text
    responder_context = resubmit_res.json().get("data", {}).get("workflow_context", {})
    assert responder_context.get("active_party") == "responder"

    first_response = client.post(
        f"/api/v1/comm-items/{item_id}/respond",
        json={"answer_text": "Initial consultant answer that may need revision."},
        headers=consultant["headers"],
    )
    assert first_response.status_code == 200, first_response.text

    requester_update_after_response = client.put(
        f"/api/v1/comm-items/{item_id}",
        json={"rfi": {"question_text": "Requester must not edit the question after response."}},
        headers=contractor["headers"],
    )
    assert requester_update_after_response.status_code == 409, requester_update_after_response.text

    returned_to_responder = client.post(
        f"/api/v1/comm-items/{item_id}/transition",
        json={"to_status_code": "RETURNED", "note": "Please revise the answer."},
        headers=contractor["headers"],
    )
    assert returned_to_responder.status_code == 200, returned_to_responder.text
    response_context = returned_to_responder.json().get("data", {}).get("workflow_context", {})
    assert response_context.get("active_party") == "responder"
    assert response_context.get("response_editable") is False

    requester_update_during_response_return = client.put(
        f"/api/v1/comm-items/{item_id}",
        json={"rfi": {"question_text": "Requester must not edit during responder return."}},
        headers=contractor["headers"],
    )
    assert requester_update_during_response_return.status_code == 409, requester_update_during_response_return.text

    revised_response = client.post(
        f"/api/v1/comm-items/{item_id}/respond",
        json={"answer_text": "Revised consultant answer after requester return."},
        headers=consultant["headers"],
    )
    assert revised_response.status_code == 200, revised_response.text
    revised_data = revised_response.json().get("data", {})
    assert revised_data.get("status_code") == "RESPONDED"
    assert revised_data.get("rfi", {}).get("answer_text") == "Revised consultant answer after requester return."


def test_ncr_response_return_allows_responder_revision() -> None:
    headers = _admin_headers()
    project_code, discipline_code, _org_id = _ensure_scoped_context(headers)
    contractor, consultant = _scoped_party_users(headers, project_code, discipline_code)

    payload = {
        "item_type": "NCR",
        "project_code": project_code,
        "discipline_code": discipline_code,
        "organization_id": contractor["organization_id"],
        "recipient_org_id": consultant["organization_id"],
        "title": f"NCR response revision {uuid4().hex[:6]}",
        "status_code": "DRAFT",
        "priority": "NORMAL",
        "ncr": {
            "kind": "NCR",
            "severity": "MINOR",
            "nonconformance_text": "Installed work requires a formal NCR response revision path test.",
            "containment_action": "Hold the affected work area.",
        },
    }
    create_res = client.post("/api/v1/comm-items/create", json=payload, headers=contractor["headers"])
    assert create_res.status_code == 200, create_res.text
    item_id = int(create_res.json().get("data", {}).get("id") or 0)
    assert item_id > 0

    submit_res = client.post(
        f"/api/v1/comm-items/{item_id}/transition",
        json={"to_status_code": "SUBMITTED"},
        headers=contractor["headers"],
    )
    assert submit_res.status_code == 200, submit_res.text

    first_response = client.post(
        f"/api/v1/comm-items/{item_id}/respond",
        json={
            "rectification_method": "Repair affected work with approved procedure.",
            "root_cause": "Incorrect installation sequence.",
            "corrective_action": "Rework and inspect the affected area.",
            "preventive_action": "Brief the installation crew before restart.",
        },
        headers=consultant["headers"],
    )
    assert first_response.status_code == 200, first_response.text

    returned_to_responder = client.post(
        f"/api/v1/comm-items/{item_id}/transition",
        json={"to_status_code": "RETURNED", "note": "Revise the corrective action detail."},
        headers=contractor["headers"],
    )
    assert returned_to_responder.status_code == 200, returned_to_responder.text
    contractor_context = returned_to_responder.json().get("data", {}).get("workflow_context", {})
    assert contractor_context.get("active_party") == "responder"
    assert contractor_context.get("response_editable") is False

    revised_response = client.post(
        f"/api/v1/comm-items/{item_id}/respond",
        json={
            "rectification_method": "Revised repair method with witness inspection.",
            "root_cause": "Incorrect installation sequence and missing supervision hold point.",
            "corrective_action": "Rework, inspect, and submit evidence package.",
            "preventive_action": "Add supervisor hold point to future installations.",
        },
        headers=consultant["headers"],
    )
    assert revised_response.status_code == 200, revised_response.text
    data = revised_response.json().get("data", {})
    assert data.get("status_code") == "RESPONDED"
    assert data.get("ncr", {}).get("rectification_method") == "Revised repair method with witness inspection."
    assert data.get("ncr", {}).get("corrective_action") == "Rework, inspect, and submit evidence package."


def test_submit_uses_routed_rfi_recipient_and_keeps_audience() -> None:
    headers = _admin_headers()
    project_code, discipline_code, _org_id = _ensure_scoped_context(headers)
    contractor, consultant = _scoped_party_users(headers, project_code, discipline_code)
    audience = _create_unique_scoped_user(
        headers,
        org_type="consultant",
        project_code=project_code,
        discipline_code=discipline_code,
        email_prefix=f"ci_audience_{uuid4().hex[:6]}",
    )

    payload = {
        "item_type": "RFI",
        "project_code": project_code,
        "discipline_code": discipline_code,
        "organization_id": contractor["organization_id"],
        "audience_org_id": audience["organization_id"],
        "title": f"RFI audience route {uuid4().hex[:6]}",
        "status_code": "DRAFT",
        "priority": "NORMAL",
        "response_due_date": (datetime.utcnow() + timedelta(days=4)).strftime("%Y-%m-%dT00:00:00"),
        "rfi": {
            "question_text": "Please clarify the audience organization input while routing through the configured approver.",
        },
    }
    create_res = client.post("/api/v1/comm-items/create", json=payload, headers=contractor["headers"])
    assert create_res.status_code == 200, create_res.text
    item_id = int(create_res.json().get("data", {}).get("id") or 0)
    assert item_id > 0

    submit_res = client.post(
        f"/api/v1/comm-items/{item_id}/transition",
        json={"to_status_code": "SUBMITTED"},
        headers=contractor["headers"],
    )
    assert submit_res.status_code == 200, submit_res.text
    data = submit_res.json().get("data", {})
    assert data.get("recipient_org_id") == consultant["organization_id"]
    assert data.get("audience_org_id") == audience["organization_id"]

    audience_get = client.get(f"/api/v1/comm-items/{item_id}", headers=audience["headers"])
    assert audience_get.status_code == 403, audience_get.text
    audience_list = client.get(
        f"/api/v1/comm-items/list?project_code={project_code}&discipline_code={discipline_code}&limit=100",
        headers=audience["headers"],
    )
    assert audience_list.status_code == 200, audience_list.text
    assert all(int(row.get("id") or 0) != item_id for row in audience_list.json().get("data", []))


def test_requester_cannot_select_unrouted_rfi_recipient() -> None:
    headers = _admin_headers()
    project_code, discipline_code, _org_id = _ensure_scoped_context(headers)
    contractor, _consultant = _scoped_party_users(headers, project_code, discipline_code)
    unrouted = _create_unique_scoped_user(
        headers,
        org_type="consultant",
        project_code=project_code,
        discipline_code=discipline_code,
        email_prefix=f"ci_unrouted_{uuid4().hex[:6]}",
    )

    payload = {
        "item_type": "RFI",
        "project_code": project_code,
        "discipline_code": discipline_code,
        "organization_id": contractor["organization_id"],
        "recipient_org_id": unrouted["organization_id"],
        "title": f"RFI unrouted {uuid4().hex[:6]}",
        "status_code": "DRAFT",
        "priority": "NORMAL",
        "response_due_date": (datetime.utcnow() + timedelta(days=4)).strftime("%Y-%m-%dT00:00:00"),
        "rfi": {
            "question_text": "Please clarify why this unrouted recipient should be rejected by workflow.",
        },
    }
    create_res = client.post("/api/v1/comm-items/create", json=payload, headers=contractor["headers"])
    assert create_res.status_code == 403, create_res.text


def test_catalog_exposes_only_rfi_ncr_approval_routes() -> None:
    headers = _admin_headers()
    project_code, discipline_code, _org_id = _ensure_scoped_context(headers)
    contractor = _create_unique_scoped_user(
        headers,
        org_type="contractor",
        project_code=project_code,
        discipline_code=discipline_code,
        email_prefix=f"ci_catalog_contractor_{uuid4().hex[:6]}",
        role="admin",
        organization_role="user",
    )
    consultant = _create_unique_scoped_user(
        headers,
        org_type="consultant",
        project_code=project_code,
        discipline_code=discipline_code,
        email_prefix=f"ci_catalog_consultant_{uuid4().hex[:6]}",
    )
    _ensure_comm_approval_route(contractor["organization_id"], consultant["organization_id"], project_code)
    permit_only = _create_unique_scoped_user(
        headers,
        org_type="consultant",
        project_code=project_code,
        discipline_code=discipline_code,
        email_prefix=f"ci_permit_only_{uuid4().hex[:6]}",
    )
    with SessionLocal() as db:
        db.add(
            OrganizationApprovalRoute(
                contractor_org_id=int(contractor["organization_id"]),
                approver_org_id=int(permit_only["organization_id"]),
                project_code=project_code,
                organization_contract_id=None,
                applies_to_permit_qc=True,
                applies_to_site_log=False,
                applies_to_comm_items=False,
                is_default=False,
                is_active=True,
                sort_order=5,
            )
        )
        db.commit()

    with SessionLocal() as db:
        approver_ids = {
            int(row.approver_org_id or 0)
            for row in approval_route_candidates(
                db,
                contractor_org_id=int(contractor["organization_id"]),
                project_code=project_code,
                organization_contract_id=None,
                permit_only=False,
                comm_items_only=True,
            )
        }
    assert consultant["organization_id"] in approver_ids
    assert permit_only["organization_id"] not in approver_ids

    catalog_res = client.get(
        f"/api/v1/comm-items/catalog?organization_id={contractor['organization_id']}&project_code={project_code}",
        headers=headers,
    )
    assert catalog_res.status_code == 200, catalog_res.text
    catalog = catalog_res.json()
    catalog_approver_ids = {
        int(row.get("organization_id") or row.get("approver_org_id") or 0)
        for row in catalog.get("approver_organizations", [])
    }
    context = catalog.get("approval_routes_context", {})
    assert context.get("organization_id") == contractor["organization_id"]
    assert context.get("project_code") == project_code
    assert consultant["organization_id"] in catalog_approver_ids
    assert permit_only["organization_id"] not in catalog_approver_ids


def test_submit_without_rfi_ncr_route_is_rejected_with_clear_message() -> None:
    headers = _admin_headers()
    project_code, discipline_code, _org_id = _ensure_scoped_context(headers)
    contractor = _create_unique_scoped_user(
        headers,
        org_type="contractor",
        project_code=project_code,
        discipline_code=discipline_code,
        email_prefix=f"ci_no_route_{uuid4().hex[:6]}",
    )

    payload = {
        "item_type": "RFI",
        "project_code": project_code,
        "discipline_code": discipline_code,
        "organization_id": contractor["organization_id"],
        "title": f"RFI no route {uuid4().hex[:6]}",
        "status_code": "DRAFT",
        "priority": "NORMAL",
        "response_due_date": (datetime.utcnow() + timedelta(days=4)).strftime("%Y-%m-%dT00:00:00"),
        "rfi": {
            "question_text": "Please clarify the no route behavior for this workflow submit case.",
        },
    }
    create_res = client.post("/api/v1/comm-items/create", json=payload, headers=contractor["headers"])
    assert create_res.status_code == 200, create_res.text
    item_id = int(create_res.json().get("data", {}).get("id") or 0)
    assert item_id > 0

    submit_res = client.post(
        f"/api/v1/comm-items/{item_id}/transition",
        json={"to_status_code": "SUBMITTED"},
        headers=contractor["headers"],
    )
    assert submit_res.status_code == 400, submit_res.text
    assert "No RFI/NCR approval route is defined" in submit_res.text


def test_rfi_answer_without_answer_text_rejected() -> None:
    headers = _admin_headers()
    project_code, discipline_code, org_id = _ensure_context(headers)

    item_id = _create_valid_rfi(headers, project_code, discipline_code, org_id)
    trans = client.post(
        f"/api/v1/comm-items/{item_id}/transition",
        json={"to_status_code": "SUBMITTED"},
        headers=headers,
    )
    assert trans.status_code == 200, trans.text

    answered = client.post(
        f"/api/v1/comm-items/{item_id}/transition",
        json={"to_status_code": "RESPONDED"},
        headers=headers,
    )
    assert answered.status_code == 400, answered.text


def test_ncr_responded_without_rectification_method_rejected() -> None:
    headers = _admin_headers()
    project_code, discipline_code, org_id = _ensure_context(headers)

    payload = {
        "item_type": "NCR",
        "project_code": project_code,
        "discipline_code": discipline_code,
        "title": f"NCR wf {uuid4().hex[:6]}",
        "status_code": "DRAFT",
        "recipient_org_id": org_id,
        "ncr": {
            "kind": "NCR",
            "severity": "MAJOR",
            "nonconformance_text": "Nonconformance details are documented with enough text for validation.",
        },
    }
    create_res = client.post("/api/v1/comm-items/create", json=payload, headers=headers)
    assert create_res.status_code == 200, create_res.text
    item_id = int(create_res.json().get("data", {}).get("id") or 0)

    trans = client.post(
        f"/api/v1/comm-items/{item_id}/transition",
        json={"to_status_code": "SUBMITTED"},
        headers=headers,
    )
    assert trans.status_code == 200, trans.text

    responded = client.post(
        f"/api/v1/comm-items/{item_id}/transition",
        json={"to_status_code": "RESPONDED"},
        headers=headers,
    )
    assert responded.status_code == 400, responded.text


def test_tech_submittal_without_document_no_revision_rejected() -> None:
    headers = _admin_headers()
    project_code, discipline_code, org_id = _ensure_context(headers)

    payload = {
        "item_type": "TECH",
        "project_code": project_code,
        "discipline_code": discipline_code,
        "title": f"TECH invalid {uuid4().hex[:6]}",
        "status_code": "SUBMITTED",
        "response_due_date": (datetime.utcnow() + timedelta(days=5)).strftime("%Y-%m-%dT00:00:00"),
        "recipient_org_id": org_id,
        "tech": {
            "tech_subtype_code": "SUBMITTAL",
        },
    }

    res = client.post("/api/v1/comm-items/create", json=payload, headers=headers)
    assert res.status_code == 400, res.text


def test_tech_report_submitted_without_recipient_or_due_rejected() -> None:
    headers = _admin_headers()
    project_code, discipline_code, _org_id = _ensure_context(headers)

    payload = {
        "item_type": "TECH",
        "project_code": project_code,
        "discipline_code": discipline_code,
        "title": f"TECH report invalid {uuid4().hex[:6]}",
        "status_code": "SUBMITTED",
        "tech": {
            "tech_subtype_code": "DAILY_REPORT",
        },
    }

    res = client.post("/api/v1/comm-items/create", json=payload, headers=headers)
    assert res.status_code == 400, res.text
