from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.api.dependencies import User, require_permission
from app.services.ai_chat import (
    AiChatConfigurationError,
    AiChatUpstreamError,
    ai_chat_status,
    send_ai_chat_message,
)


router = APIRouter(prefix="/ai-chat", tags=["AI Chat"])


class AiChatMessageIn(BaseModel):
    message: str = Field(..., min_length=1, max_length=12000)
    conversation_id: str | None = Field(default=None, max_length=256)


class AiChatMessageOut(BaseModel):
    ok: bool = True
    reply: str
    conversation_id: str | None = None


@router.get("/status")
def get_ai_chat_status(
    user: User = Depends(require_permission("ai_chat:use")),
):
    status = ai_chat_status()
    return {
        "ok": True,
        **status,
    }


@router.post("/messages", response_model=AiChatMessageOut)
def post_ai_chat_message(
    payload: AiChatMessageIn,
    user: User = Depends(require_permission("ai_chat:use")),
):
    if not str(payload.message or "").strip():
        raise HTTPException(status_code=400, detail="Message is empty.")

    try:
        result = send_ai_chat_message(
            payload.message,
            conversation_id=payload.conversation_id,
        )
    except AiChatConfigurationError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except AiChatUpstreamError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    return {
        "ok": True,
        "reply": result["reply"],
        "conversation_id": result.get("conversation_id"),
    }
