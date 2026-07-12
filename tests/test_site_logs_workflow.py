from __future__ import annotations

from datetime import datetime

from fastapi.testclient import TestClient

from app.main import app
from tests.site_logs_helpers import (
    admin_headers,
    create_scoped_user_and_login,
    ensure_project_discipline,
)


client = TestClient(app)


def _new_log_payload(project_code: str, discipline_code: str, organization_id: int) -> dict:
    return {
        "log_type": "DAILY",
        "project_code": project_code,
        "discipline_code": discipline_code,
        "organization_id": int(organization_id),
        "log_date": datetime.utcnow().strftime("%Y-%m-%dT00:00:00"),
        "weather": "CLEAR",
        "summary": "workflow test log",
        "manpower_rows": [{"role_code": "WORKER", "role_label": "Worker", "claimed_count": 3, "claimed_hours": 8, "sort_order": 0}],
        "equipment_rows": [],
        "activity_rows": [],
    }


def test_site_log_issue_rows_can_be_reviewed_by_consultant() -> None:
    admin = admin_headers(client)
    project_code, discipline_code = ensure_project_discipline(client, admin)

    contractor = create_scoped_user_and_login(
        client,
        admin,
        org_type="contractor",
        project_code=project_code,
        discipline_code=discipline_code,
        email_prefix="wf_issue_contractor",
        organization_role="manager",
    )
    consultant = create_scoped_user_and_login(
        client,
        admin,
        org_type="consultant",
        project_code=project_code,
        discipline_code=discipline_code,
        email_prefix="wf_issue_consultant",
        organization_role="manager",
    )

    contractor_headers = contractor["headers"]  # type: ignore[assignment]
    consultant_headers = consultant["headers"]  # type: ignore[assignment]
    payload = _new_log_payload(project_code, discipline_code, int(contractor.get("organization_id") or 0))
    payload["issue_rows"] = [
        {
            "issue_type": "MATERIAL",
            "description": "Material delivery is blocking slab work",
            "responsible_party": "Contractor",
            "due_date": datetime.utcnow().strftime("%Y-%m-%dT00:00:00"),
            "status": "OPEN",
            "note": "Contractor follow-up required",
            "sort_order": 0,
        }
    ]

    create_res = client.post("/api/v1/site-logs/create", json=payload, headers=contractor_headers)  # type: ignore[arg-type]
    assert create_res.status_code == 200, create_res.text
    log_id = int(create_res.json().get("data", {}).get("id") or 0)
    assert log_id > 0

    submit_res = client.post(f"/api/v1/site-logs/{log_id}/submit", json={"note": "submitted"}, headers=contractor_headers)  # type: ignore[arg-type]
    assert submit_res.status_code == 200, submit_res.text

    verify_res = client.post(
        f"/api/v1/site-logs/{log_id}/verify",
        json={
            "issue_rows": [
                {
                    "sort_order": 0,
                    "review_note": "Delivery date needs a recovery plan from contractor.",
                }
            ],
            "note": "issue reviewed",
        },
        headers=consultant_headers,  # type: ignore[arg-type]
    )
    assert verify_res.status_code == 200, verify_res.text
    data = verify_res.json().get("data", {})
    assert str(data.get("status_code")) == "VERIFIED"
    issue = (data.get("issue_rows") or [{}])[0]
    assert str(issue.get("review_note") or "").startswith("Delivery date")
    assert int(issue.get("reviewed_by_user_id") or 0) > 0


def test_consultant_can_save_review_draft_before_final_verify() -> None:
    admin = admin_headers(client)
    project_code, discipline_code = ensure_project_discipline(client, admin)

    contractor = create_scoped_user_and_login(
        client,
        admin,
        org_type="contractor",
        project_code=project_code,
        discipline_code=discipline_code,
        email_prefix="wf_review_draft_contractor",
        organization_role="manager",
    )
    consultant = create_scoped_user_and_login(
        client,
        admin,
        org_type="consultant",
        project_code=project_code,
        discipline_code=discipline_code,
        email_prefix="wf_review_draft_consultant",
        organization_role="manager",
    )

    contractor_headers = contractor["headers"]  # type: ignore[assignment]
    consultant_headers = consultant["headers"]  # type: ignore[assignment]
    payload = _new_log_payload(project_code, discipline_code, int(contractor.get("organization_id") or 0))

    create_res = client.post("/api/v1/site-logs/create", json=payload, headers=contractor_headers)  # type: ignore[arg-type]
    assert create_res.status_code == 200, create_res.text
    log_id = int(create_res.json().get("data", {}).get("id") or 0)
    assert log_id > 0

    draft_before_submit = client.post(
        f"/api/v1/site-logs/{log_id}/review-draft",
        json={"manpower_rows": [{"sort_order": 0, "verified_count": 2}]},
        headers=consultant_headers,  # type: ignore[arg-type]
    )
    assert draft_before_submit.status_code == 409, draft_before_submit.text

    submit_res = client.post(f"/api/v1/site-logs/{log_id}/submit", json={"note": "submitted"}, headers=contractor_headers)  # type: ignore[arg-type]
    assert submit_res.status_code == 200, submit_res.text

    contractor_draft_attempt = client.post(
        f"/api/v1/site-logs/{log_id}/review-draft",
        json={"manpower_rows": [{"sort_order": 0, "verified_count": 2}]},
        headers=contractor_headers,  # type: ignore[arg-type]
    )
    assert contractor_draft_attempt.status_code == 403, contractor_draft_attempt.text

    review_draft_res = client.post(
        f"/api/v1/site-logs/{log_id}/review-draft",
        json={
            "manpower_rows": [{"sort_order": 0, "verified_count": 2, "verified_hours": 7.5, "note": "checked partly"}],
            "note": "partial review saved",
        },
        headers=consultant_headers,  # type: ignore[arg-type]
    )
    assert review_draft_res.status_code == 200, review_draft_res.text
    draft_data = review_draft_res.json().get("data", {})
    assert str(draft_data.get("status_code")) == "SUBMITTED"
    assert str(draft_data.get("consultant_review_draft_note") or "") == "partial review saved"
    manpower = (draft_data.get("manpower_rows") or [{}])[0]
    assert int(manpower.get("verified_count") or 0) == 2
    assert float(manpower.get("verified_hours") or 0) == 7.5
    assert str(manpower.get("note") or "") == "checked partly"

    verify_res = client.post(
        f"/api/v1/site-logs/{log_id}/verify",
        json={"note": ""},
        headers=consultant_headers,  # type: ignore[arg-type]
    )
    assert verify_res.status_code == 200, verify_res.text
    verified_data = verify_res.json().get("data", {})
    assert str(verified_data.get("status_code")) == "VERIFIED"
    assert str(verified_data.get("consultant_review_note") or "") == "partial review saved"
    assert not str(verified_data.get("consultant_review_draft_note") or "")
    verified_manpower = (verified_data.get("manpower_rows") or [{}])[0]
    assert int(verified_manpower.get("verified_count") or 0) == 2

    comments_res = client.get(f"/api/v1/site-logs/{log_id}/comments", headers=consultant_headers)  # type: ignore[arg-type]
    assert comments_res.status_code == 200, comments_res.text
    verify_comments = [item for item in comments_res.json().get("data", []) if str(item.get("comment_text") or "") == "partial review saved"]
    assert verify_comments
    assert str(verify_comments[0].get("comment_type") or "") == "verify"


def test_site_logs_workflow_status_constraints_and_read_only_after_verify() -> None:
    admin = admin_headers(client)
    project_code, discipline_code = ensure_project_discipline(client, admin)

    contractor = create_scoped_user_and_login(
        client,
        admin,
        org_type="contractor",
        project_code=project_code,
        discipline_code=discipline_code,
        email_prefix="wf_contractor",
        organization_role="manager",
    )
    consultant = create_scoped_user_and_login(
        client,
        admin,
        org_type="consultant",
        project_code=project_code,
        discipline_code=discipline_code,
        email_prefix="wf_consultant",
        organization_role="manager",
    )

    contractor_headers = contractor["headers"]  # type: ignore[assignment]
    consultant_headers = consultant["headers"]  # type: ignore[assignment]

    create_non_draft = client.post(
        "/api/v1/site-logs/create",
        json={**_new_log_payload(project_code, discipline_code, int(contractor.get("organization_id") or 0)), "status_code": "SUBMITTED"},
        headers=contractor_headers,  # type: ignore[arg-type]
    )
    assert create_non_draft.status_code == 400, create_non_draft.text

    create_res = client.post(
        "/api/v1/site-logs/create",
        json=_new_log_payload(project_code, discipline_code, int(contractor.get("organization_id") or 0)),
        headers=contractor_headers,  # type: ignore[arg-type]
    )
    assert create_res.status_code == 200, create_res.text
    log_id = int(create_res.json().get("data", {}).get("id") or 0)
    assert log_id > 0

    contractor_verify_attempt = client.post(
        f"/api/v1/site-logs/{log_id}/verify",
        json={"manpower_rows": [{"sort_order": 0, "verified_count": 3}]},
        headers=contractor_headers,  # type: ignore[arg-type]
    )
    assert contractor_verify_attempt.status_code == 403, contractor_verify_attempt.text

    submit_res = client.post(f"/api/v1/site-logs/{log_id}/submit", json={"note": "submitted"}, headers=contractor_headers)  # type: ignore[arg-type]
    assert submit_res.status_code == 200, submit_res.text

    submit_again = client.post(f"/api/v1/site-logs/{log_id}/submit", json={"note": "again"}, headers=contractor_headers)  # type: ignore[arg-type]
    assert submit_again.status_code == 409, submit_again.text

    save_return_note = client.post(
        f"/api/v1/site-logs/{log_id}/review-draft",
        json={
            "manpower_rows": [{"sort_order": 0, "verified_count": 2, "verified_hours": 7.5}],
            "note": "revise manpower hours",
        },
        headers=consultant_headers,  # type: ignore[arg-type]
    )
    assert save_return_note.status_code == 200, save_return_note.text
    assert str(save_return_note.json().get("data", {}).get("consultant_review_draft_note") or "") == "revise manpower hours"

    return_res = client.post(
        f"/api/v1/site-logs/{log_id}/return",
        json={},
        headers=consultant_headers,  # type: ignore[arg-type]
    )
    assert return_res.status_code == 200, return_res.text
    returned_data = return_res.json().get("data", {})
    assert str(returned_data.get("status_code")) == "RETURNED"
    assert str(returned_data.get("consultant_review_note") or "") == "revise manpower hours"
    returned_manpower = (returned_data.get("manpower_rows") or [{}])[0]
    assert int(returned_manpower.get("verified_count") or 0) == 2
    assert float(returned_manpower.get("verified_hours") or 0) == 7.5

    comments_res = client.get(f"/api/v1/site-logs/{log_id}/comments", headers=consultant_headers)  # type: ignore[arg-type]
    assert comments_res.status_code == 200, comments_res.text
    assert any(str(item.get("comment_text") or "") == "revise manpower hours" for item in comments_res.json().get("data", []))

    changed_review_payload = {**returned_data, "summary": "contractor should not edit consultant values"}
    changed_review_payload["manpower_rows"] = [dict(returned_manpower, verified_count=3)]
    changed_review_update = client.put(
        f"/api/v1/site-logs/{log_id}",
        json=changed_review_payload,
        headers=contractor_headers,  # type: ignore[arg-type]
    )
    assert changed_review_update.status_code == 403, changed_review_update.text

    update_returned = client.put(
        f"/api/v1/site-logs/{log_id}",
        json={**returned_data, "summary": "updated after return"},
        headers=contractor_headers,  # type: ignore[arg-type]
    )
    assert update_returned.status_code == 200, update_returned.text
    updated_manpower = (update_returned.json().get("data", {}).get("manpower_rows") or [{}])[0]
    assert int(updated_manpower.get("verified_count") or 0) == 2
    assert float(updated_manpower.get("verified_hours") or 0) == 7.5

    resubmit = client.post(f"/api/v1/site-logs/{log_id}/submit", json={"note": "resubmitted"}, headers=contractor_headers)  # type: ignore[arg-type]
    assert resubmit.status_code == 200, resubmit.text
    assert str(resubmit.json().get("data", {}).get("status_code")) == "SUBMITTED"

    verify_res = client.post(
        f"/api/v1/site-logs/{log_id}/verify",
        json={"manpower_rows": [{"sort_order": 0, "verified_count": 2, "verified_hours": 7.5}], "note": "checked"},
        headers=consultant_headers,  # type: ignore[arg-type]
    )
    assert verify_res.status_code == 200, verify_res.text
    assert str(verify_res.json().get("data", {}).get("status_code")) == "VERIFIED"
    assert str(verify_res.json().get("data", {}).get("consultant_review_note") or "") == "checked"

    verified_comments_res = client.get(f"/api/v1/site-logs/{log_id}/comments", headers=consultant_headers)  # type: ignore[arg-type]
    assert verified_comments_res.status_code == 200, verified_comments_res.text
    assert any(str(item.get("comment_text") or "") == "checked" for item in verified_comments_res.json().get("data", []))

    consultant_comment_after_verify = client.post(
        f"/api/v1/site-logs/{log_id}/comments",
        json={"comment_text": "should fail"},
        headers=consultant_headers,  # type: ignore[arg-type]
    )
    assert consultant_comment_after_verify.status_code == 409, consultant_comment_after_verify.text

    contractor_attachment_after_verify = client.post(
        f"/api/v1/site-logs/{log_id}/attachments",
        data={"file_kind": "attachment", "section_code": "GENERAL"},
        files={"file": ("deny.txt", b"deny", "text/plain")},
        headers=contractor_headers,  # type: ignore[arg-type]
    )
    assert contractor_attachment_after_verify.status_code == 409, contractor_attachment_after_verify.text
