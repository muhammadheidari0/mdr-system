from __future__ import annotations

from uuid import uuid4

from fastapi.testclient import TestClient

from app.main import app
from tests.auth_helpers import get_auth_headers, get_test_admin_credentials

client = TestClient(app)


def test_change_password_returns_400_for_password_over_72_bytes() -> None:
    headers = get_auth_headers(client)
    _, current_password = get_test_admin_credentials()
    too_long = "a" * 73

    response = client.post(
        "/api/v1/auth/change-password",
        headers={**headers, "Content-Type": "application/json"},
        json={
            "current_password": current_password,
            "new_password": too_long,
        },
    )
    assert response.status_code == 400, response.text
    detail = str(response.json().get("detail") or "")
    assert "72-byte" in detail


def test_create_user_returns_400_for_password_over_72_bytes() -> None:
    headers = get_auth_headers(client)
    response = client.post(
        "/api/v1/users/",
        headers={**headers, "Content-Type": "application/json"},
        json={
            "email": "long-password-user@example.com",
            "full_name": "Long Password User",
            "password": "a" * 73,
            "role": "user",
            "organization_role": "viewer",
            "is_active": True,
        },
    )
    assert response.status_code == 400, response.text
    detail = str(response.json().get("detail") or "")
    assert "72-byte" in detail


def _login(email: str, password: str):
    return client.post(
        "/api/v1/auth/login",
        data={"username": email, "password": password},
        headers={"content-type": "application/x-www-form-urlencoded"},
    )


def _create_test_org(headers: dict[str, str]) -> int:
    code = f"PWORG{uuid4().hex[:6].upper()}"
    response = client.post(
        "/api/v1/settings/organizations/upsert",
        headers=headers,
        json={
            "code": code,
            "name": f"Password Test {code}",
            "org_type": "contractor",
            "is_active": True,
        },
    )
    assert response.status_code == 200, response.text
    return int((response.json().get("item") or {}).get("id") or 0)


def _create_password_test_user(headers: dict[str, str], *, org_id: int, password: str) -> tuple[int, str]:
    email = f"password-{uuid4().hex[:8]}@example.test"
    response = client.post(
        "/api/v1/users/",
        headers={**headers, "Content-Type": "application/json"},
        json={
            "email": email,
            "full_name": "Password Edit User",
            "password": password,
            "role": "user",
            "organization_id": org_id,
            "organization_role": "viewer",
            "is_active": True,
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert password not in response.text
    return int(body["id"]), email


def _cleanup_user_and_org(headers: dict[str, str], *, user_id: int | None, org_id: int | None) -> None:
    if user_id:
        client.delete(f"/api/v1/users/{user_id}", headers=headers)
    if org_id:
        client.post(
            "/api/v1/settings/organizations/delete",
            headers=headers,
            json={"id": org_id, "hard_delete": True},
        )


def test_update_user_without_password_keeps_existing_password() -> None:
    headers = get_auth_headers(client)
    org_id = _create_test_org(headers)
    user_id = None
    original_password = "KeepPass#123"
    try:
        user_id, email = _create_password_test_user(headers, org_id=org_id, password=original_password)

        response = client.put(
            f"/api/v1/users/{user_id}",
            headers={**headers, "Content-Type": "application/json"},
            json={"full_name": "Password Unchanged User", "is_active": True},
        )
        assert response.status_code == 200, response.text
        assert original_password not in response.text
        assert "hashed_password" not in response.text.lower()

        login_response = _login(email, original_password)
        assert login_response.status_code == 200, login_response.text
    finally:
        _cleanup_user_and_org(headers, user_id=user_id, org_id=org_id)


def test_update_user_with_new_password_replaces_old_password() -> None:
    headers = get_auth_headers(client)
    org_id = _create_test_org(headers)
    user_id = None
    old_password = "OldPass#123"
    new_password = "NewPass#456"
    try:
        user_id, email = _create_password_test_user(headers, org_id=org_id, password=old_password)

        response = client.put(
            f"/api/v1/users/{user_id}",
            headers={**headers, "Content-Type": "application/json"},
            json={"full_name": "Password Changed User", "password": new_password, "is_active": True},
        )
        assert response.status_code == 200, response.text
        assert new_password not in response.text

        old_login = _login(email, old_password)
        assert old_login.status_code == 401, old_login.text
        new_login = _login(email, new_password)
        assert new_login.status_code == 200, new_login.text
    finally:
        _cleanup_user_and_org(headers, user_id=user_id, org_id=org_id)


def test_update_user_returns_400_for_password_over_72_bytes() -> None:
    headers = get_auth_headers(client)
    org_id = _create_test_org(headers)
    user_id = None
    try:
        user_id, _email = _create_password_test_user(headers, org_id=org_id, password="ValidPass#123")
        response = client.put(
            f"/api/v1/users/{user_id}",
            headers={**headers, "Content-Type": "application/json"},
            json={"password": "a" * 73, "is_active": True},
        )
        assert response.status_code == 400, response.text
        detail = str(response.json().get("detail") or "")
        assert "72-byte" in detail
    finally:
        _cleanup_user_and_org(headers, user_id=user_id, org_id=org_id)
