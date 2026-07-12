from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import requests

from app.core.config import settings


class AiChatConfigurationError(RuntimeError):
    pass


class AiChatUpstreamError(RuntimeError):
    pass


def _clean_text(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _chat_completions_url(base_url: str) -> str:
    raw = str(base_url or "").strip().rstrip("/")
    if not raw:
        return ""
    parts = urlsplit(raw)
    if not parts.scheme or not parts.netloc:
        return raw
    path = str(parts.path or "").rstrip("/")
    if path.endswith("/chat/completions"):
        target_path = path
    elif path.endswith("/v1"):
        target_path = f"{path}/chat/completions"
    else:
        target_path = f"{path}/v1/chat/completions"
    return urlunsplit((parts.scheme, parts.netloc, target_path, "", ""))


def ai_chat_status() -> dict[str, Any]:
    enabled = bool(getattr(settings, "AI_CHAT_ENABLED", False))
    base_url = str(getattr(settings, "AI_CHAT_BASE_URL", "") or "").strip()
    model = str(getattr(settings, "AI_CHAT_MODEL", "") or "").strip()
    configured = bool(enabled and base_url and model)
    missing = []
    if not enabled:
        missing.append("AI_CHAT_ENABLED")
    if not base_url:
        missing.append("AI_CHAT_BASE_URL")
    if not model:
        missing.append("AI_CHAT_MODEL")
    return {
        "enabled": enabled,
        "configured": configured,
        "model": model,
        "missing": missing,
    }


def ensure_ai_chat_ready() -> None:
    status = ai_chat_status()
    if not status["configured"]:
        missing = ", ".join(status["missing"])
        raise AiChatConfigurationError(f"AI chat is not configured. Missing: {missing}")


def _extract_reply(payload: dict[str, Any]) -> str:
    choices = payload.get("choices")
    if isinstance(choices, list) and choices:
        first = choices[0] if isinstance(choices[0], dict) else {}
        message = first.get("message") if isinstance(first, dict) else None
        if isinstance(message, dict):
            content = message.get("content")
            if isinstance(content, str) and content.strip():
                return content.strip()
            if isinstance(content, list):
                parts = []
                for item in content:
                    if isinstance(item, dict):
                        text = item.get("text") or item.get("content")
                        if text:
                            parts.append(str(text))
                if parts:
                    return "\n".join(parts).strip()
        text = first.get("text") if isinstance(first, dict) else None
        if isinstance(text, str) and text.strip():
            return text.strip()

    output_text = payload.get("output_text")
    if isinstance(output_text, str) and output_text.strip():
        return output_text.strip()

    reply = payload.get("reply") or payload.get("message")
    if isinstance(reply, str) and reply.strip():
        return reply.strip()
    if isinstance(reply, dict):
        content = reply.get("content")
        if isinstance(content, str) and content.strip():
            return content.strip()

    raise AiChatUpstreamError("AI response did not include a readable reply.")


def _extract_conversation_id(payload: dict[str, Any], fallback: str | None) -> str | None:
    for key in ("conversation_id", "thread_id", "chat_id"):
        value = str(payload.get(key) or "").strip()
        if value:
            return value
    return str(fallback or "").strip() or None


def send_ai_chat_message(message: str, *, conversation_id: str | None = None) -> dict[str, Any]:
    ensure_ai_chat_ready()

    prompt = str(message or "").strip()
    if not prompt:
        raise AiChatConfigurationError("Message is empty.")

    base_url = str(settings.AI_CHAT_BASE_URL or "").strip()
    api_key = str(settings.AI_CHAT_API_KEY or "").strip()
    model = str(settings.AI_CHAT_MODEL or "").strip()
    timeout = max(1, int(settings.AI_CHAT_TIMEOUT_SECONDS or 60))
    url = _chat_completions_url(base_url)

    headers = {"Accept": "application/json", "Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    payload: dict[str, Any] = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
    }
    if conversation_id:
        payload["conversation_id"] = str(conversation_id).strip()

    try:
        response = requests.post(url, headers=headers, json=payload, timeout=timeout)
    except requests.Timeout as exc:
        raise AiChatUpstreamError("AI chat request timed out.") from exc
    except requests.RequestException as exc:
        raise AiChatUpstreamError("AI chat service is unreachable.") from exc

    if response.status_code >= 400:
        detail = _clean_text(getattr(response, "text", ""))[:500]
        message_text = f"AI chat service returned HTTP {response.status_code}."
        if detail:
            message_text = f"{message_text} {detail}"
        raise AiChatUpstreamError(message_text)

    try:
        body = response.json() if response.content else {}
    except ValueError as exc:
        raise AiChatUpstreamError("AI chat service returned invalid JSON.") from exc
    if not isinstance(body, dict):
        raise AiChatUpstreamError("AI chat service returned an invalid response.")

    return {
        "reply": _extract_reply(body),
        "conversation_id": _extract_conversation_id(body, conversation_id),
    }
