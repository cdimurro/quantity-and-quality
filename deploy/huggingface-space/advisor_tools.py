"""Unified native tool registry for Energy Advisor (all 4 Exergy Lab layers + standard tools)."""

from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path
from typing import Any, Callable

from advisor_standard_tools import fetch_webpage, query_ledger_sql, run_python, web_search

_MAX_RESULT_CHARS = 14_000
_EXCLUDED_MCP_TOOLS = {"generate_report"}

_DIRECT_TOOL_ALLOWLIST: dict[str, set[str]] = {
    "qq": {
        "calculate_stream",
        "thermal_exergy",
        "cooling_exergy",
        "assess_exergy_match",
        "thermal_cascade_match",
        "circularity_exergy_advantage",
        "account_energy",
    },
    "ledger": {
        "list_sources",
        "describe_ledger",
        "summarize_ledger",
        "query_ledger",
        "find_electrification_opportunities",
        "analyze_exergy_wedge",
        "get_blindness_index",
        "resolve_temperature_state",
        "screen_thermal_storage",
    },
    "imperative": {
        "optimize_exergy_matching_tool",
        "evaluate_project_economics",
        "assess_process",
        "screen_impacts",
        "estimate_public_health_benefits",
        "screen_material_circularity_tool",
        "assess_biosphere_impact_tool",
        "search_capabilities",
        "describe_workflow",
        "run_workflow",
    },
    "infophys": {
        "price_measurement",
        "value_of_exergy_information",
        "build_real_value_account",
        "rank_measurement_portfolio",
    },
}

_LAYER_META = {
    "qq": ("Physics", "Quantity & Quality"),
    "ledger": ("Ledger DB", "Exergy Ledger"),
    "imperative": ("Imperative", "The Exergy Imperative"),
    "infophys": ("Info Physics", "Information Physics"),
    "standard": ("Standard", "Web, SQL & Python"),
}


def _resolve_ledger_db() -> Path:
    env_path = os.environ.get("EXERGY_LEDGER_DB", "").strip()
    if env_path and Path(env_path).exists():
        return Path(env_path)
    candidates = [
        Path(__file__).resolve().parent / "data" / "exergy_ledger.sqlite",
        Path("/home/user/app/data/exergy_ledger.sqlite"),
        Path("C:/Users/Chris/projects/exergy-ledger/data/published/exergy_ledger.sqlite"),
    ]
    for p in candidates:
        if p.exists():
            return p
    try:
        from exergy_ledger.db_cache import resolve_db_path

        resolved = resolve_db_path()
        if resolved.exists():
            return resolved
    except Exception:
        pass
    return candidates[0]


def _normalize_schema(schema: dict[str, Any] | None) -> dict[str, Any]:
    if not isinstance(schema, dict):
        return {"type": "object", "properties": {}}
    out = dict(schema)
    out.setdefault("type", "object")
    out.setdefault("properties", {})
    return out


def _extract_mcp_result(resp: dict[str, Any]) -> Any:
    if "error" in resp:
        return {"ok": False, "error": resp["error"]}
    res = resp.get("result", {})
    if isinstance(res, dict) and isinstance(res.get("content"), list):
        texts = [c.get("text", "") for c in res["content"] if c.get("type") == "text"]
        joined = "\n".join(t for t in texts if t).strip()
        if joined:
            try:
                parsed = json.loads(joined)
                if res.get("isError") and isinstance(parsed, dict):
                    parsed.setdefault("ok", False)
                return parsed
            except json.JSONDecodeError:
                return {"ok": not res.get("isError", False), "text": joined}
    return res


def _truncate_payload(value: Any) -> Any:
    try:
        encoded = json.dumps(value, default=str)
    except Exception:
        encoded = str(value)
    if len(encoded) <= _MAX_RESULT_CHARS:
        return value
    return {
        "ok": value.get("ok", True) if isinstance(value, dict) else True,
        "truncated": True,
        "original_chars": len(encoded),
        "preview": encoded[: _MAX_RESULT_CHARS - 250] + "...",
    }


def _summarize_result(name: str, result: Any) -> str:
    if isinstance(result, dict):
        if result.get("ok") is False or "error" in result:
            err = str(result.get("error", "Tool error"))
            return err[:120]
        if "count" in result:
            return f"Returned {result['count']} item(s)"
        if "row_count" in result:
            return f"Returned {result['row_count']} SQL row(s)"
        if "fx" in result and result["fx"] is not None:
            return f"fx = {round(float(result['fx']), 4)}"
        if "exergy_destroyed_mwh" in result:
            return f"Exergy destroyed: {round(float(result['exergy_destroyed_mwh']), 3)} MWh_ex"
        if "exergy_destroyed" in result and result["exergy_destroyed"] is not None:
            return f"Exergy destroyed: {round(float(result['exergy_destroyed']), 3)} {result.get('unit', 'MWh')}_ex"
        if "ranked_candidates" in result and isinstance(result["ranked_candidates"], list):
            top = (
                result["ranked_candidates"][0].get("name", "")
                if result["ranked_candidates"]
                else ""
            )
            return f"Ranked {len(result['ranked_candidates'])} options (top: {top})"
        if "results" in result and isinstance(result["results"], list):
            return f"Found {len(result['results'])} web result(s)"
        if "stdout" in result:
            out = (result.get("result") or result.get("stdout") or "Executed").strip()
            return out.splitlines()[0][:100] if out else "Executed Python"
    return f"Completed {name}"


class AdvisorToolRegistry:
    """In-memory dispatcher for all 4 Exergy Lab MCP servers plus standard tools."""

    def __init__(self, ledger_db_path: Path | None = None) -> None:
        self.ledger_db_path = ledger_db_path or _resolve_ledger_db()
        self._all_mcp: dict[str, dict[str, Any]] = {}
        self._direct_tools: dict[str, dict[str, Any]] = {}
        self.layer_status: dict[str, dict[str, Any]] = {}
        self._init_mcp_layers()
        self._init_standard_tools()

    def _register_mcp_server(
        self,
        prefix: str,
        label: str,
        tools_list: list[dict[str, Any]],
        invoker: Callable[[str, dict[str, Any]], Any],
    ) -> None:
        allow = _DIRECT_TOOL_ALLOWLIST.get(prefix, set())
        count = 0
        for spec in tools_list:
            raw_name = spec["name"]
            if raw_name in _EXCLUDED_MCP_TOOLS:
                continue
            count += 1
            full_name = f"{prefix}_{raw_name}"
            desc = (spec.get("description") or "").strip()
            if full_name == "imperative_optimize_exergy_matching_tool":
                desc += (
                    " Each item in candidates uses exact keys: "
                    "{name, carrier, source_fx, first_law_efficiency?, cop?, "
                    "emission_factor_tco2e_per_mwh?, unit_cost_usd_per_mwh?, notes?}. "
                    "Omit candidates to run the built-in screening pool."
                )
            entry = {
                "name": full_name,
                "raw_name": raw_name,
                "layer": prefix,
                "layer_badge": _LAYER_META[prefix][0],
                "layer_label": _LAYER_META[prefix][1],
                "description": desc,
                "parameters": _normalize_schema(spec.get("inputSchema")),
                "handler": lambda args, _n=raw_name, _inv=invoker: _inv(_n, args),
            }
            self._all_mcp[full_name] = entry
            if raw_name in allow:
                self._direct_tools[full_name] = entry
        self.layer_status[prefix] = {"available": True, "label": label, "tool_count": count}

    def _init_mcp_layers(self) -> None:
        # Layer 2: quantity-and-quality
        try:
            from quantity_quality.mcp_server import create_mcp_server as qq_srv

            srv = qq_srv()
            tools_list = srv.handle_message(
                {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
            )["result"]["tools"]
            self._register_mcp_server(
                "qq",
                "Quantity & Quality (Physics Kernel)",
                tools_list,
                lambda n, a, _s=srv: _extract_mcp_result(
                    _s.handle_message(
                        {
                            "jsonrpc": "2.0",
                            "id": 2,
                            "method": "tools/call",
                            "params": {"name": n, "arguments": a},
                        }
                    )
                ),
            )
        except Exception as exc:
            self.layer_status["qq"] = {
                "available": False,
                "label": "Quantity & Quality",
                "error": str(exc),
            }

        # Layer 3: exergy-ledger
        try:
            from exergy_ledger.mcp_server import create_mcp_server as el_srv

            srv = el_srv(self.ledger_db_path)
            tools_list = srv.handle_message(
                {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
            )["result"]["tools"]
            self._register_mcp_server(
                "ledger",
                "Exergy Ledger (Physical-State DB)",
                tools_list,
                lambda n, a, _s=srv: _extract_mcp_result(
                    _s.handle_message(
                        {
                            "jsonrpc": "2.0",
                            "id": 2,
                            "method": "tools/call",
                            "params": {"name": n, "arguments": a},
                        }
                    )
                ),
            )
        except Exception as exc:
            self.layer_status["ledger"] = {
                "available": False,
                "label": "Exergy Ledger",
                "error": str(exc),
            }

        # Layer 4: the-exergy-imperative
        try:
            from exergy_imperative.mcp_server import create_mcp_server as ei_srv

            srv = ei_srv()
            tools_list = srv.handle_message(
                {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
            )["result"]["tools"]
            self._register_mcp_server(
                "imperative",
                "The Exergy Imperative (Engineering & Economics)",
                tools_list,
                lambda n, a, _s=srv: _extract_mcp_result(
                    _s.handle_message(
                        {
                            "jsonrpc": "2.0",
                            "id": 2,
                            "method": "tools/call",
                            "params": {"name": n, "arguments": a},
                        }
                    )
                ),
            )
        except Exception as exc:
            self.layer_status["imperative"] = {
                "available": False,
                "label": "The Exergy Imperative",
                "error": str(exc),
            }

        # Layer 5: information-physics
        try:
            from information_physics.mcp_server import TOOLS as ip_tools
            from information_physics.mcp_server import handle_request as ip_handle

            self._register_mcp_server(
                "infophys",
                "Information Physics (Measurement Economics)",
                ip_tools,
                lambda n, a, _h=ip_handle: _extract_mcp_result(
                    {"result": _h("tools/call", {"name": n, "arguments": a})}
                ),
            )
        except Exception as exc:
            self.layer_status["infophys"] = {
                "available": False,
                "label": "Information Physics",
                "error": str(exc),
            }

    def _register_direct(
        self,
        name: str,
        description: str,
        parameters: dict[str, Any],
        handler: Callable[[dict[str, Any]], Any],
    ) -> None:
        self._direct_tools[name] = {
            "name": name,
            "raw_name": name,
            "layer": "standard",
            "layer_badge": _LAYER_META["standard"][0],
            "layer_label": _LAYER_META["standard"][1],
            "description": description,
            "parameters": parameters,
            "handler": handler,
        }

    def _init_standard_tools(self) -> None:
        self._register_direct(
            "web_search",
            "Search the live web for current electricity/fuel tariffs, energy policies, incentives, equipment COP specs, and recent studies.",
            {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Search query string."},
                    "max_results": {
                        "type": "integer",
                        "description": "Max results (1-10, default 6).",
                    },
                },
                "required": ["query"],
            },
            lambda a: web_search(a.get("query", ""), a.get("max_results", 6)),
        )
        self._register_direct(
            "fetch_webpage",
            "Fetch and extract readable plain text from a public HTTP(S) URL.",
            {
                "type": "object",
                "properties": {
                    "url": {"type": "string", "description": "Public http:// or https:// URL."},
                    "max_chars": {
                        "type": "integer",
                        "description": "Max text characters (default 8000).",
                    },
                },
                "required": ["url"],
            },
            lambda a: fetch_webpage(a.get("url", ""), a.get("max_chars", 8000)),
        )
        self._register_direct(
            "run_python",
            "Run sandboxed Python (math, statistics, json, Decimal) for exact techno-economic modeling, NPV/IRR, LCOH, payback, unit conversions, and sensitivity tables.",
            {
                "type": "object",
                "properties": {
                    "code": {
                        "type": "string",
                        "description": "Python code to run. Print outputs or end with an expression.",
                    },
                },
                "required": ["code"],
            },
            lambda a: run_python(a.get("code", "")),
        )
        self._register_direct(
            "query_ledger_sql",
            "Run a read-only SQLite SELECT query directly on the 20,113-row exergy_ledger.sqlite database (use ledger_describe_ledger first to inspect table/view names).",
            {
                "type": "object",
                "properties": {
                    "sql": {
                        "type": "string",
                        "description": "Single read-only SELECT or WITH SQL query.",
                    },
                    "limit": {
                        "type": "integer",
                        "description": "Maximum rows to return (1-200, default 50).",
                    },
                },
                "required": ["sql"],
            },
            lambda a: query_ledger_sql(a.get("sql", ""), self.ledger_db_path, a.get("limit", 50)),
        )
        self._register_direct(
            "exergy_lab_list_tools",
            "List all 65+ available Exergy Lab tools across quantity-and-quality, exergy-ledger, exergy-imperative, and information-physics (including specialized tools not directly pinned).",
            {
                "type": "object",
                "properties": {
                    "layer": {
                        "type": "string",
                        "description": "Optional filter: qq, ledger, imperative, or infophys.",
                    },
                },
            },
            lambda a: self.list_all_mcp_tools(a.get("layer")),
        )
        self._register_direct(
            "exergy_lab_invoke",
            "Invoke any tool returned by exergy_lab_list_tools by its full namespaced name (e.g. qq_minimum_separation_work, ledger_get_chain_view, imperative_technology_packs, infophys_run_worked_example).",
            {
                "type": "object",
                "properties": {
                    "tool_name": {
                        "type": "string",
                        "description": "Exact namespaced tool name from exergy_lab_list_tools.",
                    },
                    "arguments": {
                        "type": "object",
                        "description": "JSON arguments object for that tool.",
                    },
                },
                "required": ["tool_name"],
            },
            lambda a: self.invoke_mcp_by_name(a.get("tool_name", ""), a.get("arguments") or {}),
        )
        self.layer_status["standard"] = {
            "available": True,
            "label": "Standard Tools (Web Search, Webpage Fetch, SQL, Python)",
            "tool_count": 4,
        }

    def list_all_mcp_tools(self, layer: str | None = None) -> dict[str, Any]:
        items = []
        for entry in self._all_mcp.values():
            if layer and entry["layer"] != layer:
                continue
            items.append(
                {
                    "name": entry["name"],
                    "layer": entry["layer"],
                    "description": entry["description"][:180],
                    "required_args": entry["parameters"].get("required", []),
                }
            )
        return {"ok": True, "count": len(items), "tools": items}

    def invoke_mcp_by_name(self, tool_name: str, arguments: dict[str, Any]) -> Any:
        entry = self._all_mcp.get(tool_name)
        if not entry:
            return {
                "ok": False,
                "error": f"Unknown Exergy Lab tool '{tool_name}'. Call exergy_lab_list_tools to see valid names.",
            }
        try:
            return _truncate_payload(entry["handler"](arguments or {}))
        except Exception as exc:
            return {"ok": False, "error": f"{tool_name} failed: {exc}"}

    def openai_tools(self) -> list[dict[str, Any]]:
        return [
            {
                "type": "function",
                "function": {
                    "name": entry["name"],
                    "description": entry["description"][:500],
                    "parameters": entry["parameters"],
                },
            }
            for entry in self._direct_tools.values()
        ]

    def execute(self, tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        entry = self._direct_tools.get(tool_name) or self._all_mcp.get(tool_name)
        if not entry:
            return {
                "ok": False,
                "layer": "standard",
                "layer_badge": "Tool",
                "summary": f"Unknown tool: {tool_name}",
                "result": {"ok": False, "error": f"Unknown tool '{tool_name}'"},
            }
        try:
            raw = entry["handler"](arguments if isinstance(arguments, dict) else {})
            result = _truncate_payload(raw)
            ok = not (isinstance(result, dict) and result.get("ok") is False)
        except Exception as exc:
            result = {"ok": False, "error": str(exc)}
            ok = False
        return {
            "ok": ok,
            "layer": entry["layer"],
            "layer_badge": entry["layer_badge"],
            "summary": _summarize_result(tool_name, result),
            "result": result,
        }

    def ledger_record_count(self) -> int:
        if not self.ledger_db_path.exists():
            return 0
        try:
            conn = sqlite3.connect(self.ledger_db_path.resolve().as_uri() + "?mode=ro", uri=True)
            try:
                return int(conn.execute("SELECT COUNT(*) FROM records").fetchone()[0])
            finally:
                conn.close()
        except Exception:
            return 0

    def public_catalog(self) -> dict[str, Any]:
        return {
            "direct_tool_count": len(self._direct_tools),
            "total_exergy_lab_tools": len(self._all_mcp),
            "ledger_db_available": self.ledger_db_path.exists(),
            "ledger_records": self.ledger_record_count(),
            "layers": self.layer_status,
            "tools": [
                {
                    "name": e["name"],
                    "layer": e["layer"],
                    "layer_badge": e["layer_badge"],
                    "description": e["description"][:160],
                }
                for e in self._direct_tools.values()
            ],
        }
