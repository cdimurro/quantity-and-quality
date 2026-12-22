"""Unified native tool registry for Energy Advisor (all 4 Exergy Lab layers + standard tools)."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Callable

from advisor_release import inspect_ledger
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
        "recompute_t0_preview",
        "find_electrification_opportunities",
        "analyze_exergy_wedge",
        "get_blindness_index",
        "resolve_temperature_state",
        "screen_thermal_storage",
    },
    "imperative": {
        "optimize_exergy_matching_tool",
        "optimize_material_design",
        "optimize_thermal_pinch",
        "optimize_system_design",
        "evaluate_project_economics",
        "assess_process",
        "screen_impacts",
        "estimate_public_health_benefits",
        "screen_material_circularity_tool",
        "assess_biosphere_impact_tool",
        "screen_restoration_option_tool",
        "evaluate_stranded_asset_tool",
        "inspect_catalog",
        "run_workflow",
    },
    "infophys": {
        "evaluate_case",
        "allocate_portfolio",
        "audit_evidence",
        "audit_capture_gap",
        "price_measurement",
        "rank_measurements",
        "value_exergy_match",
        "render_decision_brief",
    },
}

_LAYER_META = {
    "qq": ("Physics", "Quantity & Quality"),
    "ledger": ("Ledger DB", "Exergy Ledger"),
    "imperative": ("Imperative", "The Exergy Imperative"),
    "infophys": ("Info Physics", "Information Physics"),
    "economics": ("Economics", "Energy Economics Engine"),
    "environment": ("Environment", "Environmental & GHG Engine"),
    "policy": ("Policy", "Energy Policy & Compliance Engine"),
    "standard": ("Standard", "Web, SQL & Python"),
}


def _resolve_ledger_db() -> Path:
    env_path = os.environ.get("EXERGY_LEDGER_DB", "").strip()
    if env_path:
        return Path(env_path)
    candidates = [
        Path(__file__).resolve().parent / "data" / "exergy_ledger.sqlite",
        Path("/home/user/app/data/exergy_ledger.sqlite"),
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


def _run_mcp_tool(
    name: str, invoker: Callable[[str, dict[str, Any]], Any], args: dict[str, Any]
) -> Any:
    if name == "run_workflow":
        recipe = args.get("recipe")
        if "outputs" in args or (isinstance(recipe, dict) and "outputs" in recipe):
            return {
                "ok": False,
                "code": "artifact_outputs_not_supported",
                "error": (
                    "Omit outputs from the call and recipe. Use create_file or edit_file "
                    "in the Advisor workspace for a requested download."
                ),
            }
    return invoker(name, args)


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
    if isinstance(res, dict):
        structured = res.get("structuredContent")
        if isinstance(structured, dict):
            out = dict(structured)
            if res.get("isError"):
                out.setdefault("ok", False)
            return out
        if isinstance(res.get("content"), list):
            texts = [c.get("text", "") for c in res["content"] if c.get("type") == "text"]
            for text in texts:
                candidate = text.strip()
                if not candidate:
                    continue
                try:
                    parsed = json.loads(candidate)
                    if res.get("isError") and isinstance(parsed, dict):
                        parsed.setdefault("ok", False)
                    return parsed
                except json.JSONDecodeError:
                    continue
            joined = "\n".join(t for t in texts if t).strip()
            if joined:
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
        if "levelized_cost_usd_per_mwh" in result:
            return f"{result.get('metric', 'LCOE')}: ${result['levelized_cost_usd_per_mwh']}/MWh (${result['levelized_cost_usd_per_kwh']}/kWh)"
        if "lowest_total_cost_option" in result:
            return f"Lowest total cost: {result['lowest_total_cost_option']}"
        if "total_tco2e" in result:
            return (
                f"{result['total_tco2e']} tCO₂e ({result['intensity_kg_co2e_per_mwh']} kg CO₂e/MWh)"
            )
        if "net_lifetime_avoided_tco2e" in result:
            return f"Net avoided: {result['net_lifetime_avoided_tco2e']} tCO₂e (payback {result['carbon_payback_years']} yr)"
        if "total_cbam_levy_eur" in result:
            return f"CBAM levy: €{result['total_cbam_levy_eur']:,.0f} (€{result['cbam_levy_eur_per_tonne']}/t)"
        if "annual_compliance_cost_usd" in result:
            return f"Annual compliance cost: ${result['annual_compliance_cost_usd']:,.0f}/yr"
        if "tax_credit_usd" in result:
            return f"Tax credit: ${result['tax_credit_usd']:,.0f} ({result['credit_rate_pct']}%)"
        if "annual_credit_usd" in result:
            return f"Annual credit: ${result['annual_credit_usd']:,.0f}/yr"
        if "fx" in result and result["fx"] is not None:
            return f"fx = {round(float(result['fx']), 4)}"
        if "exergy_destroyed_mwh" in result:
            return f"Exergy destroyed: {round(float(result['exergy_destroyed_mwh']), 3)} MWh_ex"
        if "exergy_destroyed" in result and result["exergy_destroyed"] is not None:
            return f"Exergy destroyed: {round(float(result['exergy_destroyed']), 3)} {result.get('unit', 'MWh')}_ex"
        if "verdict" in result and result["verdict"]:
            return f"Decision verdict: {result['verdict']}"
        if "net_exergy_saved_mwh_ex_per_t" in result and "waste_name" in result:
            return (
                f"{result['waste_name']}: {round(float(result['net_exergy_saved_mwh_ex_per_t']), 2)} "
                f"MWh_ex/t saved (${round(float(result.get('net_economic_value_usd_per_t', 0.0)), 1)}/t)"
            )
        if (
            "sources" in result
            and isinstance(result["sources"], list)
            and result.get("kind") == "open_sources"
        ):
            return f"Listed {len(result['sources'])} open scientific source(s)"
        if (
            "pathways" in result
            and isinstance(result["pathways"], list)
            and result.get("kind") == "byproducts"
        ):
            return f"Listed {len(result['pathways'])} byproduct valorization pathway(s)"
        if "pinch_temp_c" in result and result["pinch_temp_c"] is not None:
            return f"Pinch at {round(float(result['pinch_temp_c']), 1)} °C"
        if "source" in result and "provenance" in result:
            return f"Fetched live data from {result['source']}"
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
        self._init_domain_engines()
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
            elif full_name == "imperative_optimize_thermal_pinch":
                desc += (
                    " Each item in streams uses exact keys: "
                    "{name, t_in_c, t_out_c, cp_kw_per_k (or duty_kw), h_film_kw_m2k?}."
                )
            parameters = _normalize_schema(spec.get("inputSchema"))
            if full_name == "imperative_run_workflow":
                desc = "Run an engineering recipe without artifact outputs. Omit outputs; use Advisor file tools for requested downloads."
                props = parameters["properties"]
                parameters["properties"] = {k: v for k, v in props.items() if k != "outputs"}
                parameters["additionalProperties"] = False
            entry = {
                "name": full_name,
                "raw_name": raw_name,
                "layer": prefix,
                "layer_badge": _LAYER_META[prefix][0],
                "layer_label": _LAYER_META[prefix][1],
                "description": desc,
                "parameters": parameters,
                "handler": lambda args, _n=raw_name, _inv=invoker: _run_mcp_tool(_n, _inv, args),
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

    def _init_domain_engines(self) -> None:
        from advisor_economics_engine import econ_compare_options, econ_levelized_cost
        from advisor_environmental_engine import env_emissions_footprint, env_lifecycle_abate
        from advisor_policy_engine import policy_incentive_calculator, policy_lookup_framework

        def reg(
            layer: str,
            name: str,
            desc: str,
            params: dict[str, Any],
            fn: Callable[[dict[str, Any]], Any],
        ) -> None:
            self._direct_tools[name] = {
                "name": name,
                "raw_name": name,
                "layer": layer,
                "layer_badge": _LAYER_META[layer][0],
                "layer_label": _LAYER_META[layer][1],
                "description": desc,
                "parameters": params,
                "handler": fn,
            }

        reg(
            "economics",
            "econ_levelized_cost",
            "Calculate exact LCOE ($/MWh, $/kWh), LCOH ($/MWh, $/MMBtu, $/therm), LCOS (battery storage), and optional LCOEx ($/MWh_ex) with CRF, degradation, ITC, 10-yr PTC, O&M, fuel efficiency/COP, and carbon price.",
            {
                "type": "object",
                "properties": {
                    "mode": {
                        "type": "string",
                        "description": "lcoe, lcoh, or lcos (default lcoe).",
                    },
                    "capex_usd_per_kw": {
                        "type": "number",
                        "description": "Installed capital cost in $/kW.",
                    },
                    "capex_usd_per_kwh": {
                        "type": "number",
                        "description": "Optional storage capex in $/kWh (for lcos).",
                    },
                    "fixed_om_usd_per_kw_yr": {
                        "type": "number",
                        "description": "Fixed O&M in $/kW-yr.",
                    },
                    "variable_om_usd_per_mwh": {
                        "type": "number",
                        "description": "Variable O&M in $/MWh.",
                    },
                    "capacity_factor": {
                        "type": "number",
                        "description": "Capacity factor in (0, 1], e.g. 0.25 for solar.",
                    },
                    "lifetime_years": {
                        "type": "integer",
                        "description": "Economic project life in years (e.g. 25).",
                    },
                    "discount_rate": {
                        "type": "number",
                        "description": "Real WACC / discount rate decimal (e.g. 0.07).",
                    },
                    "degradation_rate": {
                        "type": "number",
                        "description": "Annual output degradation decimal (e.g. 0.005).",
                    },
                    "itc_pct": {
                        "type": "number",
                        "description": "Investment Tax Credit percentage (0-50, e.g. 30).",
                    },
                    "ptc_usd_per_mwh": {
                        "type": "number",
                        "description": "Production Tax Credit in $/MWh (e.g. 30).",
                    },
                    "ptc_years": {
                        "type": "integer",
                        "description": "PTC duration in years (default 10).",
                    },
                    "fuel_price": {
                        "type": "number",
                        "description": "Fuel or electricity input price.",
                    },
                    "fuel_price_unit": {
                        "type": "string",
                        "description": "kWh, MWh, MMBtu, therm, GJ, kg_h2_lhv, gal_diesel, etc.",
                    },
                    "efficiency_or_cop": {
                        "type": "number",
                        "description": "Conversion efficiency (e.g. 0.85) or heat pump COP (e.g. 3.2).",
                    },
                    "fuel_type": {
                        "type": "string",
                        "description": "natural_gas, coal, diesel, propane, electricity, hydrogen_green, etc.",
                    },
                    "carbon_price_usd_per_tco2": {
                        "type": "number",
                        "description": "Optional carbon price in $/tCO2.",
                    },
                    "duration_hours": {
                        "type": "number",
                        "description": "Storage duration in hours (for lcos, e.g. 4).",
                    },
                    "cycles_per_year": {
                        "type": "number",
                        "description": "Storage full cycles/yr (for lcos, default 300).",
                    },
                    "round_trip_efficiency": {
                        "type": "number",
                        "description": "Storage RTE in (0, 1] (default 0.85).",
                    },
                    "charging_price": {
                        "type": "number",
                        "description": "Charging electricity price (for lcos).",
                    },
                    "charging_price_unit": {
                        "type": "string",
                        "description": "Charging price unit (kWh or MWh).",
                    },
                    "fx": {
                        "type": "number",
                        "description": "Optional Exergy Factor to also compute LCOEx ($/MWh_ex).",
                    },
                    "source_c": {
                        "type": "number",
                        "description": "Optional thermal delivery temperature in °C for LCOEx.",
                    },
                },
            },
            econ_levelized_cost,
        )
        reg(
            "economics",
            "econ_compare_options",
            "Compare 2-6 energy options on delivered cost ($/MWh, $/kWh, $/MMBtu), utility demand charges ($/kW-month), carbon cost, NPV, IRR, simple/discounted payback, breakeven price ratio, and Marginal Abatement Cost ($/tCO2e). First option is baseline.",
            {
                "type": "object",
                "properties": {
                    "annual_delivered_mwh": {
                        "type": "number",
                        "description": "Annual useful energy delivered in MWh/yr.",
                    },
                    "discount_rate": {
                        "type": "number",
                        "description": "Discount rate / WACC decimal (default 0.07).",
                    },
                    "lifetime_years": {
                        "type": "integer",
                        "description": "Analysis horizon in years (default 15).",
                    },
                    "carbon_price_usd_per_tco2": {
                        "type": "number",
                        "description": "Optional carbon price in $/tCO2.",
                    },
                    "options": {
                        "type": "array",
                        "description": "List of options: [{name, energy_price, energy_price_unit, efficiency_or_cop, capex_usd?, itc_pct?, fixed_om_usd_per_yr?, peak_demand_kw?, demand_charge_usd_per_kw_month?, fuel_type?, emission_tco2_per_mwh_input?}].",
                        "items": {"type": "object"},
                    },
                },
                "required": ["annual_delivered_mwh", "options"],
            },
            econ_compare_options,
        )
        reg(
            "environment",
            "env_emissions_footprint",
            "Calculate Scope 1 direct combustion (EPA 2024 / IPCC AR6 GWP100 & GWP20), Scope 2 grid electricity (US eGRID subregions & global grids), Scope 3 upstream methane leakage, criteria pollutants (NOx/SO2/PM2.5), water, and Social Cost of Carbon.",
            {
                "type": "object",
                "properties": {
                    "energy_quantity": {"type": "number", "description": "Energy quantity."},
                    "energy_unit": {
                        "type": "string",
                        "description": "MWh, kWh, GWh, MMBtu, therm, GJ, kg_h2_hhv, gal_diesel, etc.",
                    },
                    "carrier": {
                        "type": "string",
                        "description": "electricity, natural_gas, coal, diesel, fuel_oil, gasoline, propane, biomass, hydrogen_grey, hydrogen_blue, hydrogen_green.",
                    },
                    "grid_region": {
                        "type": "string",
                        "description": "For electricity: US_AVG, CAMX, ERCT, NYCW, NYUP, NEWE, RFCE, RFCW, SRSO, SRMW, NWPP, AZNM, FRCC, EU_AVG, UK, FR, DE, SE, CA, JP, AU, CN, IN, GLOBAL_AVG.",
                    },
                    "custom_grid_kg_co2e_per_mwh": {
                        "type": "number",
                        "description": "Optional custom grid factor in kg CO2e/MWh.",
                    },
                    "gwp_horizon": {"type": "string", "description": "gwp100 (default) or gwp20."},
                    "include_upstream_methane": {
                        "type": "boolean",
                        "description": "Include default upstream CH4 leakage for natural gas.",
                    },
                    "methane_leakage_pct": {
                        "type": "number",
                        "description": "Explicit upstream methane leakage % (e.g. 2.5).",
                    },
                    "social_cost_of_carbon_usd_per_tco2": {
                        "type": "number",
                        "description": "SCC rate in $/tCO2 (default 190).",
                    },
                    "fx": {
                        "type": "number",
                        "description": "Optional Exergy Factor for exergy-normalized intensity (kg CO2e/MWh_ex).",
                    },
                },
                "required": ["energy_quantity", "carrier"],
            },
            env_emissions_footprint,
        )
        reg(
            "environment",
            "env_lifecycle_abate",
            "Compare baseline vs clean technology on lifecycle GHG abatement, embodied manufacturing carbon, carbon payback time (years), Marginal Abatement Cost ($/tCO2e), water consumption, and land footprint.",
            {
                "type": "object",
                "properties": {
                    "baseline_annual_tco2e": {
                        "type": "number",
                        "description": "Baseline annual emissions in tCO2e/yr.",
                    },
                    "alternative_annual_tco2e": {
                        "type": "number",
                        "description": "Clean option annual emissions in tCO2e/yr.",
                    },
                    "lifetime_years": {
                        "type": "integer",
                        "description": "System lifetime in years (default 15).",
                    },
                    "embodied_tco2e": {
                        "type": "number",
                        "description": "Explicit embodied carbon in tCO2e (optional if technology + capacity given).",
                    },
                    "technology": {
                        "type": "string",
                        "description": "solar_pv, onshore_wind, offshore_wind, nuclear, bess_lfp, heat_pump, gas_ccgt.",
                    },
                    "capacity_kw": {
                        "type": "number",
                        "description": "Installed power capacity in kW.",
                    },
                    "capacity_kwh": {
                        "type": "number",
                        "description": "Installed storage capacity in kWh (for bess_lfp).",
                    },
                    "annual_mwh": {
                        "type": "number",
                        "description": "Annual energy output in MWh/yr (for water/land screening).",
                    },
                    "incremental_lifetime_cost_usd": {
                        "type": "number",
                        "description": "Optional net incremental lifetime cost ($) for MAC.",
                    },
                },
                "required": ["baseline_annual_tco2e", "alternative_annual_tco2e"],
            },
            env_lifecycle_abate,
        )
        reg(
            "policy",
            "policy_incentive_calculator",
            "Calculate US tax credits (48E ITC, 45Y PTC, 45V Clean Hydrogen 4-tier PTC, 45Q CCS), EU CBAM border levies (2026-2034 phase-in for steel/cement/aluminum/fertilizer/H2), and carbon compliance exposure (EU ETS, UK ETS, RGGI, CA Cap-and-Trade, NYC LL97 $268/t, Boston BERDO $234/t).",
            {
                "type": "object",
                "properties": {
                    "program": {
                        "type": "string",
                        "description": "us_48e_itc, us_45y_ptc, us_45v_hydrogen, us_45q_ccs, eu_cbam, nyc_ll97, boston_berdo, eu_ets, uk_ets, ca_cap_and_trade, rggi, carbon_compliance.",
                    },
                    "capex_usd": {"type": "number"},
                    "annual_mwh": {"type": "number"},
                    "prevailing_wage": {"type": "boolean"},
                    "domestic_content": {"type": "boolean"},
                    "energy_community": {"type": "boolean"},
                    "ptc_rate_usd_per_mwh": {"type": "number"},
                    "credit_years": {"type": "integer"},
                    "annual_kg_h2": {"type": "number"},
                    "lifecycle_kg_co2e_per_kg_h2": {"type": "number"},
                    "annual_tco2_captured": {"type": "number"},
                    "pathway": {
                        "type": "string",
                        "description": "For 45Q: point_source_storage, point_source_utilization, dac_storage, dac_utilization.",
                    },
                    "import_tonnes": {
                        "type": "number",
                        "description": "For eu_cbam: imported product tonnes.",
                    },
                    "product": {
                        "type": "string",
                        "description": "For eu_cbam: steel_bf_bof, steel_eaf, cement_clinker, aluminum_primary, fertilizer_ammonia, hydrogen.",
                    },
                    "year": {
                        "type": "integer",
                        "description": "For eu_cbam: compliance year (2026-2034+).",
                    },
                    "embedded_tco2e_per_tonne": {"type": "number"},
                    "eu_free_alloc_benchmark_tco2e_per_tonne": {"type": "number"},
                    "eu_ets_eur_per_tco2": {"type": "number"},
                    "origin_carbon_price_eur_per_tco2": {"type": "number"},
                    "eur_to_usd": {"type": "number"},
                    "annual_emissions_tco2e": {"type": "number"},
                    "emissions_limit_or_free_alloc_tco2e": {"type": "number"},
                    "carbon_price_or_penalty_usd_per_tco2e": {"type": "number"},
                },
                "required": ["program"],
            },
            policy_incentive_calculator,
        )
        reg(
            "policy",
            "policy_lookup_framework",
            "Look up authoritative statutory energy & climate policy frameworks, thresholds, and official government URLs for us_federal, us_state, eu, uk, canada, or all.",
            {
                "type": "object",
                "properties": {
                    "jurisdiction": {
                        "type": "string",
                        "description": "us_federal, us_state, eu, uk, canada, or all.",
                    },
                },
            },
            policy_lookup_framework,
        )
        self.layer_status["economics"] = {
            "available": True,
            "label": "Energy Economics Engine",
            "tool_count": 2,
        }
        self.layer_status["environment"] = {
            "available": True,
            "label": "Environmental & GHG Engine",
            "tool_count": 2,
        }
        self.layer_status["policy"] = {
            "available": True,
            "label": "Energy Policy & Compliance Engine",
            "tool_count": 2,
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
            "List all 60 available Exergy Lab tools across quantity-and-quality (14), exergy-ledger (18), exergy-imperative (18), and information-physics (10) (including specialized tools not directly pinned).",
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
            "Invoke any tool returned by exergy_lab_list_tools by its full namespaced name (e.g. qq_minimum_separation_work, ledger_get_chain_view, imperative_analyze_material_balance, infophys_verify_passport).",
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
        return inspect_ledger(self.ledger_db_path)["records"]

    def public_catalog(self) -> dict[str, Any]:
        ledger = inspect_ledger(self.ledger_db_path)
        return {
            "direct_tool_count": len(self._direct_tools),
            "total_exergy_lab_tools": len(self._all_mcp),
            "ledger_db_available": ledger["available"],
            "ledger_records": ledger["records"],
            "ledger_data": ledger,
            "layers": {
                name: {key: value for key, value in layer.items() if key != "error"}
                for name, layer in self.layer_status.items()
            },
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
