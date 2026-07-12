from __future__ import annotations

from uuid import uuid4

from fastapi.testclient import TestClient

from app.main import app
from tests.auth_helpers import get_auth_headers


client = TestClient(app)


def _admin_headers() -> dict[str, str]:
    return get_auth_headers(client)


def _ensure_block(headers: dict[str, str], project_code: str = "TSEED") -> int:
    project_code = project_code.strip().upper()
    block_code = f"B{uuid4().hex[:4].upper()}"
    project_res = client.post(
        "/api/v1/settings/projects/upsert",
        json={
            "code": project_code,
            "project_name": f"Project {project_code}",
            "is_active": True,
        },
        headers=headers,
    )
    assert project_res.status_code == 200, project_res.text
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
    block = next(
        (
            item
            for item in list_res.json().get("items", [])
            if str(item.get("project_code") or "").strip().upper() == project_code
            and str(item.get("code") or "").strip().upper() == block_code
        ),
        None,
    )
    assert block is not None
    return int(block.get("id") or 0)


def test_organization_contract_accepts_project_and_multiple_blocks() -> None:
    headers = _admin_headers()
    block_a = _ensure_block(headers, "TSEED")
    block_b = _ensure_block(headers, "TSEED")
    other_block = _ensure_block(headers, "TSEED2")
    org_code = f"ORGMULTIB{uuid4().hex[:5].upper()}"
    org_id = 0

    try:
        create_res = client.post(
            "/api/v1/settings/organizations/upsert",
            json={
                "code": org_code,
                "name": f"Organization {org_code}",
                "org_type": "contractor",
                "is_active": True,
                "contracts": [
                    {
                        "contract_number": f"CNT-{uuid4().hex[:4].upper()}",
                        "subject": "Multi block construction scope",
                        "project_code": "TSEED",
                        "block_ids": [block_a, block_b],
                    }
                ],
            },
            headers=headers,
        )
        assert create_res.status_code == 200, create_res.text
        item = create_res.json().get("item") or {}
        org_id = int(item.get("id") or 0)
        contracts = item.get("contracts") or []
        assert len(contracts) == 2
        assert {int(row.get("block_id") or 0) for row in contracts} == {block_a, block_b}
        assert {row.get("project_code") for row in contracts} == {"TSEED"}

        mismatch_res = client.post(
            "/api/v1/settings/organizations/upsert",
            json={
                "id": org_id,
                "code": org_code,
                "name": f"Organization {org_code}",
                "org_type": "contractor",
                "is_active": True,
                "contracts": [
                    {
                        "contract_number": f"CNT-{uuid4().hex[:4].upper()}",
                        "subject": "Wrong project block scope",
                        "project_code": "TSEED",
                        "block_ids": [other_block],
                    }
                ],
            },
            headers=headers,
        )
        assert mismatch_res.status_code == 400, mismatch_res.text
        assert "not TSEED" in mismatch_res.text
    finally:
        if org_id > 0:
            cleanup_res = client.post(
                "/api/v1/settings/organizations/delete",
                json={"id": org_id, "hard_delete": True},
                headers=headers,
            )
            assert cleanup_res.status_code == 200, cleanup_res.text


def test_organization_upsert_supports_multiple_contracts() -> None:
    headers = _admin_headers()
    block_id = _ensure_block(headers)
    org_code = f"ORGCT{uuid4().hex[:6].upper()}"
    org_id = 0

    try:
        create_res = client.post(
            "/api/v1/settings/organizations/upsert",
            json={
                "code": org_code,
                "name": f"Organization {org_code}",
                "org_type": "contractor",
                "is_active": True,
                "contracts": [
                    {
                        "contract_number": f"CNT-{uuid4().hex[:4].upper()}",
                        "subject": "Primary package delivery",
                        "block_id": block_id,
                    },
                    {
                        "contract_number": f"CNT-{uuid4().hex[:4].upper()}",
                        "subject": "Secondary support scope",
                    },
                ],
            },
            headers=headers,
        )
        assert create_res.status_code == 200, create_res.text
        create_body = create_res.json()
        item = create_body.get("item") or {}
        org_id = int(item.get("id") or 0)
        assert org_id > 0
        assert int(item.get("contracts_count") or 0) == 2
        contracts = item.get("contracts") or []
        assert len(contracts) == 2
        assert int(contracts[0].get("block_id") or 0) == block_id

        update_res = client.post(
            "/api/v1/settings/organizations/upsert",
            json={
                "id": org_id,
                "code": org_code,
                "name": f"Organization {org_code} Updated",
                "org_type": "contractor",
                "is_active": False,
                "contracts": [
                    {
                        "id": contracts[0]["id"],
                        "contract_number": contracts[0]["contract_number"],
                        "subject": "Primary package delivery revised",
                        "block_id": block_id,
                    },
                    {
                        "contract_number": f"CNT-{uuid4().hex[:4].upper()}",
                        "subject": "Third-party inspection scope",
                    },
                ],
            },
            headers=headers,
        )
        assert update_res.status_code == 200, update_res.text
        update_item = update_res.json().get("item") or {}
        update_contracts = update_item.get("contracts") or []
        assert len(update_contracts) == 2
        assert {contract.get("subject") for contract in update_contracts} == {
            "Primary package delivery revised",
            "Third-party inspection scope",
        }

        legacy_res = client.post(
            "/api/v1/settings/organizations/upsert",
            json={
                "id": org_id,
                "code": org_code,
                "name": f"Organization {org_code} Legacy",
                "org_type": "contractor",
                "is_active": True,
            },
            headers=headers,
        )
        assert legacy_res.status_code == 200, legacy_res.text

        list_res = client.get("/api/v1/settings/organizations?include_inactive=true", headers=headers)
        assert list_res.status_code == 200, list_res.text
        row = next(
            (entry for entry in list_res.json().get("items", []) if int(entry.get("id") or 0) == org_id),
            None,
        )
        assert row is not None
        assert bool(row.get("is_active")) is True
        assert int(row.get("contracts_count") or 0) == 2
        assert {contract.get("subject") for contract in row.get("contracts") or []} == {
            "Primary package delivery revised",
            "Third-party inspection scope",
        }
    finally:
        if org_id > 0:
            cleanup_res = client.post(
                "/api/v1/settings/organizations/delete",
                json={"id": org_id, "hard_delete": True},
                headers=headers,
            )
            assert cleanup_res.status_code == 200, cleanup_res.text


def test_organizations_list_supports_optional_pagination_without_breaking_legacy_contract() -> None:
    headers = _admin_headers()
    prefix = f"ORGPAGE{uuid4().hex[:5].upper()}"
    created_ids: list[int] = []

    try:
        for index in range(3):
            response = client.post(
                "/api/v1/settings/organizations/upsert",
                json={
                    "code": f"{prefix}{index}",
                    "name": f"Organization Page {prefix} {index}",
                    "org_type": "contractor",
                    "is_active": True,
                },
                headers=headers,
            )
            assert response.status_code == 200, response.text
            created_ids.append(int((response.json().get("item") or {}).get("id") or 0))

        legacy_res = client.get(
            f"/api/v1/settings/organizations?include_inactive=true&search={prefix}",
            headers=headers,
        )
        assert legacy_res.status_code == 200, legacy_res.text
        legacy_body = legacy_res.json()
        assert legacy_body.get("ok") is True
        assert "pagination" not in legacy_body

        paged_res = client.get(
            f"/api/v1/settings/organizations?include_inactive=true&page=1&page_size=2&search={prefix}",
            headers=headers,
        )
        assert paged_res.status_code == 200, paged_res.text
        paged_body = paged_res.json()
        assert paged_body.get("ok") is True
        assert paged_body.get("count") == 2
        assert len(paged_body.get("items") or []) == 2
        pagination = paged_body.get("pagination") or {}
        assert pagination.get("total") == 3
        assert pagination.get("page") == 1
        assert pagination.get("page_size") == 2
        assert pagination.get("total_pages") == 2
    finally:
        for org_id in created_ids:
            if org_id > 0:
                cleanup_res = client.post(
                    "/api/v1/settings/organizations/delete",
                    json={"id": org_id, "hard_delete": True},
                    headers=headers,
                )
                assert cleanup_res.status_code == 200, cleanup_res.text


def test_organization_upsert_saves_project_scope_codes() -> None:
    headers = _admin_headers()
    project_code = f"TPRJ{uuid4().hex[:5].upper()}"
    _ensure_block(headers, project_code)
    org_code = f"ORGPRJ{uuid4().hex[:5].upper()}"
    org_id = 0

    try:
        create_res = client.post(
            "/api/v1/settings/organizations/upsert",
            json={
                "code": org_code,
                "name": f"Organization {org_code}",
                "org_type": "contractor",
                "is_active": True,
                "project_codes": [project_code],
            },
            headers=headers,
        )
        assert create_res.status_code == 200, create_res.text
        item = create_res.json().get("item") or {}
        org_id = int(item.get("id") or 0)
        assert item.get("project_codes") == [project_code]
        assert int(item.get("projects_count") or 0) == 1

        list_res = client.get("/api/v1/settings/organizations?include_inactive=true", headers=headers)
        assert list_res.status_code == 200, list_res.text
        row = next((entry for entry in list_res.json().get("items", []) if int(entry.get("id") or 0) == org_id), None)
        assert row is not None
        assert row.get("project_codes") == [project_code]
    finally:
        if org_id > 0:
            cleanup_res = client.post(
                "/api/v1/settings/organizations/delete",
                json={"id": org_id, "hard_delete": True},
                headers=headers,
            )
            assert cleanup_res.status_code == 200, cleanup_res.text


def test_employer_project_scope_must_be_unique_per_project() -> None:
    headers = _admin_headers()
    project_code = f"TEMP{uuid4().hex[:5].upper()}"
    _ensure_block(headers, project_code)
    employer_a_code = f"EMPA{uuid4().hex[:5].upper()}"
    employer_b_code = f"EMPB{uuid4().hex[:5].upper()}"
    contractor_code = f"CONP{uuid4().hex[:5].upper()}"
    created_ids: list[int] = []

    try:
        first_res = client.post(
            "/api/v1/settings/organizations/upsert",
            json={
                "code": employer_a_code,
                "name": f"Employer {employer_a_code}",
                "org_type": "employer",
                "is_active": True,
                "project_codes": [project_code],
            },
            headers=headers,
        )
        assert first_res.status_code == 200, first_res.text
        created_ids.append(int((first_res.json().get("item") or {}).get("id") or 0))

        duplicate_res = client.post(
            "/api/v1/settings/organizations/upsert",
            json={
                "code": employer_b_code,
                "name": f"Employer {employer_b_code}",
                "org_type": "employer",
                "is_active": True,
                "project_codes": [project_code],
            },
            headers=headers,
        )
        assert duplicate_res.status_code == 409, duplicate_res.text
        assert "Employer project already assigned" in duplicate_res.text

        contractor_res = client.post(
            "/api/v1/settings/organizations/upsert",
            json={
                "code": contractor_code,
                "name": f"Contractor {contractor_code}",
                "org_type": "contractor",
                "is_active": True,
                "project_codes": [project_code],
            },
            headers=headers,
        )
        assert contractor_res.status_code == 200, contractor_res.text
        created_ids.append(int((contractor_res.json().get("item") or {}).get("id") or 0))
    finally:
        for org_id in created_ids:
            if org_id > 0:
                cleanup_res = client.post(
                    "/api/v1/settings/organizations/delete",
                    json={"id": org_id, "hard_delete": True},
                    headers=headers,
                )
                assert cleanup_res.status_code == 200, cleanup_res.text
