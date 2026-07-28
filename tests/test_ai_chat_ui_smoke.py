from __future__ import annotations

from pathlib import Path


def test_ai_chat_shell_assets_are_wired() -> None:
    base_dir = Path(__file__).resolve().parents[1]
    template = (base_dir / "templates" / "base.html").read_text(encoding="utf-8")
    loader = (base_dir / "frontend" / "src" / "legacy_runtime" / "loaders" / "main_shell.ts").read_text(
        encoding="utf-8"
    )
    client = (base_dir / "frontend" / "src" / "legacy_runtime" / "views" / "ai_chat.ts").read_text(
        encoding="utf-8"
    )
    css = (base_dir / "static" / "css" / "views.css").read_text(encoding="utf-8")

    assert 'id="ai-chat-fab-container"' in template
    assert 'id="ai-chat-panel"' in template
    assert 'import "../views/ai_chat"' in loader
    assert "ai_chat:use" in client
    assert "/api/v1/ai-chat/messages" in client
    assert ".ai-chat-panel" in css
    assert "left: 20px" in css
