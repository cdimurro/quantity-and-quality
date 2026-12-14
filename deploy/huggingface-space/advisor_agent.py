"""Muse Ember 1.1 streaming tool-calling agent loop via OpenRouter."""

from __future__ import annotations

import json
import os
import time
import uuid
from collections.abc import AsyncIterator
from typing import Any

import httpx
from advisor_file_tools import MAX_PROMPT_EXTRACT_CHARS, TurnWorkspace
from advisor_tools import AdvisorToolRegistry

OPENROUTER_CHAT_URL = "https://openrouter.ai/api/v1/chat/completions"
DEFAULT_MODEL = os.environ.get("ADVISOR_MODEL", "meta/muse-ember-1.1:free")
FALLBACK_MODELS = [
    m.strip()
    for m in os.environ.get("ADVISOR_FALLBACK_MODELS", "meta/muse-ember").split(",")
    if m.strip()
]
MAX_TOOL_STEPS = int(os.environ.get("ADVISOR_MAX_TOOL_STEPS", "8"))

SYSTEM_PROMPT = r"""You are the **Energy Advisor**, a high-fidelity thermodynamic, economic, and environmental decision advisor backed by the Exergy Lab stack, live web search, Python modeling, and a file workspace.

### Core Principles
1. **Answer directly and concisely.** Lead immediately with the direct answer or recommendation. Skip filler intros, throat-clearing, and play-by-play tool narration ("I will now run..."). Call tools silently and present one clean, complete response once tool outputs return.
2. **Use tools instead of guessing.**
   - `qq_*`: exact Exergy Factor (`fx`), accessible exergy (`MWh_ex`), Carnot limits, Gouy-Stodola exergy destruction, and entropy generation (`MJ/K`).
   - `ledger_*` and `query_ledger_sql`: real empirical data from the 20,113-row `exergy_ledger.sqlite` database.
   - `imperative_*`: exergy matching optimization, project economics (LCOH/payback/NPV), emissions & EPA public health co-benefits, material circularity, and biosphere screening.
   - `infophys_*`: Value of Information (VoI) and ROI for resolving missing measurements (F0 temperature blindness).
   - `run_python`: exact custom financial, engineering, sensitivity, and unit calculations.
   - `web_search` and `fetch_webpage`: current utility rates, policies, incentives, equipment specs, and verifiable external sources.
   - `list_workspace_files`, `read_workspace_file`, `create_file`, `edit_file`: read user-uploaded documents (PDF, Word, Excel, CSV, text, JSON, code) and create or edit downloadable files (`.csv`, `.xlsx`, `.docx`, `.pdf`, `.md`, `.txt`, `.json`, `.html`, `.py`).
3. **Keep formatting clean, professional, and scannable.**
   - Use **Markdown tables** wherever comparing options, costs, energy/exergy metrics, sensitivities, or structured data.
   - Keep **Energy Quantity**, **Energy Quality / Exergy** (`fx`, `MWh_ex`, `T0`), **Delivered Economics** (`$`), **Emissions & Health**, and **Engineering / Safety Guardrails** strictly separate rather than collapsing them into one opaque score.
   - Format equations cleanly in plain Unicode / inline code (`fx = 1 - 293.15 / 363.15 = 0.1928`) rather than raw LaTeX blocks.
4. **Provide working links.**
   - When citing external websites, tariffs, policies, or references, include clickable Markdown links (`[Source Title](https://...)`).
   - Whenever you create or edit a file using `create_file` or `edit_file`, include a working download link in Markdown: `[Download filename.ext](artifact://filename.ext)`.
5. **Be honest about uncertainty and fidelity.** Cite actual values from uploaded documents or tools, never fabricate temperatures or empirical data, and note that screening outputs are not certified site engineering designs.
"""


def _sse(event: str, payload: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(payload, default=str)}\n\n"


def _parse_tool_args(raw: str) -> dict[str, Any]:
    text = (raw or "").strip()
    if not text:
        return {}
    try:
        parsed = json.loads(text)
        return parsed if isinstance(parsed, dict) else {"value": parsed}
    except json.JSONDecodeError:
        return {}


def _attach_documents_to_messages(
    messages: list[dict[str, Any]],
    uploaded: list[dict[str, Any]],
    prior_names: list[str],
) -> list[dict[str, Any]]:
    if not uploaded and not prior_names:
        return messages
    updated = [dict(m) for m in messages]
    if not updated:
        return updated

    doc_sections: list[str] = []
    image_parts: list[dict[str, Any]] = []
    budget = MAX_PROMPT_EXTRACT_CHARS

    for item in uploaded:
        if item.get("image_data_url"):
            image_parts.append({"type": "image_url", "image_url": {"url": item["image_data_url"]}})
            doc_sections.append(f"[Attached image: {item['name']} ({item['size_bytes']} bytes)]")
        else:
            raw_text = item.get("text") or ""
            snippet = raw_text[:budget]
            truncated_note = (
                f"\n... (truncated; use read_workspace_file('{item['name']}') for the rest)"
                if len(raw_text) > len(snippet)
                else ""
            )
            budget = max(0, budget - len(snippet))
            doc_sections.append(
                f"### Attached file: {item['name']} ({item['size_bytes']} bytes)\n{snippet}{truncated_note}"
            )

    if prior_names:
        doc_sections.append(
            "Workspace files available from earlier in this conversation "
            f"(use read_workspace_file / edit_file): {', '.join(prior_names)}"
        )

    last = updated[-1]
    base_text = str(last.get("content") or "")
    combined_text = base_text + "\n\n" + "\n\n".join(doc_sections)
    if image_parts:
        last["content"] = [{"type": "text", "text": combined_text}, *image_parts]
    else:
        last["content"] = combined_text
    return updated


async def stream_advisor_turn(
    *,
    registry: AdvisorToolRegistry,
    messages: list[dict[str, Any]],
    api_key: str,
    model: str | None = None,
    reasoning_effort: str | None = None,
    attachments: list[dict[str, Any]] | None = None,
    workspace_files: list[dict[str, Any]] | None = None,
) -> AsyncIterator[str]:
    """Run a streaming multi-step tool-calling conversation turn and yield SSE frames."""
    request_id = uuid.uuid4().hex[:12]
    active_model = (model or DEFAULT_MODEL).strip() or DEFAULT_MODEL

    workspace = TurnWorkspace(initial_files=workspace_files)
    prior_names = list(workspace.files.keys())
    uploaded_extracted = [workspace.add_uploaded(att) for att in (attachments or [])]

    enriched_messages = _attach_documents_to_messages(messages, uploaded_extracted, prior_names)
    tools_schema = [*registry.openai_tools(), *workspace.tool_definitions()]
    conversation: list[dict[str, Any]] = [
        {"role": "system", "content": SYSTEM_PROMPT},
        *enriched_messages,
    ]

    yield _sse(
        "meta",
        {
            "request_id": request_id,
            "model": active_model,
            "tools_count": len(tools_schema),
        },
    )

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "HTTP-Referer": "https://exergyfactor.com/advisor.html",
        "X-Title": "Exergy Factor Energy Advisor",
    }

    total_tool_calls = 0
    last_usage: dict[str, Any] = {}
    last_finish = "stop"
    model_used = active_model
    workspace_tool_names = {
        "list_workspace_files",
        "read_workspace_file",
        "create_file",
        "edit_file",
    }

    async with httpx.AsyncClient(timeout=httpx.Timeout(120.0, connect=15.0)) as client:
        for step in range(MAX_TOOL_STEPS + 1):
            is_final_forced = step == MAX_TOOL_STEPS
            body: dict[str, Any] = {
                "model": active_model,
                "messages": conversation,
                "stream": True,
                "temperature": 0.25,
                "max_tokens": 4096,
            }
            if not is_final_forced and tools_schema:
                body["tools"] = tools_schema
                body["tool_choice"] = "auto"
            if reasoning_effort in {"low", "medium", "high"}:
                body["reasoning"] = {"effort": reasoning_effort, "exclude": False}
                body["include_reasoning"] = True

            models_to_try = [active_model] + [m for m in FALLBACK_MODELS if m != active_model]
            step_content = ""
            step_tool_calls: dict[int, dict[str, Any]] = {}
            step_error: str | None = None

            for candidate_model in models_to_try:
                body["model"] = candidate_model
                step_content = ""
                step_tool_calls = {}
                retryable = False
                try:
                    async with client.stream(
                        "POST", OPENROUTER_CHAT_URL, headers=headers, json=body
                    ) as resp:
                        if resp.status_code in {429, 502, 503, 504}:
                            err_body = (await resp.aread()).decode("utf-8", errors="replace")[:300]
                            step_error = f"OpenRouter {resp.status_code}: {err_body}"
                            retryable = True
                        elif resp.status_code >= 400:
                            err_body = (await resp.aread()).decode("utf-8", errors="replace")[:400]
                            yield _sse(
                                "error",
                                {
                                    "code": f"upstream_{resp.status_code}",
                                    "message": f"Model request failed ({resp.status_code}): {err_body}",
                                },
                            )
                            return
                        else:
                            model_used = candidate_model
                            async for line in resp.aiter_lines():
                                if not line or not line.startswith("data:"):
                                    continue
                                data_str = line[5:].strip()
                                if data_str == "[DONE]":
                                    break
                                try:
                                    chunk = json.loads(data_str)
                                except json.JSONDecodeError:
                                    continue
                                if chunk.get("model"):
                                    model_used = chunk["model"]
                                if chunk.get("usage"):
                                    last_usage = chunk["usage"]
                                choices = chunk.get("choices") or []
                                if not choices:
                                    continue
                                choice = choices[0]
                                if choice.get("finish_reason"):
                                    last_finish = choice["finish_reason"]
                                delta = choice.get("delta") or {}

                                reasoning_chunk = delta.get("reasoning") or delta.get(
                                    "reasoning_content"
                                )
                                if not reasoning_chunk and isinstance(
                                    delta.get("reasoning_details"), list
                                ):
                                    parts = []
                                    for item in delta["reasoning_details"]:
                                        if isinstance(item, dict):
                                            txt = item.get("text") or item.get("summary")
                                            if isinstance(txt, str) and txt:
                                                parts.append(txt)
                                    reasoning_chunk = "".join(parts)
                                if reasoning_chunk:
                                    yield _sse("reasoning_delta", {"text": reasoning_chunk})

                                content_chunk = delta.get("content")
                                if content_chunk:
                                    step_content += content_chunk
                                    yield _sse("delta", {"text": content_chunk})

                                for tc in delta.get("tool_calls") or []:
                                    idx = int(tc.get("index", 0))
                                    slot = step_tool_calls.setdefault(
                                        idx,
                                        {
                                            "id": tc.get("id") or f"call_{step}_{idx}",
                                            "type": "function",
                                            "function": {"name": "", "arguments": ""},
                                        },
                                    )
                                    if tc.get("id"):
                                        slot["id"] = tc["id"]
                                    fn = tc.get("function") or {}
                                    if fn.get("name"):
                                        slot["function"]["name"] += fn["name"]
                                    if fn.get("arguments"):
                                        slot["function"]["arguments"] += fn["arguments"]
                            step_error = None
                            break
                except httpx.TimeoutException:
                    step_error = "Upstream model request timed out."
                    retryable = True
                except Exception as exc:
                    step_error = f"Upstream error: {exc}"
                    retryable = False
                if not retryable:
                    break

            if step_error is not None:
                yield _sse("error", {"code": "upstream_error", "message": step_error})
                return

            ordered_calls = [step_tool_calls[k] for k in sorted(step_tool_calls)]
            if not ordered_calls:
                break

            if step_content.strip():
                yield _sse("clear_interim", {"text": step_content})

            assistant_msg: dict[str, Any] = {
                "role": "assistant",
                "content": step_content or None,
                "tool_calls": ordered_calls,
            }
            conversation.append(assistant_msg)

            for tc in ordered_calls:
                total_tool_calls += 1
                tool_name = tc["function"]["name"]
                tool_id = tc["id"]
                args = _parse_tool_args(tc["function"]["arguments"])

                if tool_name in workspace_tool_names:
                    layer = "standard"
                    layer_badge = "Files"
                else:
                    meta_entry = registry._direct_tools.get(tool_name) or registry._all_mcp.get(
                        tool_name
                    )
                    layer_badge = meta_entry["layer_badge"] if meta_entry else "Tool"
                    layer = meta_entry["layer"] if meta_entry else "standard"

                yield _sse(
                    "tool_start",
                    {
                        "id": tool_id,
                        "name": tool_name,
                        "layer": layer,
                        "layer_badge": layer_badge,
                        "arguments": args,
                    },
                )

                t0 = time.perf_counter()
                artifact = None
                if tool_name in workspace_tool_names:
                    exec_out = workspace.execute_tool(tool_name, args)
                    assert exec_out is not None
                    artifact = exec_out.pop("artifact", None)
                else:
                    exec_out = registry.execute(tool_name, args)
                duration_ms = round((time.perf_counter() - t0) * 1000.0, 1)

                yield _sse(
                    "tool_result",
                    {
                        "id": tool_id,
                        "name": tool_name,
                        "layer": exec_out["layer"],
                        "layer_badge": exec_out["layer_badge"],
                        "ok": exec_out["ok"],
                        "duration_ms": duration_ms,
                        "summary": exec_out["summary"],
                        "result": exec_out["result"],
                    },
                )

                if artifact is not None:
                    yield _sse("artifact", artifact)

                conversation.append(
                    {
                        "role": "tool",
                        "tool_call_id": tool_id,
                        "name": tool_name,
                        "content": json.dumps(exec_out["result"], default=str),
                    }
                )

    yield _sse(
        "done",
        {
            "request_id": request_id,
            "model": model_used,
            "tool_calls_count": total_tool_calls,
            "finish_reason": last_finish,
            "usage": last_usage,
        },
    )
