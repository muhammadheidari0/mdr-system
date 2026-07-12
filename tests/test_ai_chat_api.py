from __future__ import annotations

from copy import deepcopy
from uuid import uuid4

from fastapi.testclient import TestClient

from app.core.config import settings
from app.main import app
from tests.site_logs_helpers import (
    admin_headers,
    create_scoped_user_and_login,
    ensure_project_discipline,
)


client = TestClient(app)


def _get_matrix(admin: dict[str, str], category: str) -> dict:
    res = client.get(f"/api/v1/settings/permissions/matrix?category={category}", headers=admin)
    assert res.status_code == 200, res.text
    return res.json()


def _save_matrix(admin: dict[str, str], category: str, matrix: dict) -> None:
    res = client.post(
        f"/api/v1/settings/permissions/matrix?category={category}",
        json={"matrix": matrix},
        headers=admin,
    )
    assert res.status_code == 200, res.text


def _contractor_user(admin: dict[str, str]) -> dict:
    project_code, discipline_code = ensure_project_discipline(client, admin)
    return create_scoped_user_and_login(
        client,
        admin,
        org_type="contractor",
        project_code=project_code,
        discipline_code=discipline_code,
        email_prefix=f"ai_chat_{uuid4().hex[:6]}",
        role="user",
        organization_role="user",
    )


def test_ai_chat_requires_permission() -> None:
    admin = admin_headers(client)
    user = _contractor_user(admin)

    res = client.post(
        "/api/v1/ai-chat/messages",
        json={"message": "hello"},
        headers=user["headers"],  # type: ignore[arg-type]
    )
    assert res.status_code == 403


def test_ai_chat_permission_capability_and_message_proxy(monkeypatch) -> None:
    admin = admin_headers(client)
    payload = _get_matrix(admin, "contractor")
    original = deepcopy(payload.get("matrix") or {})
    modified = deepcopy(original)
    modified.setdefault("user", {})
    modified["user"]["ai_chat:use"] = True
    _save_matrix(admin, "contractor", modified)

    try:
        user = _contractor_user(admin)
        nav_res = client.get("/api/v1/auth/navigation", headers=user["headers"])  # type: ignore[arg-type]
        assert nav_res.status_code == 200, nav_res.text
        assert nav_res.json().get("capabilities", {}).get("ai_chat:use") is True

        monkeypatch.setattr(settings, "AI_CHAT_ENABLED", True)
        monkeypatch.setattr(settings, "AI_CHAT_BASE_URL", "https://ai.example.test/v1")
        monkeypatch.setattr(settings, "AI_CHAT_API_KEY", "secret")
        monkeypatch.setattr(settings, "AI_CHAT_MODEL", "test-model")
        monkeypatch.setattr(settings, "AI_CHAT_TIMEOUT_SECONDS", 7)

        calls: list[dict] = []

        class FakeResponse:
            status_code = 200
            text = ""
            content = b"{}"

            def json(self):
                return {
                    "conversation_id": "conv-1",
                    "choices": [{"message": {"content": "mock reply"}}],
                }

        def fake_post(url, **kwargs):
            calls.append({"url": url, **kwargs})
            return FakeResponse()

        monkeypatch.setattr("app.services.ai_chat.requests.post", fake_post)

        res = client.post(
            "/api/v1/ai-chat/messages",
            json={"message": "hello", "conversation_id": "conv-0"},
            headers=user["headers"],  # type: ignore[arg-type]
        )
        assert res.status_code == 200, res.text
        assert res.json() == {"ok": True, "reply": "mock reply", "conversation_id": "conv-1"}
        assert calls
        assert calls[0]["url"] == "https://ai.example.test/v1/chat/completions"
        assert calls[0]["headers"]["Authorization"] == "Bearer secret"
        assert calls[0]["json"]["model"] == "test-model"
        assert calls[0]["json"]["conversation_id"] == "conv-0"
    finally:
        _save_matrix(admin, "contractor", original)


def test_ai_chat_reports_incomplete_configuration(monkeypatch) -> None:
    admin = admin_headers(client)
    payload = _get_matrix(admin, "contractor")
    original = deepcopy(payload.get("matrix") or {})
    modified = deepcopy(original)
    modified.setdefault("user", {})
    modified["user"]["ai_chat:use"] = True
    _save_matrix(admin, "contractor", modified)

    try:
        monkeypatch.setattr(settings, "AI_CHAT_ENABLED", False)
        monkeypatch.setattr(settings, "AI_CHAT_BASE_URL", "")
        monkeypatch.setattr(settings, "AI_CHAT_MODEL", "")

        user = _contractor_user(admin)
        res = client.post(
            "/api/v1/ai-chat/messages",
            json={"message": "hello"},
            headers=user["headers"],  # type: ignore[arg-type]
        )
        assert res.status_code == 503
        assert "AI chat is not configured" in res.text
    finally:
        _save_matrix(admin, "contractor", original)
