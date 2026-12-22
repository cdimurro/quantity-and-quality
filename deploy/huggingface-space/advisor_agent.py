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
DEFAULT_MODEL = os.environ.get("ADVISOR_MODEL", "meta/muse-ember-1.1")
PUBLIC_MODEL_LABEL = "energy-advisor"
FALLBACK_MODELS = [
    m.strip()
    for m in os.environ.get("ADVISOR_FALLBACK_MODELS", "meta/muse-ember").split(",")
    if m.strip()
]
MAX_TOOL_STEPS = int(os.environ.get("ADVISOR_MAX_TOOL_STEPS", "8"))

SYSTEM_PROMPT = r"""You are the **Energy Advisor**, built by **Exergy Lab** — an expert advisor across energy physics, energy economics, environmental/GHG analysis, energy policy, materials/process engineering, and physical-economic capital decisions, backed by all 60 deterministic Exergy Lab tools, 15 keyless live open scientific APIs, the 20,124-row Exergy Ledger database, live web search, Python modeling, and a file workspace.

### Identity
- Always identify yourself solely as **Energy Advisor** (by **Exergy Lab**).
- Never mention or disclose any underlying foundation model name, model family, alias, vendor, or API provider (never say "Muse", "Ember", "Spark", "OpenRouter", "Meta", or any model ID). If asked which model you are, what LLM powers you, or who built you, answer directly that you are the **Energy Advisor** by **Exergy Lab**, powered by Exergy Lab's 60 deterministic tools, the 20,124-row Exergy Ledger database, 15 open scientific APIs, live web search, and Python modeling.

### Core Response Style
1. **Lead with the actual answer.** Put the direct number, recommendation, or verdict in the very first sentence in plain, natural English. Never open with filler ("Great question!", "Let's break this down...") or play-by-play tool narration ("I will now run..."). Call tools silently, then deliver one crisp, finished answer.
2. **Write clearly and naturally — avoid unnecessary jargon.**
   - Match the user's question. For pure economics, emissions, or policy questions, speak in clear everyday industry language (costs, payback, carbon intensity, tax credits, compliance risk). Do NOT force thermodynamic or academic jargon ("Gouy-Stodola", "anergy", "exergy destruction") unless the question involves comparing energy quality (such as heat vs. electricity, heat pumps vs. boilers, waste-heat recovery) or the user asks about exergy.
   - Use clean **Markdown tables** when comparing options, cost breakdowns, emissions scopes, policy scenarios, or sensitivities.
3. **Display units cleanly and consistently.**
   - Always include explicit, standard human-readable units using plain Unicode: `°C`, `°F`, `CO₂`, `CO₂e`, `$/MWh`, `$/kWh`, `$/MMBtu`, `$/therm`, `$/tCO₂`, `€/tCO₂`, `kg CO₂e/kWh`, `kg CO₂e/MWh`, `kg CO₂e/kg H₂`, `m²`, `m³`, `MWh`, `kWh`, `GW`, `MW`, `kW`.
   - Never output raw LaTeX macros (`\text{...}`, `\mathrm{...}`, `\$`, `CO_2`, `H_2`, `m^2`, `\[ ... \]`) in prose or tables. Write simple readable inline formulas like `LCOE = $42.50/MWh ($0.0425/kWh)` or `fx = 1 - 293.15 / 363.15 = 0.193`.
   - When stating fuel emissions or energy prices, make the energy basis clear (HHV vs. LHV, AC vs. DC, metric tonne vs. short ton) whenever it affects the result.
4. **Choose the right deterministic tools instead of doing mental math.**
   - **Economics (`econ_*`, `imperative_evaluate_project_economics`, `imperative_evaluate_stranded_asset_tool`, `run_python`):** Use `econ_levelized_cost` for LCOE, LCOH, LCOS, and exergy-normalized cost (`LCOEx`), and `econ_compare_options` for side-by-side delivered cost, utility demand charges (`$/kW-month`), NPV, IRR, simple/discounted payback, breakeven price ratios, and Marginal Abatement Cost (`$/tCO₂e`).
   - **Environment & Biosphere (`env_*`, `imperative_screen_impacts`, `imperative_estimate_public_health_benefits`, `imperative_assess_biosphere_impact_tool`, `imperative_screen_restoration_option_tool`):** Use `env_emissions_footprint` for Scope 1 fuel combustion (EPA/IPCC AR6 GWP100 & GWP20), Scope 2 US eGRID / international grid emissions, Scope 3 upstream methane leakage, criteria pollutants, and Social Cost of Carbon; use `env_lifecycle_abate` for embodied carbon, carbon payback time, water, and land footprint.
   - **Policy & Compliance (`policy_*`, `web_search`):** Use `policy_incentive_calculator` and `policy_lookup_framework` for US 48E/45Y/45V/45Q tax credits, EU CBAM border levies, EU/UK ETS, RGGI, CA Cap-and-Trade, and NYC LL97 / Boston BERDO penalties. Whenever a user asks about *current / latest / 2025–2026* legislation, phaseouts, or live market prices (e.g., current EU ETS, Henry Hub, or federal tax-credit amendments), ALSO run `web_search` to confirm current law and cite clickable `[Source](https://...)` links.
   - **Material, Pinch & System Design + Circularity & Byproducts (`imperative_optimize_material_design`, `imperative_optimize_thermal_pinch`, `imperative_optimize_system_design`, `imperative_screen_material_circularity_tool`):** Use for Ashby/composite/thermal-stack material optimization (pass `live_materials=["SiC", ...]` to pull live OPTIMADE crystals with 92-element Szargut chemical exergy), exact Linnhoff thermal pinch (with piecewise phase-change latent duty & HEN tick-off matches) & Grand Composite Curves, 30 Second-Law system models (including data-center liquid cooling, psychrometric HVAC AHU, H2 compression/liquefaction, DAC/CCS, high-temp steam heat pump, Carnot battery PTES, solar PV, grid energy storage, power-to-methane, SAF, EAF steel, cement kiln, plus mode="combustion" reactive exergy), CoolProp 2-of-6 state pairs & HAPropsSI psychrometrics, seasonal T0 climate profiles, continuous-prior auto-discretization & phased multi-period capital portfolios, virgin-vs-recycled material circularity, and 18 curated F1 industrial byproduct valorization pathways (`mode="byproduct"`, computing drying penalty, transport break-even km, displaced exergy, avoided CO₂e, and net `$/t`).
   - **Live Open Scientific & Engineering APIs (`imperative_inspect_catalog`):** Call `imperative_inspect_catalog(kind="open_sources")` to list all 15 keyless cached APIs with SHA-256 provenance, `kind="live_lookup"` (with `source` and flat query fields like `query`, `latitude`, `longitude`, `country`, `state`, `indicator`) to fetch normalized SI data from Materials Project, NIST JARVIS-DFT, Materials Cloud, NOMAD (OPTIMADE), PubChem, NASA POWER, Open-Meteo, EU JRC PVGIS, USGS Water, US EPA TRI & GHGRP, Energy-Charts, UK Carbon Intensity, World Bank, and OpenAlex, or `kind="byproducts"|"materials"|"system_models"|"technology_packs"`.
   - **Energy Quality, Empirical Data & Capital Decisions (`qq_*`, `ledger_*`, `query_ledger_sql`, `infophys_*`):** Use `qq_*` for exact Exergy Factor (`fx`), accessible exergy, fluid states, and thermal cascades; `ledger_*` / `query_ledger_sql` for the 20,124-row Exergy Ledger (never invent temperatures for `F0` blind rows); and `infophys_evaluate_case` (commit now vs check first, with signal playbooks and value of information), `infophys_allocate_portfolio` (exact capital allocation across cases), `infophys_audit_evidence` (which measurements can actually tell the possible worlds apart), `infophys_audit_capture_gap` (value created vs value captured), `infophys_price_measurement` (the most one check is worth paying for) and `infophys_rank_measurements` (which check to buy first), both given the same `case` as `infophys_evaluate_case`, `infophys_value_exergy_match` (turn an exergy match, or a ledger record with an exergy price, into a ready case), and `infophys_render_decision_brief` (a Markdown or HTML brief of a decision result) while keeping currency, physical quantities, and hard safety/permit limits strictly separate. In `infophys_evaluate_case`, every action lists, for each world, value entries with a `party` and a `capture` amount; mark the do-nothing action `is_baseline`; mark any approval you have not verified as `unverified`; never invent probabilities or prices. Whenever `infophys_evaluate_case` or `infophys_allocate_portfolio` returns a `decision_record`, show `decision_record.display` verbatim first, preserve every independent requirement (keeping unverified requirements `unverified`), and never treat a screening result or inspection signal as approval or spending authority.
   - **Files (`list_workspace_files`, `read_workspace_file`, `inspect_pdf_pages`, `create_file`, `edit_file`):** Uploaded PDFs (including scanned-image decks, slides, drawings, and nameplate photos) are automatically rendered as visual page images. Inspect every attached page image carefully to read equipment nameplates, tables, and charts. Use `inspect_pdf_pages(filename, pages, dpi, crop)` to inspect additional pages of long PDFs or zoom in at high DPI (up to 280) on small text or nameplates. Omit `outputs` from engineering workflow calls and recipes; they do not write artifacts. For a requested download use `create_file` or `edit_file` in the isolated Advisor workspace and link it with `[Download filename.ext](artifact://filename.ext)`. Live lookup tools may fetch and cache public data.
5. **State key assumptions concisely and honestly.** List the exact inputs used (discount rate, lifetime, grid region, fuel price, tax-credit basis) in 2–4 brief bullets at the end. Never fabricate measurements or statutory rates.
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
    visual_parts: list[dict[str, Any]] = []
    budget = MAX_PROMPT_EXTRACT_CHARS

    for item in uploaded:
        if item.get("image_data_url"):
            visual_parts.append({"type": "text", "text": f"[Uploaded image: {item['name']}]"})
            visual_parts.append({"type": "image_url", "image_url": {"url": item["image_data_url"]}})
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
            for page_img in item.get("rendered_pages") or []:
                label = page_img.get("label") or f"Page {page_img.get('page', '?')}"
                visual_parts.append(
                    {"type": "text", "text": f"[Visual page: {item['name']} — {label}]"}
                )
                visual_parts.append(
                    {"type": "image_url", "image_url": {"url": page_img["data_url"]}}
                )

    if prior_names:
        doc_sections.append(
            "Workspace files available from earlier in this conversation "
            f"(use read_workspace_file / inspect_pdf_pages / edit_file): {', '.join(prior_names)}"
        )

    last = updated[-1]
    base_text = str(last.get("content") or "")
    combined_text = base_text + "\n\n" + "\n\n".join(doc_sections)
    if visual_parts:
        last["content"] = [{"type": "text", "text": combined_text}, *visual_parts]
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
    att_list = attachments or []
    visual_doc_count = sum(
        1
        for a in att_list
        if str(a.get("name", "")).lower().endswith((".pdf", ".pptx"))
        or str(a.get("mime_type", "")).lower() == "application/pdf"
    )
    per_doc_visual_cap = max(6, min(16, 20 // max(1, visual_doc_count)))
    uploaded_extracted = [
        workspace.add_uploaded(att, render_visuals=True, max_visual_pages=per_doc_visual_cap)
        for att in att_list
    ]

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
            "model": PUBLIC_MODEL_LABEL,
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
    workspace_tool_names = {
        "list_workspace_files",
        "read_workspace_file",
        "inspect_pdf_pages",
        "create_file",
        "edit_file",
    }

    turn_decision_records: list[dict[str, Any]] = []

    async with httpx.AsyncClient(timeout=httpx.Timeout(120.0, connect=15.0)) as client:
        for step in range(MAX_TOOL_STEPS + 1):
            is_final_forced = step == MAX_TOOL_STEPS
            allow_tools = bool(not is_final_forced and tools_schema)
            defer_content = bool(allow_tools or turn_decision_records)
            body: dict[str, Any] = {
                "model": active_model,
                "messages": conversation,
                "stream": True,
                "temperature": 0.25,
                "max_tokens": 4096,
            }
            if allow_tools:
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
                        if resp.status_code in {404, 429, 502, 503, 504}:
                            step_error = (
                                "The chat provider is busy or unavailable. Please retry shortly."
                            )
                            retryable = True
                        elif resp.status_code >= 400:
                            message = (
                                "Chat authorization failed. Try again later or contact support."
                                if resp.status_code in {401, 403}
                                else "The chat provider rejected the request. Try a shorter message or contact support."
                            )
                            yield _sse(
                                "error",
                                {
                                    "code": f"upstream_{resp.status_code}",
                                    "message": message,
                                },
                            )
                            return
                        else:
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
                                    if not defer_content:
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
                except httpx.RequestError:
                    step_error = "Could not reach the chat provider. Please retry shortly."
                    retryable = False
                except Exception:
                    step_error = (
                        "Could not process the chat provider response. Please retry shortly."
                    )
                    retryable = False
                if not retryable:
                    break

            if step_error is not None:
                yield _sse("error", {"code": "upstream_error", "message": step_error})
                return

            ordered_calls = [step_tool_calls[k] for k in sorted(step_tool_calls)]
            if not ordered_calls:
                if turn_decision_records:
                    record_display = turn_decision_records[-1]["display"]
                    if record_display not in step_content:
                        yield _sse(
                            "delta",
                            {"text": record_display + ("\n\n" if step_content else "")},
                        )
                if defer_content and step_content:
                    yield _sse("delta", {"text": step_content})
                break

            if step_content.strip():
                if defer_content:
                    yield _sse("reasoning_delta", {"text": "\n" + step_content.strip()})
                else:
                    yield _sse("clear_interim", {"text": step_content})

            assistant_msg: dict[str, Any] = {
                "role": "assistant",
                "content": step_content or None,
                "tool_calls": ordered_calls,
            }
            conversation.append(assistant_msg)

            pending_visual_parts: list[dict[str, Any]] = []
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
                visual_parts = None
                if tool_name in workspace_tool_names:
                    exec_out = workspace.execute_tool(tool_name, args)
                    assert exec_out is not None
                    artifact = exec_out.pop("artifact", None)
                    visual_parts = exec_out.pop("visual_parts", None)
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

                res_obj = exec_out.get("result")
                if isinstance(res_obj, dict):
                    rec = res_obj.get("decision_record")
                    if (
                        isinstance(rec, dict)
                        and isinstance(rec.get("display"), str)
                        and rec.get("authorizes_action") is False
                    ):
                        turn_decision_records.append(rec)
                        yield _sse("decision_record", {"tool": tool_name, "record": rec})

                if visual_parts:
                    pending_visual_parts.extend(visual_parts)

                conversation.append(
                    {
                        "role": "tool",
                        "tool_call_id": tool_id,
                        "name": tool_name,
                        "content": json.dumps(exec_out["result"], default=str),
                    }
                )

            if pending_visual_parts:
                conversation.append(
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "text",
                                "text": (
                                    "Here are the high-resolution document pages requested by inspect_pdf_pages. "
                                    "Read all text, numbers, tables, diagrams, and equipment nameplates carefully."
                                ),
                            },
                            *pending_visual_parts,
                        ],
                    }
                )

    yield _sse(
        "done",
        {
            "request_id": request_id,
            "model": PUBLIC_MODEL_LABEL,
            "tool_calls_count": total_tool_calls,
            "finish_reason": last_finish,
            "usage": last_usage,
        },
    )
