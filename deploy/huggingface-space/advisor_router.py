"""FastAPI router for the Exergy Factor Energy Advisor (/v1/advisor/*)."""

from __future__ import annotations

import os
import threading
import time
from collections import defaultdict, deque
from typing import Any, Literal

from advisor_agent import DEFAULT_MODEL, PUBLIC_MODEL_LABEL, stream_advisor_turn
from advisor_file_tools import MAX_FILE_BYTES
from advisor_release import inspect_release
from advisor_tools import AdvisorToolRegistry
from fastapi import APIRouter, Header, HTTPException, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

router = APIRouter(prefix="/v1/advisor", tags=["advisor"])

_registry_lock = threading.Lock()
_registry: AdvisorToolRegistry | None = None

_rate_lock = threading.Lock()
_rate_buckets: dict[str, deque[float]] = defaultdict(deque)
_last_rate_cleanup = time.monotonic()
MAX_RATE_BUCKETS = int(os.environ.get("ADVISOR_MAX_RATE_BUCKETS", "10000"))
TRUST_PROXY_HOPS = max(0, int(os.environ.get("ADVISOR_TRUST_PROXY_HOPS", "1")))

SERVER_RATE_PER_MIN = int(os.environ.get("ADVISOR_RATE_PER_MIN", "8"))
SERVER_RATE_PER_HOUR = int(os.environ.get("ADVISOR_RATE_PER_HOUR", "40"))
BYOK_RATE_PER_MIN = int(os.environ.get("ADVISOR_BYOK_RATE_PER_MIN", "25"))
BYOK_RATE_PER_HOUR = int(os.environ.get("ADVISOR_BYOK_RATE_PER_HOUR", "150"))
MAX_TOTAL_ATTACHMENT_B64_CHARS = 28_000_000

ALLOWED_MODELS = {
    "meta/muse-ember-1.1",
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


def _attachment_base64_size(value: str | None) -> int:
    encoded = (value or "").strip()
    if encoded.lower().startswith("data:") and "," in encoded:
        encoded = encoded.split(",", 1)[1]
    encoded = "".join(encoded.split())
    return len(encoded.rstrip("=")) * 3 // 4


def _client_ip(request: Request) -> str:
    xff = request.headers.get("x-forwarded-for", "").strip()
    if xff and TRUST_PROXY_HOPS > 0:
        parts = [p.strip() for p in xff.split(",") if p.strip()]
        if parts:
            # Trust only the rightmost proxy-appended hop, not client-controlled leftmost entries.
            idx = max(0, len(parts) - TRUST_PROXY_HOPS)
            return parts[idx]
    return request.client.host if request.client else "unknown"


def _prune_rate_buckets(now: float) -> None:
    global _last_rate_cleanup
    stale = [k for k, q in _rate_buckets.items() if not q or now - q[-1] > 3600.0]
    for k in stale:
        del _rate_buckets[k]
    if len(_rate_buckets) > MAX_RATE_BUCKETS:
        oldest = sorted(_rate_buckets.items(), key=lambda item: item[1][-1] if item[1] else 0.0)
        for k, _ in oldest[: len(_rate_buckets) - MAX_RATE_BUCKETS]:
            del _rate_buckets[k]
    _last_rate_cleanup = now


def _check_rate_limit(ip: str, is_byok: bool) -> None:
    now = time.monotonic()
    per_min = BYOK_RATE_PER_MIN if is_byok else SERVER_RATE_PER_MIN
    per_hr = BYOK_RATE_PER_HOUR if is_byok else SERVER_RATE_PER_HOUR
    key = f"{'byok' if is_byok else 'srv'}:{ip}"
    with _rate_lock:
        if now - _last_rate_cleanup >= 60.0 or len(_rate_buckets) > MAX_RATE_BUCKETS:
            _prune_rate_buckets(now)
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
                detail=f"Hourly limit reached ({per_hr} requests/hour). Please try again later.",
            )
        q.append(now)


@router.get("/status")
def advisor_status(response: Response) -> dict[str, Any]:
    reg = get_registry()
    has_server_key = bool(os.environ.get("OPENROUTER_API_KEY", "").strip())
    catalog = reg.public_catalog()
    readiness = inspect_release(catalog, has_server_key)
    response.status_code = 200 if readiness["ok"] else 503
    response.headers["Cache-Control"] = "no-store"
    return {
        "service": "exergy-factor-energy-advisor",
        "model": PUBLIC_MODEL_LABEL,
        "available_models": [PUBLIC_MODEL_LABEL],
        "server_key_configured": has_server_key,
        "byok_supported": True,
        "browser_uses_server_key": True,
        "file_uploads_supported": True,
        "scanned_pdf_vision_supported": True,
        "file_downloads_supported": True,
        "rate_limits": {
            "server_key_per_minute": SERVER_RATE_PER_MIN,
            "server_key_per_hour": SERVER_RATE_PER_HOUR,
            "byok_per_minute": BYOK_RATE_PER_MIN,
            "byok_per_hour": BYOK_RATE_PER_HOUR,
        },
        "attachment_limits": {
            "max_attachment_files": 8,
            "max_workspace_files": 16,
            "max_file_bytes": MAX_FILE_BYTES,
            "max_total_base64_chars": MAX_TOTAL_ATTACHMENT_B64_CHARS,
        },
        **catalog,
        **readiness,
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
    total_b64 = sum(
        len(a.content_base64 or "") for a in [*payload.attachments, *payload.workspace_files]
    )
    if total_b64 > MAX_TOTAL_ATTACHMENT_B64_CHARS:
        raise HTTPException(
            status_code=413,
            detail="Combined attachments and workspace files exceed the upload limit. Remove or compress large files.",
        )
    if any(
        _attachment_base64_size(a.content_base64) > MAX_FILE_BYTES
        for a in [*payload.attachments, *payload.workspace_files]
    ):
        raise HTTPException(status_code=413, detail="An attachment exceeds the 10 MiB file limit.")
    if not api_key:
        raise HTTPException(
            status_code=503,
            detail="Energy Advisor chat is temporarily unavailable. Please try again later.",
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
