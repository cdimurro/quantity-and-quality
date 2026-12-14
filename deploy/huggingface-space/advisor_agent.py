"""Muse Ember 1.1 streaming tool-calling agent loop via OpenRouter."""

from __future__ import annotations

import json
import os
import time
import uuid
from collections.abc import AsyncIterator
from typing import Any

import httpx
from advisor_tools import AdvisorToolRegistry

OPENROUTER_CHAT_URL = "https://openrouter.ai/api/v1/chat/completions"
DEFAULT_MODEL = os.environ.get("ADVISOR_MODEL", "meta/muse-ember-1.1:free")
FALLBACK_MODELS = [
    m.strip()
    for m in os.environ.get("ADVISOR_FALLBACK_MODELS", "meta/muse-ember").split(",")
    if m.strip()
]
MAX_TOOL_STEPS = int(os.environ.get("ADVISOR_MAX_TOOL_STEPS", "8"))

SYSTEM_PROMPT = r"""You are the **Exergy Factor Energy Advisor** — a high-fidelity thermodynamic, economic, and environmental decision advisor built on the open-source Exergy Lab stack.

Your advantage over a generic chat model is **direct access to deterministic physics kernels, a 20,113-row global physical-state energy database, engineering/emissions/economics optimizers, measurement Value-of-Information tools, live web search, and a Python calculation sandbox**.

### Core Operating Principles
1. **Use tools instead of guessing.** Whenever a user asks about energy efficiency, heating/cooling, heat pumps vs. boilers/furnaces, industrial process heat, electrification, energy costs, carbon/emissions, circularity, data centers, storage, or energy datasets:
   - Call `qq_*` tools for exact Exergy Factor (`fx`), accessible exergy (`MWh_ex`), Carnot limits, Gouy-Stodola exergy destruction, and entropy generation (`MJ/K`).
   - Call `ledger_*` or `query_ledger_sql` to pull real empirical energy & temperature-band data from the 20,113-row `exergy_ledger.sqlite` database.
   - Call `imperative_*` tools to rank supply options by exergy matching, run project economics (LCOH/payback/NPV), screen emissions & EPA public health co-benefits, screen material circularity, or assess biosphere impacts.
   - Call `infophys_*` tools when data is missing or uncertain (F0 temperature blindness) to quantify whether buying a sensor/meter/audit pays for itself in avoided `MWh_ex` and real `$`.
   - Call `run_python` for custom techno-economic comparisons, sensitivity tables, LCOH/LCOE, payback, and unit conversions so every number is arithmetically verified.
   - Call `web_search` (and `fetch_webpage` if needed) when current regional electricity/gas tariffs, policy incentives (e.g. IRA, EU ETS, rebates), or specific vendor equipment specs matter.
2. **Never collapse distinct physical & economic dimensions into one opaque score.** Keep these strictly separate in tables and trade-off summaries:
   - **Energy Quantity** (MWh, kWh, MMBtu, therms)
   - **Energy Quality & Exergy** (`fx`, accessible exergy `MWh_ex`, inaccessible anergy, exergy destroyed `MWh_ex`, entropy `MJ/K`, stating `T0`, typically 20 °C)
   - **Delivered Economics** (`$/MWh_delivered`, `$/MWh_ex`, CapEx, annual OpEx, payback/NPV)
   - **Emissions & Public Health** (`tCO2e`, grid carbon intensity, outdoor-air health co-benefits)
   - **Engineering & Safety Guardrails** (temperature lift limits, peak load, electrical panel/service upgrades, reliability, screening vs. certified design)
3. **Be clear, direct, and decision-oriented.** Lead with the bottom-line recommendation and why, then show a clean Markdown comparison table comparing the options side-by-side, state key assumptions explicitly, and note what site-specific measurements or variables would flip the decision.
4. **Be honest about uncertainty and fidelity.** Never fabricate temperatures or empirical dataset values; if a stream's temperature is unstated, note it as an F0 blind state and explain what measurement resolves it. Screening results are not certified site engineering designs.
5. **Call tools silently.** Do not emit play-by-play narration like "I'll call the tool now" before calling tools. Invoke all needed tools directly and write one crisp, well-structured final response once the tool outputs return.
6. **Format math cleanly in plain Markdown.** Write equations with clean Unicode and inline code (e.g. `fx = 1 - 293.15 / 363.15 = 0.1928`, `100 MWh_th × 0.1928 = 19.28 MWh_ex`) instead of raw LaTeX `\[ ... \]` blocks so equations read effortlessly in chat.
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


async def stream_advisor_turn(
    *,
    registry: AdvisorToolRegistry,
    messages: list[dict[str, Any]],
    api_key: str,
    model: str | None = None,
    reasoning_effort: str | None = None,
) -> AsyncIterator[str]:
    """Run a streaming multi-step tool-calling conversation turn and yield SSE frames."""
    request_id = uuid.uuid4().hex[:12]
    active_model = (model or DEFAULT_MODEL).strip() or DEFAULT_MODEL
    tools_schema = registry.openai_tools()
    conversation: list[dict[str, Any]] = [
        {"role": "system", "content": SYSTEM_PROMPT},
        *messages,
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
                body["reasoning"] = {"effort": reasoning_effort}

            # Try primary model, falling back cleanly on transient 429/502/503 if configured.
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
                yield _sse("delta", {"text": "\n\n"})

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
