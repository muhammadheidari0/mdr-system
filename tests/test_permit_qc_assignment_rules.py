from __future__ import annotations

import uuid

from fastapi.testclient import TestClient

from app.core.security import get_password_hash
from app.db.models import (
    Discipline,
    Organization,
    OrganizationApprovalRoute,
    OrganizationContract,
    Package,
    PermitQcTemplate,
    Project,
    SiteLogActivityCatalog,
    User,
)
from app.db.session import SessionLocal
from app.main import app
from app.services.permit_qc.assignment_service import legacy_template_allows_scope
from tests.auth_helpers import get_auth_headers


client = TestClient(app)


def _admin_headers() -> dict[str, str]:
    return get_auth_headers(client)


def _token_headers(email: str, password: str) -> dict[str, str]:
    response = client.post(
        "/api/v1/auth/login",
        data={"username": email, "password": password},
        headers={"content-type": "application/x-www-form-urlencoded"},
    )
    assert response.status_code == 200, response.text
    token = str((response.json() or {}).get("access_token") or "").strip()
    assert token
    return {"Authorization": f"Bearer {token}"}


def _seed_project_discipline() -> tuple[str, str]:
    with SessionLocal() as db:
        while True:
            project_code = f"PA{uuid.uuid4().hex[:10]}".upper()
            if not db.query(Project.code).filter(Project.code == project_code).first():
                break
        while True:
            discipline_code = f"DA{uuid.uuid4().hex[:10]}".upper()
            if not db.query(Discipline.code).filter(Discipline.code == discipline_code).first():
                break
        db.add(Project(code=project_code, name_e=project_code, name_p=project_code, is_active=True))
        db.add(Discipline(code=discipline_code, name_e=discipline_code, name_p=discipline_code))
        db.commit()
    return project_code, discipline_code


def _seed_org_user_contract(*, org_type: str, role: str = "user") -> tuple[int, int | None, str, str]:
    key = uuid.uuid4().hex[:8]
    org_code = f"{org_type[:3].upper()}_{key}".upper()
    email = f"permit_assign_{org_type}_{key}@mdr.local"
    password = f"Pass!{key}123"
    with SessionLocal() as db:
        org = Organization(code=org_code, name=f"{org_type.title()} {key}", org_type=org_type, is_active=True)
        db.add(org)
        db.flush()
        contract_id = None
        if org_type == "contractor":
            contract = OrganizationContract(
                organization_id=int(org.id),
                contract_number=f"CNT-{key}",
                subject=f"Contract {key}",
                sort_order=1,
            )
            db.add(contract)
            db.flush()
            contract_id = int(contract.id)
        db.add(
            User(
                email=email,
                hashed_password=get_password_hash(password),
                full_name=f"{org_type.title()} User {key}",
                role=role,
                organization_id=int(org.id),
                organization_role=role,
                is_active=True,
            )
        )
        db.commit()
        return int(org.id), contract_id, email, password


def _current_user_org_id(headers: dict[str, str]) -> int:
    res = client.get("/api/v1/auth/me", headers=headers)
    assert res.status_code == 200, res.text
    return int(res.json().get("organization_id") or 0)


def _ensure_permit_approval_route(
    *,
    contractor_org_id: int,
    consultant_org_id: int,
    project_code: str,
) -> None:
    with SessionLocal() as db:
        row = (
            db.query(OrganizationApprovalRoute)
            .filter(
                OrganizationApprovalRoute.contractor_org_id == int(contractor_org_id),
                OrganizationApprovalRoute.approver_org_id == int(consultant_org_id),
                OrganizationApprovalRoute.project_code == str(project_code).upper(),
                OrganizationApprovalRoute.organization_contract_id.is_(None),
            )
            .first()
        )
        if row is None:
            row = OrganizationApprovalRoute(
                contractor_org_id=int(contractor_org_id),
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


def _create_template(
    headers: dict[str, str],
    *,
    project_code: str,
    discipline_code: str,
    consultant_org_id: int,
    name: str,
    station_count: int = 1,
    topic_code: str | None = None,
    create_default_assignment: bool = False,
) -> int:
    code = f"TPL_{uuid.uuid4().hex[:6]}".upper()
    template_res = client.post(
        "/api/v1/permit-qc/templates/upsert",
        headers=headers,
        json={
            "code": code,
            "name": name,
            "project_code": project_code,
            "discipline_code": discipline_code,
            "topic_code": topic_code,
            "is_active": True,
            "is_default": True,
        },
    )
    assert template_res.status_code == 200, template_res.text
    template_id = int((template_res.json().get("data") or {}).get("id") or 0)
    assert template_id > 0

    control_res = client.post(
        "/api/v1/permit-qc/control-items/upsert",
        headers=headers,
        json={
            "code": f"CTRL_{uuid.uuid4().hex[:6]}".upper(),
            "label": f"Control for {name}",
            "topic_code": topic_code,
            "check_type": "BOOLEAN",
            "is_required": True,
            "is_active": True,
            "sort_order": 1,
        },
    )
    assert control_res.status_code == 200, control_res.text
    control_id = int((control_res.json().get("data") or {}).get("id") or 0)
    assert control_id > 0

    for index in range(1, station_count + 1):
        station_res = client.post(
            f"/api/v1/permit-qc/templates/{template_id}/stations/upsert",
            headers=headers,
            json={
                "station_key": f"S{index}",
                "station_label": f"{name} Station {index}",
                "topic_code": topic_code,
                "organization_id": consultant_org_id,
                "is_required": True,
                "is_active": True,
                "sort_order": index,
            },
        )
        assert station_res.status_code == 200, station_res.text
        station_rows = (station_res.json().get("data") or {}).get("stations") or []
        station_id = int(station_rows[index - 1].get("id") or 0)
        assert station_id > 0

        check_res = client.post(
            f"/api/v1/permit-qc/templates/{template_id}/checks/upsert",
            headers=headers,
            json={
                "station_id": station_id,
                "control_item_id": control_id,
                "is_required": True,
                "is_active": True,
                "sort_order": 1,
            },
        )
        assert check_res.status_code == 200, check_res.text

    if create_default_assignment:
        assignment_res = client.post(
            "/api/v1/permit-qc/template-assignments/upsert",
            headers=headers,
            json={
                "template_id": template_id,
                "project_code": project_code,
                "discipline_code": discipline_code,
                "topic_code": topic_code,
                "priority": 100,
                "is_active": True,
            },
        )
        assert assignment_res.status_code == 200, assignment_res.text

    return template_id


def _create_topic(headers: dict[str, str], code: str | None = None) -> str:
    topic_code = (code or f"TOPIC_{uuid.uuid4().hex[:6]}").upper()
    res = client.post(
        "/api/v1/permit-qc/topics/upsert",
        headers=headers,
        json={
            "code": topic_code,
            "label": f"Topic {topic_code}",
            "description": f"Description {topic_code}",
            "sort_order": 5,
            "is_active": True,
        },
    )
    assert res.status_code == 200, res.text
    data = res.json().get("data") or {}
    assert data.get("code") == topic_code
    return topic_code


def _upsert_assignment(headers: dict[str, str], **payload) -> int:
    res = client.post("/api/v1/permit-qc/template-assignments/upsert", headers=headers, json=payload)
    assert res.status_code == 200, res.text
    return int((res.json().get("data") or {}).get("id") or 0)


def test_permit_qc_contractor_scope_option_create_derives_hidden_scope() -> None:
    admin_headers = _admin_headers()
    project_code, discipline_code = _seed_project_discipline()
    topic_code = _create_topic(admin_headers)
    contractor_org_id, contract_id, contractor_email, contractor_password = _seed_org_user_contract(org_type="contractor")
    consultant_org_id, _, _, _ = _seed_org_user_contract(org_type="consultant")
    assert contract_id

    template_id = _create_template(
        admin_headers,
        project_code=project_code,
        discipline_code=discipline_code,
        consultant_org_id=consultant_org_id,
        name="Scope Option Template",
        topic_code=topic_code,
    )
    assignment_id = _upsert_assignment(
        admin_headers,
        template_id=template_id,
        project_code=project_code,
        discipline_code=discipline_code,
        topic_code=topic_code,
        work_package="WP-SCOPE",
        contractor_org_id=contractor_org_id,
        organization_contract_id=contract_id,
        priority=100000,
        is_active=True,
    )
    _ensure_permit_approval_route(
        contractor_org_id=contractor_org_id,
        consultant_org_id=consultant_org_id,
        project_code=project_code,
    )

    contractor_headers = _token_headers(contractor_email, contractor_password)
    catalog_res = client.get(
        "/api/v1/permit-qc/catalog",
        headers=contractor_headers,
        params={"module_key": "contractor", "topic_code": topic_code},
    )
    assert catalog_res.status_code == 200, catalog_res.text
    options = catalog_res.json().get("permit_scope_options") or []
    option = next((row for row in options if int(row.get("template_assignment_id") or 0) == assignment_id), None)
    assert option is not None
    assert int(option.get("template_id") or 0) == template_id
    assert option.get("work_package") == "WP-SCOPE"

    create_res = client.post(
        "/api/v1/permit-qc/create",
        headers=contractor_headers,
        json={
            "module_key": "contractor",
            "template_assignment_id": assignment_id,
            "consultant_org_id": consultant_org_id,
        },
    )
    assert create_res.status_code == 200, create_res.text
    created = create_res.json().get("data") or {}
    assert int(created.get("template_id") or 0) == template_id
    assert int(created.get("template_assignment_id") or 0) == assignment_id
    assert created.get("project_code") == project_code
    assert created.get("discipline_code") == discipline_code
    assert created.get("topic_code") == topic_code
    assert created.get("work_package") == "WP-SCOPE"
    assert created.get("title") == "Scope Option Template"
    assert int(created.get("organization_contract_id") or 0) == contract_id


def test_permit_qc_general_project_assignment_uses_work_project_only_for_packages() -> None:
    admin_headers = _admin_headers()
    project_a, discipline_code = _seed_project_discipline()
    project_b, _ = _seed_project_discipline()
    contractor_org_id, contract_id, contractor_email, contractor_password = _seed_org_user_contract(org_type="contractor")
    consultant_org_id, _, _, _ = _seed_org_user_contract(org_type="consultant")
    assert contract_id

    template_id = _create_template(
        admin_headers,
        project_code=project_a,
        discipline_code=discipline_code,
        consultant_org_id=consultant_org_id,
        name="General Project Assignment Template",
    )
    assignment_id = _upsert_assignment(
        admin_headers,
        template_id=template_id,
        discipline_code=discipline_code,
        contractor_org_id=contractor_org_id,
        priority=100000,
        is_active=True,
    )
    _ensure_permit_approval_route(
        contractor_org_id=contractor_org_id,
        consultant_org_id=consultant_org_id,
        project_code=project_a,
    )
    _ensure_permit_approval_route(
        contractor_org_id=contractor_org_id,
        consultant_org_id=consultant_org_id,
        project_code=project_b,
    )
    wp_a = f"WPA{uuid.uuid4().hex[:5]}".upper()
    wp_b = f"WPB{uuid.uuid4().hex[:5]}".upper()
    with SessionLocal() as db:
        db.add(
            SiteLogActivityCatalog(
                project_code=project_a,
                organization_id=contractor_org_id,
                organization_contract_id=contract_id,
                activity_code=f"ACT{uuid.uuid4().hex[:6]}".upper(),
                activity_title="Project A work package",
                work_package=wp_a,
                is_active=True,
                sort_order=1,
            )
        )
        db.add(
            SiteLogActivityCatalog(
                project_code=project_b,
                organization_id=contractor_org_id,
                organization_contract_id=contract_id,
                activity_code=f"ACT{uuid.uuid4().hex[:6]}".upper(),
                activity_title="Project B work package",
                work_package=wp_b,
                is_active=True,
                sort_order=1,
            )
        )
        db.commit()

    contractor_headers = _token_headers(contractor_email, contractor_password)
    catalog_a = client.get(
        "/api/v1/permit-qc/catalog",
        headers=contractor_headers,
        params={
            "module_key": "contractor",
            "work_project_code": project_a,
            "organization_contract_id": contract_id,
        },
    )
    assert catalog_a.status_code == 200, catalog_a.text
    data_a = catalog_a.json()
    assert assignment_id in {int(row.get("template_assignment_id") or 0) for row in (data_a.get("permit_scope_options") or [])}
    assert wp_a in {str(row.get("value") or "") for row in (data_a.get("work_packages") or [])}
    assert wp_b not in {str(row.get("value") or "") for row in (data_a.get("work_packages") or [])}

    catalog_b = client.get(
        "/api/v1/permit-qc/catalog",
        headers=contractor_headers,
        params={
            "module_key": "contractor",
            "work_project_code": project_b,
            "organization_contract_id": contract_id,
        },
    )
    assert catalog_b.status_code == 200, catalog_b.text
    data_b = catalog_b.json()
    assert assignment_id in {int(row.get("template_assignment_id") or 0) for row in (data_b.get("permit_scope_options") or [])}
    assert wp_b in {str(row.get("value") or "") for row in (data_b.get("work_packages") or [])}
    assert wp_a not in {str(row.get("value") or "") for row in (data_b.get("work_packages") or [])}

    preview = client.get(
        "/api/v1/permit-qc/assignment-preview",
        headers=contractor_headers,
        params={"module_key": "contractor", "template_assignment_id": assignment_id},
    )
    assert preview.status_code == 200, preview.text
    preview_data = preview.json()
    assert preview_data.get("scope_incomplete") is True
    assert (preview_data.get("template") or {}).get("id") == template_id

    create_res = client.post(
        "/api/v1/permit-qc/create",
        headers=contractor_headers,
        json={
            "module_key": "contractor",
            "template_assignment_id": assignment_id,
            "project_code": project_b,
            "work_package": wp_b,
            "consultant_org_id": consultant_org_id,
        },
    )
    assert create_res.status_code == 200, create_res.text
    created = create_res.json().get("data") or {}
    assert created.get("project_code") == project_b
    assert created.get("discipline_code") == discipline_code
    assert created.get("work_package") == wp_b
    assert created.get("title") == "General Project Assignment Template"
    assert int(created.get("template_assignment_id") or 0) == assignment_id


def test_permit_qc_general_project_assignment_requires_project_for_create() -> None:
    admin_headers = _admin_headers()
    project_code, discipline_code = _seed_project_discipline()
    contractor_org_id, _contract_id, contractor_email, contractor_password = _seed_org_user_contract(org_type="contractor")
    consultant_org_id, _, _, _ = _seed_org_user_contract(org_type="consultant")

    template_id = _create_template(
        admin_headers,
        project_code=project_code,
        discipline_code=discipline_code,
        consultant_org_id=consultant_org_id,
        name="General Assignment Requires Project Template",
    )
    assignment_id = _upsert_assignment(
        admin_headers,
        template_id=template_id,
        discipline_code=discipline_code,
        contractor_org_id=contractor_org_id,
        priority=60,
        is_active=True,
    )
    _ensure_permit_approval_route(
        contractor_org_id=contractor_org_id,
        consultant_org_id=consultant_org_id,
        project_code=project_code,
    )

    contractor_headers = _token_headers(contractor_email, contractor_password)
    preview = client.get(
        "/api/v1/permit-qc/assignment-preview",
        headers=contractor_headers,
        params={"module_key": "contractor", "template_assignment_id": assignment_id},
    )
    assert preview.status_code == 200, preview.text
    assert preview.json().get("scope_incomplete") is True

    create_res = client.post(
        "/api/v1/permit-qc/create",
        headers=contractor_headers,
        json={
            "module_key": "contractor",
            "template_assignment_id": assignment_id,
            "consultant_org_id": consultant_org_id,
        },
    )
    assert create_res.status_code == 400, create_res.text
    assert "project_code is required" in str(create_res.json().get("detail") or "")


def test_permit_qc_locked_assignment_project_overrides_payload_project() -> None:
    admin_headers = _admin_headers()
    locked_project_code, discipline_code = _seed_project_discipline()
    other_project_code, _ = _seed_project_discipline()
    contractor_org_id, contract_id, contractor_email, contractor_password = _seed_org_user_contract(org_type="contractor")
    consultant_org_id, _, _, _ = _seed_org_user_contract(org_type="consultant")
    assert contract_id

    template_id = _create_template(
        admin_headers,
        project_code=locked_project_code,
        discipline_code=discipline_code,
        consultant_org_id=consultant_org_id,
        name="Locked Project Assignment Template",
    )
    assignment_id = _upsert_assignment(
        admin_headers,
        template_id=template_id,
        project_code=locked_project_code,
        discipline_code=discipline_code,
        contractor_org_id=contractor_org_id,
        organization_contract_id=contract_id,
        priority=40,
        is_active=True,
    )
    _ensure_permit_approval_route(
        contractor_org_id=contractor_org_id,
        consultant_org_id=consultant_org_id,
        project_code=locked_project_code,
    )

    contractor_headers = _token_headers(contractor_email, contractor_password)
    create_res = client.post(
        "/api/v1/permit-qc/create",
        headers=contractor_headers,
        json={
            "module_key": "contractor",
            "template_assignment_id": assignment_id,
            "project_code": other_project_code,
            "consultant_org_id": consultant_org_id,
        },
    )
    assert create_res.status_code == 200, create_res.text
    created = create_res.json().get("data") or {}
    assert created.get("project_code") == locked_project_code
    assert created.get("discipline_code") == discipline_code
    assert int(created.get("template_assignment_id") or 0) == assignment_id


def test_permit_qc_template_without_assignment_legacy_scope_uses_template_fields() -> None:
    admin_headers = _admin_headers()
    project_code, discipline_code = _seed_project_discipline()
    other_project_code, _ = _seed_project_discipline()
    topic_code = _create_topic(admin_headers)
    consultant_org_id, _, _, _ = _seed_org_user_contract(org_type="consultant")

    template_id = _create_template(
        admin_headers,
        project_code=project_code,
        discipline_code=discipline_code,
        consultant_org_id=consultant_org_id,
        name="No Assignment Scoped Template",
        topic_code=topic_code,
    )

    with SessionLocal() as db:
        template = db.query(PermitQcTemplate).filter(PermitQcTemplate.id == template_id).one()
        assert legacy_template_allows_scope(
            template,
            project_code=project_code,
            discipline_code=discipline_code,
            topic_code=topic_code,
        )
        assert not legacy_template_allows_scope(
            template,
            project_code=other_project_code,
            discipline_code=discipline_code,
            topic_code=topic_code,
        )


def test_permit_qc_assignment_empty_contractor_and_contract_fields_apply_to_each_matching_scope() -> None:
    admin_headers = _admin_headers()
    project_code, discipline_code = _seed_project_discipline()
    topic_code = _create_topic(admin_headers)
    contractor_a_org_id, contract_a_id, contractor_a_email, contractor_a_password = _seed_org_user_contract(
        org_type="contractor"
    )
    contractor_b_org_id, contract_b_id, contractor_b_email, contractor_b_password = _seed_org_user_contract(
        org_type="contractor"
    )
    consultant_org_id, _, _, _ = _seed_org_user_contract(org_type="consultant")
    assert contract_a_id and contract_b_id

    template_id = _create_template(
        admin_headers,
        project_code=project_code,
        discipline_code=discipline_code,
        consultant_org_id=consultant_org_id,
        name="Open Contractor Assignment Template",
        topic_code=topic_code,
    )
    assignment_id = _upsert_assignment(
        admin_headers,
        template_id=template_id,
        project_code=project_code,
        discipline_code=discipline_code,
        topic_code=topic_code,
        priority=100000,
        is_active=True,
    )
    for contractor_org_id in (contractor_a_org_id, contractor_b_org_id):
        _ensure_permit_approval_route(
            contractor_org_id=contractor_org_id,
            consultant_org_id=consultant_org_id,
            project_code=project_code,
        )

    scenarios = [
        (contractor_a_org_id, contract_a_id, contractor_a_email, contractor_a_password),
        (contractor_b_org_id, contract_b_id, contractor_b_email, contractor_b_password),
    ]
    for contractor_org_id, contract_id, email, password in scenarios:
        contractor_headers = _token_headers(email, password)
        preview = client.get(
            "/api/v1/permit-qc/assignment-preview",
            headers=contractor_headers,
            params={
                "module_key": "contractor",
                "template_assignment_id": assignment_id,
                "organization_contract_id": contract_id,
            },
        )
        assert preview.status_code == 200, preview.text
        preview_data = preview.json()
        assert int((preview_data.get("template") or {}).get("id") or 0) == template_id
        assert int((preview_data.get("assignment") or {}).get("id") or 0) == assignment_id

        create_res = client.post(
            "/api/v1/permit-qc/create",
            headers=contractor_headers,
            json={
                "module_key": "contractor",
                "permit_no": f"{project_code}-OPEN-{uuid.uuid4().hex[:6]}".upper(),
                "permit_date": "2026-05-18T00:00:00",
                "title": "Open assignment permit",
                "template_assignment_id": assignment_id,
                "organization_contract_id": contract_id,
                "consultant_org_id": consultant_org_id,
            },
        )
        assert create_res.status_code == 200, create_res.text
        created = create_res.json().get("data") or {}
        assert int(created.get("template_id") or 0) == template_id
        assert int(created.get("template_assignment_id") or 0) == assignment_id
        assert int(created.get("contractor_org_id") or 0) == contractor_org_id
        assert int(created.get("organization_contract_id") or 0) == contract_id


def test_permit_qc_assignment_precedence_contract_snapshot_and_immutable_snapshot() -> None:
    admin_headers = _admin_headers()
    project_code, discipline_code = _seed_project_discipline()
    contractor_org_id, contract_id, contractor_email, contractor_password = _seed_org_user_contract(org_type="contractor")
    consultant_org_id, _, _, _ = _seed_org_user_contract(org_type="consultant")
    assert contract_id

    fallback_template = _create_template(
        admin_headers,
        project_code=project_code,
        discipline_code=discipline_code,
        consultant_org_id=consultant_org_id,
        name="Fallback Template",
    )
    package_template = _create_template(
        admin_headers,
        project_code=project_code,
        discipline_code=discipline_code,
        consultant_org_id=consultant_org_id,
        name="Package Template",
    )
    org_package_template = _create_template(
        admin_headers,
        project_code=project_code,
        discipline_code=discipline_code,
        consultant_org_id=consultant_org_id,
        name="Org Package Template",
    )
    contract_template = _create_template(
        admin_headers,
        project_code=project_code,
        discipline_code=discipline_code,
        consultant_org_id=consultant_org_id,
        name="Contract Exact Template",
    )
    invalid_template = _create_template(
        admin_headers,
        project_code=project_code,
        discipline_code=discipline_code,
        consultant_org_id=consultant_org_id,
        name="Unassigned Template",
    )

    _upsert_assignment(
        admin_headers,
        template_id=fallback_template,
        project_code=project_code,
        discipline_code=discipline_code,
        priority=10,
        is_active=True,
    )
    _upsert_assignment(
        admin_headers,
        template_id=package_template,
        project_code=project_code,
        discipline_code=discipline_code,
        work_package="WP-A",
        priority=20,
        is_active=True,
    )
    _upsert_assignment(
        admin_headers,
        template_id=org_package_template,
        project_code=project_code,
        discipline_code=discipline_code,
        work_package="WP-A",
        contractor_org_id=contractor_org_id,
        priority=30,
        is_active=True,
    )
    _upsert_assignment(
        admin_headers,
        template_id=contract_template,
        project_code=project_code,
        discipline_code=discipline_code,
        work_package="WP-A",
        contractor_org_id=contractor_org_id,
        organization_contract_id=contract_id,
        priority=1,
        is_active=True,
    )
    _ensure_permit_approval_route(
        contractor_org_id=contractor_org_id,
        consultant_org_id=consultant_org_id,
        project_code=project_code,
    )

    contractor_headers = _token_headers(contractor_email, contractor_password)
    preview = client.get(
        "/api/v1/permit-qc/assignment-preview",
        headers=contractor_headers,
        params={
            "module_key": "contractor",
            "project_code": project_code,
            "discipline_code": discipline_code,
            "work_package": "WP-A",
            "organization_contract_id": contract_id,
        },
    )
    assert preview.status_code == 200, preview.text
    assert int((preview.json().get("template") or {}).get("id") or 0) == contract_template

    scoped_catalog = client.get(
        "/api/v1/permit-qc/catalog",
        headers=contractor_headers,
        params={
            "module_key": "contractor",
            "project_code": project_code,
            "discipline_code": discipline_code,
            "work_package": "WP-A",
            "organization_contract_id": contract_id,
        },
    )
    assert scoped_catalog.status_code == 200, scoped_catalog.text
    scoped_template_ids = {int(item.get("id") or 0) for item in (scoped_catalog.json().get("templates") or [])}
    assert contract_template in scoped_template_ids
    assert invalid_template not in scoped_template_ids

    invalid_create = client.post(
        "/api/v1/permit-qc/create",
        headers=contractor_headers,
        json={
            "module_key": "contractor",
            "permit_no": f"{project_code}-BADTPL-{uuid.uuid4().hex[:6]}".upper(),
            "permit_date": "2026-05-18T00:00:00",
            "title": "Invalid manual template",
            "project_code": project_code,
            "discipline_code": discipline_code,
            "work_package": "WP-A",
            "template_id": invalid_template,
            "organization_contract_id": contract_id,
            "consultant_org_id": consultant_org_id,
        },
    )
    assert invalid_create.status_code == 400, invalid_create.text
    assert "not assigned" in str(invalid_create.json().get("detail") or "")

    permit_no = f"{project_code}-ASSIGN-{uuid.uuid4().hex[:6]}".upper()
    create_res = client.post(
        "/api/v1/permit-qc/create",
        headers=contractor_headers,
        json={
            "module_key": "contractor",
            "permit_no": permit_no,
            "permit_date": "2026-05-18T00:00:00",
            "title": "Assignment permit",
            "project_code": project_code,
            "discipline_code": discipline_code,
            "work_package": "WP-A",
            "organization_contract_id": contract_id,
            "consultant_org_id": consultant_org_id,
        },
    )
    assert create_res.status_code == 200, create_res.text
    created = create_res.json().get("data") or {}
    permit_id = int(created.get("id") or 0)
    assert int(created.get("template_id") or 0) == contract_template
    assert int(created.get("organization_contract_id") or 0) == contract_id
    assert created.get("contract_number")
    assert created.get("contract_subject")

    package_create = client.post(
        "/api/v1/permit-qc/create",
        headers=contractor_headers,
        json={
            "module_key": "contractor",
            "permit_no": f"{project_code}-PKGTPL-{uuid.uuid4().hex[:6]}".upper(),
            "permit_date": "2026-05-18T00:00:00",
            "title": "Package manual template",
            "project_code": project_code,
            "discipline_code": discipline_code,
            "work_package": "WP-A",
            "template_id": package_template,
            "organization_contract_id": contract_id,
            "consultant_org_id": consultant_org_id,
        },
    )
    assert package_create.status_code == 200, package_create.text
    package_permit_id = int((package_create.json().get("data") or {}).get("id") or 0)
    invalid_update = client.put(
        f"/api/v1/permit-qc/{package_permit_id}",
        headers=contractor_headers,
        json={"work_package": "WP-B", "template_id": package_template},
    )
    assert invalid_update.status_code == 400, invalid_update.text
    assert "not assigned" in str(invalid_update.json().get("detail") or "")

    submit_res = client.post(f"/api/v1/permit-qc/{permit_id}/submit", headers=contractor_headers)
    assert submit_res.status_code == 200, submit_res.text
    submitted_station = ((submit_res.json().get("data") or {}).get("stations") or [{}])[0]
    assert str(submitted_station.get("station_label") or "").startswith("Contract Exact Template")
    first_check_label = ((submitted_station.get("checks") or [{}])[0]).get("check_label")

    template_detail = client.get("/api/v1/permit-qc/templates", headers=admin_headers).json().get("data") or []
    target_template = next(item for item in template_detail if int(item.get("id") or 0) == contract_template)
    target_station = (target_template.get("stations") or [{}])[0]
    target_check = (target_station.get("checks") or [{}])[0]
    update_check = client.post(
        f"/api/v1/permit-qc/templates/{contract_template}/checks/upsert",
        headers=admin_headers,
        json={
            "id": int(target_check.get("id") or 0),
            "station_id": int(target_station.get("id") or 0),
            "check_code": target_check.get("check_code"),
            "check_label": "Changed after submit",
            "check_type": "BOOLEAN",
            "is_required": True,
            "is_active": True,
            "sort_order": 1,
        },
    )
    assert update_check.status_code == 200, update_check.text

    detail = client.get(f"/api/v1/permit-qc/{permit_id}?module_key=contractor", headers=contractor_headers)
    assert detail.status_code == 200, detail.text
    check_after_template_change = (((detail.json().get("data") or {}).get("stations") or [{}])[0].get("checks") or [{}])[0]
    assert check_after_template_change.get("check_label") == first_check_label


def test_permit_qc_parallel_review_requires_all_required_stations() -> None:
    admin_headers = _admin_headers()
    project_code, discipline_code = _seed_project_discipline()
    contractor_org_id, contract_id, contractor_email, contractor_password = _seed_org_user_contract(org_type="contractor")
    consultant_org_id, _, consultant_email, consultant_password = _seed_org_user_contract(
        org_type="consultant",
        role="project_control",
    )
    assert contractor_org_id and contract_id

    template_id = _create_template(
        admin_headers,
        project_code=project_code,
        discipline_code=discipline_code,
        consultant_org_id=consultant_org_id,
        name="Parallel Template",
        station_count=2,
        create_default_assignment=True,
    )
    _ensure_permit_approval_route(
        contractor_org_id=contractor_org_id,
        consultant_org_id=consultant_org_id,
        project_code=project_code,
    )

    contractor_headers = _token_headers(contractor_email, contractor_password)
    consultant_headers = _token_headers(consultant_email, consultant_password)

    create_res = client.post(
        "/api/v1/permit-qc/create",
        headers=contractor_headers,
        json={
            "module_key": "contractor",
            "permit_no": f"{project_code}-PAR-{uuid.uuid4().hex[:6]}".upper(),
            "permit_date": "2026-05-18T00:00:00",
            "title": "Parallel permit",
            "project_code": project_code,
            "discipline_code": discipline_code,
            "template_id": template_id,
            "organization_contract_id": contract_id,
            "consultant_org_id": consultant_org_id,
        },
    )
    assert create_res.status_code == 200, create_res.text
    permit_id = int((create_res.json().get("data") or {}).get("id") or 0)
    submit_res = client.post(f"/api/v1/permit-qc/{permit_id}/submit", headers=contractor_headers)
    assert submit_res.status_code == 200, submit_res.text
    stations = (submit_res.json().get("data") or {}).get("stations") or []
    assert len(stations) == 2

    first_station = stations[0]
    first_check = (first_station.get("checks") or [{}])[0]
    first_station_id = int(first_station.get("id") or 0)
    first_check_id = int(first_check.get("id") or 0)
    first_qc = client.post(
        f"/api/v1/permit-qc/{permit_id}/contractor-qc",
        headers=contractor_headers,
        json={
            "station_id": first_station_id,
            "checks": [{"check_id": first_check_id, "value_bool": True}],
        },
    )
    assert first_qc.status_code == 200, first_qc.text
    first_request = client.post(
        f"/api/v1/permit-qc/{permit_id}/request-inspection",
        headers=contractor_headers,
        json={"station_id": first_station_id},
    )
    assert first_request.status_code == 200, first_request.text
    approve_first = client.post(
        f"/api/v1/permit-qc/{permit_id}/review",
        headers=consultant_headers,
        json={
            "station_id": first_station_id,
            "action": "APPROVE",
            "checks": [{"check_id": first_check_id, "value_bool": True}],
        },
    )
    assert approve_first.status_code == 200, approve_first.text
    assert (approve_first.json().get("data") or {}).get("status_code") == "SUBMITTED"

    reopen_approved_station = client.post(
        f"/api/v1/permit-qc/{permit_id}/review",
        headers=consultant_headers,
        json={
            "station_id": first_station_id,
            "action": "RETURN",
            "note": "Try to reopen approved station",
            "checks": [{"check_id": first_check_id, "value_bool": True}],
        },
    )
    assert reopen_approved_station.status_code == 409, reopen_approved_station.text
    assert "قفل" in reopen_approved_station.text

    second_station = stations[1]
    second_check = (second_station.get("checks") or [{}])[0]
    second_station_id = int(second_station.get("id") or 0)
    second_check_id = int(second_check.get("id") or 0)
    second_qc = client.post(
        f"/api/v1/permit-qc/{permit_id}/contractor-qc",
        headers=contractor_headers,
        json={
            "station_id": second_station_id,
            "checks": [{"check_id": second_check_id, "value_bool": True}],
        },
    )
    assert second_qc.status_code == 200, second_qc.text
    second_request = client.post(
        f"/api/v1/permit-qc/{permit_id}/request-inspection",
        headers=contractor_headers,
        json={"station_id": second_station_id},
    )
    assert second_request.status_code == 200, second_request.text
    approve_second = client.post(
        f"/api/v1/permit-qc/{permit_id}/review",
        headers=consultant_headers,
        json={
            "station_id": second_station_id,
            "action": "APPROVE",
            "checks": [{"check_id": second_check_id, "value_bool": True}],
        },
    )
    assert approve_second.status_code == 200, approve_second.text
    assert (approve_second.json().get("data") or {}).get("status_code") == "APPROVED"


def test_permit_qc_print_preview_renders_form_template() -> None:
    admin_headers = _admin_headers()
    project_code, discipline_code = _seed_project_discipline()
    _contractor_org_id, contract_id, contractor_email, contractor_password = _seed_org_user_contract(org_type="contractor")
    consultant_org_id, _, _, _ = _seed_org_user_contract(org_type="consultant")
    assert contract_id

    template_id = _create_template(
        admin_headers,
        project_code=project_code,
        discipline_code=discipline_code,
        consultant_org_id=consultant_org_id,
        name="Print Permit Template",
        create_default_assignment=True,
    )
    _ensure_permit_approval_route(
        contractor_org_id=_contractor_org_id,
        consultant_org_id=consultant_org_id,
        project_code=project_code,
    )
    contractor_headers = _token_headers(contractor_email, contractor_password)
    permit_no = f"{project_code}-PRINT-{uuid.uuid4().hex[:6]}".upper()
    create_res = client.post(
        "/api/v1/permit-qc/create",
        headers=contractor_headers,
        json={
            "module_key": "contractor",
            "permit_no": permit_no,
            "permit_date": "2026-05-18T00:00:00",
            "title": "Print permit",
            "project_code": project_code,
            "discipline_code": discipline_code,
            "template_id": template_id,
            "organization_contract_id": contract_id,
            "consultant_org_id": consultant_org_id,
            "wall_name": "Wall A",
            "floor_label": "Level 01",
            "elevation_start": "+0.00",
            "elevation_end": "+3.20",
        },
    )
    assert create_res.status_code == 200, create_res.text
    permit_id = int((create_res.json().get("data") or {}).get("id") or 0)
    assert permit_id > 0

    submit_res = client.post(f"/api/v1/permit-qc/{permit_id}/submit", headers=contractor_headers)
    assert submit_res.status_code == 200, submit_res.text

    print_res = client.get(
        f"/api/v1/permit-qc/{permit_id}/print-preview?module_key=contractor",
        headers=contractor_headers,
    )
    assert print_res.status_code == 200, print_res.text
    assert "text/html" in str(print_res.headers.get("content-type") or "")
    assert "PERMIT + QC CONTROL SHEET" in print_res.text
    assert "برگه پرمیت و کنترل کیفیت" in print_res.text
    assert 'class="print-layout"' in print_res.text
    assert "شرح موارد کنترلی" in print_res.text
    assert "تایید و امضا" in print_res.text
    assert "page-number" in print_res.text
    assert permit_no in print_res.text
    assert "Print Permit Template Station 1" in print_res.text
    assert "Control for Print Permit Template" in print_res.text
    assert "Wall A" in print_res.text


def test_permit_qc_topic_catalog_assignment_preview_and_create() -> None:
    admin_headers = _admin_headers()
    project_code, discipline_code = _seed_project_discipline()
    contractor_org_id, contract_id, contractor_email, contractor_password = _seed_org_user_contract(org_type="contractor")
    consultant_org_id, _, _, _ = _seed_org_user_contract(org_type="consultant")
    assert contractor_org_id and contract_id

    topic_code = _create_topic(admin_headers)
    generic_template = _create_template(
        admin_headers,
        project_code=project_code,
        discipline_code=discipline_code,
        consultant_org_id=consultant_org_id,
        name="Generic Topic Fallback",
    )
    topic_template = _create_template(
        admin_headers,
        project_code=project_code,
        discipline_code=discipline_code,
        consultant_org_id=consultant_org_id,
        name="Topic Exact Template",
        topic_code=topic_code,
    )

    _upsert_assignment(
        admin_headers,
        template_id=generic_template,
        project_code=project_code,
        discipline_code=discipline_code,
        priority=500,
        is_active=True,
    )
    _upsert_assignment(
        admin_headers,
        template_id=topic_template,
        project_code=project_code,
        discipline_code=discipline_code,
        topic_code=topic_code,
        priority=1,
        is_active=True,
    )
    _ensure_permit_approval_route(
        contractor_org_id=contractor_org_id,
        consultant_org_id=consultant_org_id,
        project_code=project_code,
    )

    catalog = client.get("/api/v1/permit-qc/catalog", headers=admin_headers, params={"module_key": "consultant"})
    assert catalog.status_code == 200, catalog.text
    assert topic_code in {str(item.get("code") or "") for item in (catalog.json().get("topics") or [])}

    contractor_headers = _token_headers(contractor_email, contractor_password)
    preview = client.get(
        "/api/v1/permit-qc/assignment-preview",
        headers=contractor_headers,
        params={
            "module_key": "contractor",
            "project_code": project_code,
            "discipline_code": discipline_code,
            "topic_code": topic_code,
            "organization_contract_id": contract_id,
        },
    )
    assert preview.status_code == 200, preview.text
    assert int((preview.json().get("template") or {}).get("id") or 0) == topic_template

    create_res = client.post(
        "/api/v1/permit-qc/create",
        headers=contractor_headers,
        json={
            "module_key": "contractor",
            "permit_no": f"{project_code}-TOP-{uuid.uuid4().hex[:6]}".upper(),
            "permit_date": "2026-05-18T00:00:00",
            "title": "Topic permit",
            "project_code": project_code,
            "discipline_code": discipline_code,
            "topic_code": topic_code,
            "organization_contract_id": contract_id,
            "consultant_org_id": consultant_org_id,
        },
    )
    assert create_res.status_code == 200, create_res.text
    created = create_res.json().get("data") or {}
    permit_id = int(created.get("id") or 0)
    assert created.get("topic_code") == topic_code
    assert int(created.get("template_id") or 0) == topic_template

    submit_res = client.post(f"/api/v1/permit-qc/{permit_id}/submit", headers=contractor_headers)
    assert submit_res.status_code == 200, submit_res.text
    station = ((submit_res.json().get("data") or {}).get("stations") or [{}])[0]
    assert str(station.get("station_label") or "").startswith("Topic Exact Template")


def test_permit_qc_admin_create_uses_selected_contract_contractor_scope() -> None:
    admin_headers = _admin_headers()
    project_code, discipline_code = _seed_project_discipline()
    contractor_org_id, contract_id, _, _ = _seed_org_user_contract(org_type="contractor")
    consultant_org_id, _, _, _ = _seed_org_user_contract(org_type="consultant")
    assert contractor_org_id and contract_id

    template_id = _create_template(
        admin_headers,
        project_code=project_code,
        discipline_code=discipline_code,
        consultant_org_id=consultant_org_id,
        name="Admin Contract Template",
    )
    _upsert_assignment(
        admin_headers,
        template_id=template_id,
        project_code=project_code,
        discipline_code=discipline_code,
        contractor_org_id=contractor_org_id,
        organization_contract_id=contract_id,
        priority=100,
        is_active=True,
    )
    _ensure_permit_approval_route(
        contractor_org_id=contractor_org_id,
        consultant_org_id=consultant_org_id,
        project_code=project_code,
    )

    preview = client.get(
        "/api/v1/permit-qc/assignment-preview",
        headers=admin_headers,
        params={
            "module_key": "contractor",
            "project_code": project_code,
            "discipline_code": discipline_code,
            "organization_contract_id": contract_id,
        },
    )
    assert preview.status_code == 200, preview.text
    preview_data = preview.json()
    assert int(preview_data.get("contractor_org_id") or 0) == contractor_org_id
    assert int((preview_data.get("template") or {}).get("id") or 0) == template_id

    create_res = client.post(
        "/api/v1/permit-qc/create",
        headers=admin_headers,
        json={
            "module_key": "contractor",
            "permit_no": f"{project_code}-ADM-{uuid.uuid4().hex[:6]}".upper(),
            "permit_date": "2026-05-18T00:00:00",
            "title": "Admin selected contract permit",
            "project_code": project_code,
            "discipline_code": discipline_code,
            "organization_contract_id": contract_id,
            "consultant_org_id": consultant_org_id,
        },
    )
    assert create_res.status_code == 200, create_res.text
    created = create_res.json().get("data") or {}
    assert int(created.get("contractor_org_id") or 0) == contractor_org_id
    assert int(created.get("organization_contract_id") or 0) == contract_id
    assert int(created.get("template_id") or 0) == template_id


def test_permit_qc_catalog_work_packages_come_from_activity_catalog_only() -> None:
    project_code, discipline_code = _seed_project_discipline()
    contractor_org_id, contract_id, contractor_email, contractor_password = _seed_org_user_contract(org_type="contractor")
    assert contractor_org_id and contract_id
    activity_wp = f"WPACT{uuid.uuid4().hex[:5]}".upper()
    document_pkg = f"DOCPKG{uuid.uuid4().hex[:5]}".upper()

    with SessionLocal() as db:
        db.add(
            Package(
                package_code=document_pkg,
                discipline_code=discipline_code,
                name_e=f"Document Package {document_pkg}",
                name_p=f"Document Package {document_pkg}",
            )
        )
        db.add(
            SiteLogActivityCatalog(
                project_code=project_code,
                organization_id=contractor_org_id,
                organization_contract_id=contract_id,
                activity_code=f"ACT{uuid.uuid4().hex[:6]}".upper(),
                activity_title="Activity work package source",
                work_package=activity_wp,
                is_active=True,
                sort_order=1,
            )
        )
        db.commit()

    contractor_headers = _token_headers(contractor_email, contractor_password)
    catalog = client.get(
        "/api/v1/permit-qc/catalog",
        headers=contractor_headers,
        params={
            "module_key": "contractor",
            "project_code": project_code,
            "discipline_code": discipline_code,
            "organization_contract_id": contract_id,
        },
    )
    assert catalog.status_code == 200, catalog.text
    work_packages = catalog.json().get("work_packages") or []
    values = {str(row.get("value") or "") for row in work_packages}
    assert activity_wp in values
    assert document_pkg not in values
    assert {str(row.get("source") or "") for row in work_packages} == {"site_log_activity_catalog"}
