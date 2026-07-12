from __future__ import annotations

from datetime import datetime, timedelta
from uuid import uuid4

from fastapi.testclient import TestClient

from app.db.models import PowerBiApiToken
from app.db.session import SessionLocal
from app.main import app
from tests.auth_helpers import get_auth_headers
from tests.site_logs_helpers import ensure_project_discipline


client = TestClient(app)


def _admin_headers() -> dict[str, str]:
    return get_auth_headers(client)


def _cleanup_power_bi_tokens(name_prefix: str = "pytest-powerbi") -> None:
    with SessionLocal() as db:
        rows = db.query(PowerBiApiToken).filter(PowerBiApiToken.name.like(f"{name_prefix}%")).all()
        for row in rows:
            db.delete(row)
        db.commit()


def _create_project(headers: dict[str, str], prefix: str = "PBI") -> str:
    code = f"{prefix}{uuid4().hex[:6].upper()}"
    res = client.post(
        "/api/v1/settings/projects/upsert",
        json={"code": code, "name_e": f"Power BI {code}", "is_active": True},
        headers=headers,
    )
    assert res.status_code == 200, res.text
    return code


def _create_admin_site_log(headers: dict[str, str], *, project_code: str, discipline_code: str, summary: str) -> str:
    res = client.post(
        "/api/v1/site-logs/create",
        json={
            "log_type": "DAILY",
            "project_code": project_code,
            "discipline_code": discipline_code,
            "log_date": datetime.utcnow().strftime("%Y-%m-%dT00:00:00"),
            "weather": "CLEAR",
            "summary": summary,
            "manpower_rows": [{"role_code": "PBI", "role_label": summary, "claimed_count": 1, "sort_order": 0}],
        },
        headers=headers,
    )
    assert res.status_code == 200, res.text
    return str(res.json().get("data", {}).get("log_no") or "")


def test_power_bi_token_show_once_read_only_revoke_and_last_used() -> None:
    headers = _admin_headers()
    project_code, _discipline_code = ensure_project_discipline(client, headers)
    _cleanup_power_bi_tokens()

    try:
        mint_res = client.post(
            "/api/v1/settings/power-bi/tokens/mint",
            json={
                "name": "pytest-powerbi-main",
                "allowed_project_codes": [project_code],
                "allowed_report_sections": ["general"],
            },
            headers=headers,
        )
        assert mint_res.status_code == 200, mint_res.text
        minted = mint_res.json()
        token = str(minted.get("token") or "")
        assert token.startswith("pbi_edms_")
        assert minted.get("item", {}).get("token_hint")
        assert "token_hash" not in minted.get("item", {})

        list_res = client.get("/api/v1/settings/power-bi/tokens", headers=headers)
        assert list_res.status_code == 200, list_res.text
        list_text = list_res.text
        assert token not in list_text
        assert "token_hash" not in list_text

        audit_res = client.get(
            "/api/v1/settings/audit-logs?action=power_bi_token.mint&page_size=1",
            headers=headers,
        )
        assert audit_res.status_code == 200, audit_res.text
        assert token not in audit_res.text

        bi_headers = {"Authorization": f"Bearer {token}"}
        csv_res = client.get(
            f"/api/v1/site-logs/reports/table.csv?project_code={project_code}&report_section=general",
            headers=bi_headers,
        )
        assert csv_res.status_code == 200, csv_res.text
        assert "text/csv" in csv_res.headers.get("content-type", "")

        item_id = int(minted.get("item", {}).get("id") or 0)
        assert item_id > 0
        with SessionLocal() as db:
            row = db.query(PowerBiApiToken).filter(PowerBiApiToken.id == item_id).first()
            assert row is not None
            first_last_used = row.last_used_at
        assert first_last_used is not None

        second_csv_res = client.get(
            f"/api/v1/site-logs/reports/table.csv?project_code={project_code}&report_section=general",
            headers=bi_headers,
        )
        assert second_csv_res.status_code == 200, second_csv_res.text
        with SessionLocal() as db:
            row = db.query(PowerBiApiToken).filter(PowerBiApiToken.id == item_id).first()
            assert row is not None
            assert row.last_used_at == first_last_used

        json_res = client.get(
            f"/api/v1/site-logs/reports/table?project_code={project_code}&report_section=general",
            headers=bi_headers,
        )
        assert json_res.status_code == 401, json_res.text

        settings_res = client.get("/api/v1/settings/power-bi/tokens", headers=bi_headers)
        assert settings_res.status_code == 401, settings_res.text

        revoke_res = client.post(f"/api/v1/settings/power-bi/tokens/{item_id}/revoke", headers=headers)
        assert revoke_res.status_code == 200, revoke_res.text

        revoked_csv_res = client.get(
            f"/api/v1/site-logs/reports/table.csv?project_code={project_code}&report_section=general",
            headers=bi_headers,
        )
        assert revoked_csv_res.status_code == 401, revoked_csv_res.text
    finally:
        _cleanup_power_bi_tokens()


def test_power_bi_token_expiry_and_report_section_scope() -> None:
    headers = _admin_headers()
    _cleanup_power_bi_tokens()

    try:
        expired_res = client.post(
            "/api/v1/settings/power-bi/tokens/mint",
            json={
                "name": "pytest-powerbi-expired",
                "expires_at": (datetime.utcnow() - timedelta(days=1)).isoformat(),
            },
            headers=headers,
        )
        assert expired_res.status_code == 200, expired_res.text
        expired_token = str(expired_res.json().get("token") or "")
        expired_csv = client.get(
            "/api/v1/site-logs/reports/table.csv?report_section=general",
            headers={"Authorization": f"Bearer {expired_token}"},
        )
        assert expired_csv.status_code == 401, expired_csv.text

        scoped_res = client.post(
            "/api/v1/settings/power-bi/tokens/mint",
            json={
                "name": "pytest-powerbi-section-scope",
                "allowed_report_sections": ["general"],
            },
            headers=headers,
        )
        assert scoped_res.status_code == 200, scoped_res.text
        scoped_token = str(scoped_res.json().get("token") or "")
        denied_csv = client.get(
            "/api/v1/site-logs/reports/table.csv?report_section=manpower",
            headers={"Authorization": f"Bearer {scoped_token}"},
        )
        assert denied_csv.status_code == 403, denied_csv.text

        denied_payment_csv = client.get(
            "/api/v1/project-control/payment-work-report.csv",
            headers={"Authorization": f"Bearer {scoped_token}"},
        )
        assert denied_payment_csv.status_code == 403, denied_payment_csv.text
    finally:
        _cleanup_power_bi_tokens()


def test_power_bi_token_can_read_correspondence_and_material_report_tables() -> None:
    headers = _admin_headers()
    _cleanup_power_bi_tokens()

    try:
        comm_res = client.post(
            "/api/v1/settings/power-bi/tokens/mint",
            json={
                "name": "pytest-powerbi-comm-table",
                "allowed_report_sections": ["comm_table"],
            },
            headers=headers,
        )
        assert comm_res.status_code == 200, comm_res.text
        comm_item = comm_res.json().get("item", {})
        assert "correspondence:read" in comm_item.get("scopes", [])
        assert comm_item.get("allowed_report_sections") == ["comm_table"]
        comm_token = str(comm_res.json().get("token") or "")

        comm_csv = client.get(
            "/api/v1/correspondence/reports/table.csv?limit=10",
            headers={"Authorization": f"Bearer {comm_token}"},
        )
        assert comm_csv.status_code == 200, comm_csv.text
        assert "text/csv" in comm_csv.headers.get("content-type", "")

        denied_site_log = client.get(
            "/api/v1/site-logs/reports/table.csv?report_section=general",
            headers={"Authorization": f"Bearer {comm_token}"},
        )
        assert denied_site_log.status_code == 403, denied_site_log.text

        material_res = client.post(
            "/api/v1/settings/power-bi/tokens/mint",
            json={
                "name": "pytest-powerbi-material-requests",
                "allowed_report_sections": ["material_requests"],
            },
            headers=headers,
        )
        assert material_res.status_code == 200, material_res.text
        material_item = material_res.json().get("item", {})
        assert "material_requests:read" in material_item.get("scopes", [])
        assert material_item.get("allowed_report_sections") == ["material_requests"]
        material_token = str(material_res.json().get("token") or "")

        material_csv = client.get(
            "/api/v1/material-requests/reports/items.csv?limit=10",
            headers={"Authorization": f"Bearer {material_token}"},
        )
        assert material_csv.status_code == 200, material_csv.text
        assert "text/csv" in material_csv.headers.get("content-type", "")

        estimate_summary_res = client.post(
            "/api/v1/settings/power-bi/tokens/mint",
            json={
                "name": "pytest-powerbi-material-estimates-summary",
                "allowed_report_sections": ["material_estimates_summary"],
            },
            headers=headers,
        )
        assert estimate_summary_res.status_code == 200, estimate_summary_res.text
        estimate_summary_item = estimate_summary_res.json().get("item", {})
        assert "material_requests:read" in estimate_summary_item.get("scopes", [])
        assert estimate_summary_item.get("allowed_report_sections") == ["material_estimates_summary"]
        estimate_summary_token = str(estimate_summary_res.json().get("token") or "")

        estimate_summary_csv = client.get(
            "/api/v1/material-estimates/reports/summary.csv?limit=10",
            headers={"Authorization": f"Bearer {estimate_summary_token}"},
        )
        assert estimate_summary_csv.status_code == 200, estimate_summary_csv.text
        assert "text/csv" in estimate_summary_csv.headers.get("content-type", "")

        payment_res = client.post(
            "/api/v1/settings/power-bi/tokens/mint",
            json={
                "name": "pytest-powerbi-payment-work-report",
                "allowed_report_sections": ["payment_work_report"],
            },
            headers=headers,
        )
        assert payment_res.status_code == 200, payment_res.text
        payment_item = payment_res.json().get("item", {})
        assert "project_control:report_read" in payment_item.get("scopes", [])
        assert payment_item.get("allowed_report_sections") == ["payment_work_report"]
        payment_token = str(payment_res.json().get("token") or "")

        payment_csv = client.get(
            "/api/v1/project-control/payment-work-report.csv",
            headers={"Authorization": f"Bearer {payment_token}"},
        )
        assert payment_csv.status_code == 200, payment_csv.text
        assert "text/csv" in payment_csv.headers.get("content-type", "")
        assert "BOQ Code" in payment_csv.content.decode("utf-8-sig").splitlines()[0]
    finally:
        _cleanup_power_bi_tokens()


def test_power_bi_project_scope_filters_site_log_csv_rows() -> None:
    headers = _admin_headers()
    allowed_project_code, discipline_code = ensure_project_discipline(client, headers)
    denied_project_code = _create_project(headers, "PBIX")
    unique = f"pytest-powerbi-project-scope-{uuid4().hex[:8]}"
    _cleanup_power_bi_tokens()

    allowed_log_no = _create_admin_site_log(
        headers,
        project_code=allowed_project_code,
        discipline_code=discipline_code,
        summary=f"{unique} allowed",
    )
    denied_log_no = _create_admin_site_log(
        headers,
        project_code=denied_project_code,
        discipline_code=discipline_code,
        summary=f"{unique} denied",
    )
    assert allowed_log_no
    assert denied_log_no

    try:
        scoped_res = client.post(
            "/api/v1/settings/power-bi/tokens/mint",
            json={
                "name": "pytest-powerbi-project-scope",
                "allowed_project_codes": [allowed_project_code],
                "allowed_report_sections": ["general"],
            },
            headers=headers,
        )
        assert scoped_res.status_code == 200, scoped_res.text
        token = str(scoped_res.json().get("token") or "")
        bi_headers = {"Authorization": f"Bearer {token}"}

        scoped_csv = client.get(
            f"/api/v1/site-logs/reports/table.csv?report_section=general&search={unique}",
            headers=bi_headers,
        )
        assert scoped_csv.status_code == 200, scoped_csv.text
        scoped_text = scoped_csv.content.decode("utf-8-sig")
        assert allowed_log_no in scoped_text
        assert denied_log_no not in scoped_text

        denied_project_csv = client.get(
            (
                "/api/v1/site-logs/reports/table.csv"
                f"?report_section=general&project_code={denied_project_code}&search={unique}"
            ),
            headers=bi_headers,
        )
        assert denied_project_csv.status_code == 200, denied_project_csv.text
        denied_text = denied_project_csv.content.decode("utf-8-sig")
        assert "log_no" in denied_text.splitlines()[0]
        assert denied_log_no not in denied_text
    finally:
        _cleanup_power_bi_tokens()
