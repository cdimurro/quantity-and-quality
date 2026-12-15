"""FastAPI router for the Exergy Factor Energy Advisor (/v1/advisor/*)."""

from __future__ import annotations

import os
import threading
import time
from collections import defaultdict, deque
from typing import Any, Literal

from advisor_agent import DEFAULT_MODEL, PUBLIC_MODEL_LABEL, stream_advisor_turn
from advisor_tools import AdvisorToolRegistry
from fastapi import APIRouter, Header, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

router = APIRouter(prefix="/v1/advisor", tags=["advisor"])

_registry_lock = threading.Lock()
_registry: AdvisorToolRegistry | None = None

_rate_lock = threading.Lock()
_rate_buckets: dict[str, deque[float]] = defaultdict(deque)

SERVER_RATE_PER_MIN = int(os.environ.get("ADVISOR_RATE_PER_MIN", "8"))
SERVER_RATE_PER_HOUR = int(os.environ.get("ADVISOR_RATE_PER_HOUR", "40"))
BYOK_RATE_PER_MIN = int(os.environ.get("ADVISOR_BYOK_RATE_PER_MIN", "25"))
BYOK_RATE_PER_HOUR = int(os.environ.get("ADVISOR_BYOK_RATE_PER_HOUR", "150"))
MAX_TOTAL_ATTACHMENT_B64_CHARS = 28_000_000

ALLOWED_MODELS = {
    "meta/muse-ember-1.1:free",
    "meta/muse-ember",
    "meta/muse-spark-open",
}


def get_registry() -> AdvisorToolRegistry:
    global _registry
    with _registry_lock:
        if _registry is None:
            _registry = AdvisorToolRegistry()
        return _registry


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(..., min_length=1, max_length=24_000)


class AttachmentPayload(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    mime_type: str = Field(default="application/octet-stream", max_length=160)
    content_base64: str | None = Field(default=None, max_length=14_000_000)
    text: str | None = Field(default=None, max_length=500_000)


class AdvisorChatRequest(BaseModel):
    messages: list[ChatMessage] = Field(..., min_length=1, max_length=40)
    attachments: list[AttachmentPayload] = Field(default_factory=list, max_length=8)
    workspace_files: list[AttachmentPayload] = Field(default_factory=list, max_length=16)
    model: str | None = None
    reasoning_effort: Literal["low", "medium", "high"] | None = None


def _client_ip(request: Request) -> str:
    xff = request.headers.get("x-forwarded-for", "").strip()
    if xff:
        return xff.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def _check_rate_limit(ip: str, is_byok: bool) -> None:
    now = time.monotonic()
    per_min = BYOK_RATE_PER_MIN if is_byok else SERVER_RATE_PER_MIN
    per_hr = BYOK_RATE_PER_HOUR if is_byok else SERVER_RATE_PER_HOUR
    key = f"{'byok' if is_byok else 'srv'}:{ip}"
    with _rate_lock:
        q = _rate_buckets[key]
        while q and now - q[0] > 3600.0:
            q.popleft()
        recent_min = sum(1 for ts in q if now - ts <= 60.0)
        if recent_min >= per_min:
            raise HTTPException(
                status_code=429,
                detail=f"Rate limit exceeded ({per_min} requests/minute). Please wait a moment and retry.",
            )
        if len(q) >= per_hr:
            raise HTTPException(
                status_code=429,
                detail=f"Hourly limit reached ({per_hr} requests/hour). Add your own OpenRouter API key in Settings for higher limits.",
            )
        q.append(now)


@router.get("/status")
def advisor_status() -> dict[str, Any]:
    reg = get_registry()
    has_server_key = bool(os.environ.get("OPENROUTER_API_KEY", "").strip())
    return {
        "ok": True,
        "service": "exergy-factor-energy-advisor",
        "model": PUBLIC_MODEL_LABEL,
        "available_models": [PUBLIC_MODEL_LABEL],
        "server_key_configured": has_server_key,
        "byok_supported": True,
        "file_uploads_supported": True,
        "scanned_pdf_vision_supported": True,
        "file_downloads_supported": True,
        "rate_limits": {
            "server_key_per_minute": SERVER_RATE_PER_MIN,
            "server_key_per_hour": SERVER_RATE_PER_HOUR,
            "byok_per_minute": BYOK_RATE_PER_MIN,
            "byok_per_hour": BYOK_RATE_PER_HOUR,
        },
        **reg.public_catalog(),
    }


@router.post("/chat")
async def advisor_chat(
    payload: AdvisorChatRequest,
    request: Request,
    authorization: str | None = Header(default=None, alias="Authorization"),
    x_openrouter_key: str | None = Header(default=None, alias="X-OpenRouter-Key"),
) -> StreamingResponse:
    bearer = ""
    if authorization and authorization.lower().startswith("bearer "):
        bearer = authorization[7:].strip()
    byok = (bearer or x_openrouter_key or "").strip()
    server_key = os.environ.get("OPENROUTER_API_KEY", "").strip()
    api_key = byok or server_key
    if not api_key:
        raise HTTPException(
            status_code=503,
            detail="No OpenRouter API key is configured on this server yet. Add your own OpenRouter key in Settings to chat immediately.",
        )

    total_b64 = sum(
        len(a.content_base64 or "") for a in [*payload.attachments, *payload.workspace_files]
    )
    if total_b64 > MAX_TOTAL_ATTACHMENT_B64_CHARS:
        raise HTTPException(
            status_code=413,
            detail="Combined attachment size exceeds the 20 MB request limit. Remove or compress large files.",
        )

    is_byok = bool(byok)
    _check_rate_limit(_client_ip(request), is_byok=is_byok)

    chosen_model = (payload.model or DEFAULT_MODEL).strip()
    if not is_byok and chosen_model not in ALLOWED_MODELS and chosen_model != DEFAULT_MODEL:
        chosen_model = DEFAULT_MODEL

    messages = [{"role": m.role, "content": m.content} for m in payload.messages]
    attachments = [a.model_dump() for a in payload.attachments]
    workspace_files = [w.model_dump() for w in payload.workspace_files]
    reg = get_registry()

    return StreamingResponse(
        stream_advisor_turn(
            registry=reg,
            messages=messages,
            api_key=api_key,
            model=chosen_model,
            reasoning_effort=payload.reasoning_effort,
            attachments=attachments,
            workspace_files=workspace_files,
        ),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
