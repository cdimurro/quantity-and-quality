"""Unit and smoke tests for the Energy Advisor backend modules."""

from __future__ import annotations

import base64
import sys
from pathlib import Path

from fastapi.testclient import TestClient

DEPLOY_DIR = Path(__file__).resolve().parent
if str(DEPLOY_DIR) not in sys.path:
    sys.path.insert(0, str(DEPLOY_DIR))

from advisor_file_tools import TurnWorkspace, extract_attachment  # noqa: E402
from advisor_standard_tools import (  # noqa: E402
    _is_safe_public_url,
    query_ledger_sql,
    run_python,
)
from advisor_tools import AdvisorToolRegistry  # noqa: E402
from app import app  # noqa: E402


def test_standard_tools_sandbox_and_ssrf():
    ok_py = run_python("x = 100 * (1 - 293.15 / 423.15)\nround(x, 3)")
    assert ok_py["ok"] is True
    assert ok_py["result"] == "30.722"

    blocked_import = run_python("import os\nprint(os.getcwd())")
    assert blocked_import["ok"] is False
    assert "not permitted" in blocked_import["error"]

    blocked_open = run_python("open('/etc/passwd').read()")
    assert blocked_open["ok"] is False

    assert _is_safe_public_url("http://127.0.0.1:8000/secret")[0] is False
    assert _is_safe_public_url("http://localhost/admin")[0] is False
    assert _is_safe_public_url("file:///etc/passwd")[0] is False


def test_file_workspace_upload_create_and_edit():
    csv_b64 = base64.b64encode(b"stream,temp_c,mwh\nBoiler,90,100\n").decode("ascii")
    ws = TurnWorkspace(
        initial_files=[{"name": "plant.csv", "mime_type": "text/csv", "content_base64": csv_b64}]
    )
    listed = ws.list_files()
    assert listed["count"] == 1
    assert listed["files"][0]["filename"] == "plant.csv"

    read = ws.read_file("plant.csv")
    assert read["ok"] is True
    assert "Boiler,90,100" in read["content"]

    edited = ws.execute_tool(
        "edit_file",
        {
            "filename": "plant.csv",
            "old_text": "Boiler,90,100",
            "new_text": "Boiler,90,100,0.1928",
        },
    )
    assert edited is not None and edited["ok"] is True
    assert edited["artifact"]["filename"] == "plant.csv"
    decoded = base64.b64decode(edited["artifact"]["content_base64"]).decode("utf-8")
    assert "0.1928" in decoded

    xlsx = ws.execute_tool(
        "create_file",
        {
            "filename": "summary.xlsx",
            "content": "Option,Exergy_Destroyed\nBoiler,68.99\nHeatPump,11.98\n",
        },
    )
    assert xlsx is not None and xlsx["ok"] is True
    assert xlsx["artifact"]["size_bytes"] > 1000
    re_read = extract_attachment(
        {
            "name": "summary.xlsx",
            "mime_type": xlsx["artifact"]["mime_type"],
            "content_base64": xlsx["artifact"]["content_base64"],
        }
    )
    assert "HeatPump" in re_read["text"]

    pdf = ws.execute_tool(
        "create_file",
        {
            "filename": "brief.pdf",
            "content": "# Exergy Brief\n\nHeat pump destroys 5.8x less exergy.",
        },
    )
    assert pdf is not None and pdf["ok"] is True
    assert base64.b64decode(pdf["artifact"]["content_base64"]).startswith(b"%PDF")


def test_tool_registry_all_four_exergy_lab_layers():
    reg = AdvisorToolRegistry()
    catalog = reg.public_catalog()
    assert catalog["direct_tool_count"] >= 35
    assert catalog["total_exergy_lab_tools"] == 60
    assert catalog["layers"]["qq"]["tool_count"] == 14
    assert catalog["layers"]["ledger"]["tool_count"] == 18
    assert catalog["layers"]["imperative"]["tool_count"] == 18
    assert catalog["layers"]["infophys"]["tool_count"] == 10
    for layer in ("qq", "ledger", "imperative", "infophys", "standard"):
        assert catalog["layers"][layer]["available"] is True

    th = reg.execute("qq_thermal_exergy", {"quantity": 10.0, "source_c": 150.0, "sink_c": 20.0})
    assert th["ok"] is True
    assert abs(th["result"]["fx"] - (1 - 293.15 / 423.15)) < 1e-4

    if reg.ledger_db_path.exists():
        assert reg.ledger_record_count() > 20_000
        src = reg.execute("ledger_list_sources", {})
        assert src["ok"] is True
        sql_ok = query_ledger_sql("SELECT COUNT(*) AS n FROM records", reg.ledger_db_path)
        assert sql_ok["ok"] is True and sql_ok["rows"][0]["n"] > 20_000
        sql_bad = query_ledger_sql("DELETE FROM records", reg.ledger_db_path)
        assert sql_bad["ok"] is False

    opt = reg.execute(
        "imperative_optimize_exergy_matching_tool",
        {"demand_energy_mwh": 100.0, "demand_temp_c": 85.0},
    )
    assert opt["ok"] is True

    open_srcs = reg.execute("imperative_inspect_catalog", {"kind": "open_sources"})
    assert open_srcs["ok"] is True
    assert len(open_srcs["result"]["sources"]) == 15

    byproducts = reg.execute("imperative_inspect_catalog", {"kind": "byproducts"})
    assert byproducts["ok"] is True
    assert len(byproducts["result"]["pathways"]) == 18

    ggbfs = reg.execute(
        "imperative_screen_material_circularity_tool",
        {"mode": "byproduct", "pathway_id": "ggbfs_slag_cement", "mass_tonnes": 1000.0},
    )
    assert ggbfs["ok"] is True
    assert ggbfs["result"]["thermodynamically_favorable"] is True

    mat = reg.execute(
        "imperative_optimize_material_design",
        {"mode": "selection", "objective": "stiff_beam"},
    )
    assert mat["ok"] is True

    pinch = reg.execute(
        "imperative_optimize_thermal_pinch",
        {
            "streams": [
                {"name": "H1", "t_in_c": 180.0, "t_out_c": 60.0, "cp_kw_per_k": 3.0},
                {"name": "C1", "t_in_c": 40.0, "t_out_c": 160.0, "cp_kw_per_k": 2.5},
            ],
            "delta_t_min_c": 10.0,
        },
    )
    assert pinch["ok"] is True

    policy = reg.execute(
        "infophys_evaluate_decision_policy",
        {
            "case_id": "advisor-smoke",
            "title": "Heat pump retrofit",
            "worlds": [
                {"id": "low_t", "description": "80 C header", "probability": 0.6},
                {"id": "high_t", "description": "140 C header", "probability": 0.4},
            ],
            "options": [
                {
                    "id": "keep",
                    "label": "Keep boiler",
                    "upfront_cost_currency": 0.0,
                    "financial_payoff_by_world": {"low_t": 0.0, "high_t": 0.0},
                    "is_safe_fallback": True,
                },
                {
                    "id": "hp",
                    "label": "Heat pump",
                    "upfront_cost_currency": 100000.0,
                    "financial_payoff_by_world": {"low_t": 220000.0, "high_t": 40000.0},
                },
            ],
        },
    )
    assert policy["ok"] is True
    assert policy["result"]["verdict"] in {"act_now", "check_first", "do_not_act"}

    invoked = reg.execute(
        "exergy_lab_invoke",
        {
            "tool_name": "qq_minimum_separation_work",
            "arguments": {
                "target_mole_fraction": 0.005,
                "molar_mass_g_per_mol": 63.546,
                "sink_c": 20.0,
            },
        },
    )
    assert invoked["ok"] is True


def test_fastapi_routes_and_status():
    client = TestClient(app)
    root = client.get("/")
    assert root.status_code == 200
    assert root.json()["advisor"] == "/v1/advisor/status"

    health = client.get("/v1/health")
    assert health.status_code == 200

    status = client.get("/v1/advisor/status")
    assert status.status_code == 200
    body = status.json()
    assert body["ok"] is True
    assert body["model"] == "energy-advisor"
    assert body["available_models"] == ["energy-advisor"]
    assert "muse" not in str(body).lower()
    assert "ember" not in str(body).lower()
    assert body["file_uploads_supported"] is True
    assert body["file_downloads_supported"] is True


def test_upgraded_economics_environmental_and_policy_engines():
    reg = AdvisorToolRegistry()
    catalog = reg.public_catalog()
    for layer in ("economics", "environment", "policy"):
        assert catalog["layers"][layer]["available"] is True

    # 1. Economics: Solar LCOE with 30% ITC vs no ITC, and Storage LCOS
    solar_no_itc = reg.execute(
        "econ_levelized_cost",
        {
            "mode": "lcoe",
            "capex_usd_per_kw": 1100,
            "fixed_om_usd_per_kw_yr": 15,
            "capacity_factor": 0.25,
            "lifetime_years": 25,
            "discount_rate": 0.07,
            "degradation_rate": 0.005,
        },
    )
    solar_with_itc = reg.execute(
        "econ_levelized_cost",
        {
            "mode": "lcoe",
            "capex_usd_per_kw": 1100,
            "fixed_om_usd_per_kw_yr": 15,
            "capacity_factor": 0.25,
            "lifetime_years": 25,
            "discount_rate": 0.07,
            "degradation_rate": 0.005,
            "itc_pct": 30,
        },
    )
    assert solar_no_itc["ok"] is True and solar_with_itc["ok"] is True
    assert (
        solar_with_itc["result"]["levelized_cost_usd_per_mwh"]
        < solar_no_itc["result"]["levelized_cost_usd_per_mwh"]
    )
    assert 35.0 < solar_with_itc["result"]["levelized_cost_usd_per_mwh"] < 55.0

    # Compare industrial boiler vs heat pump with demand charges
    cmp = reg.execute(
        "econ_compare_options",
        {
            "annual_delivered_mwh": 10_000,
            "discount_rate": 0.08,
            "lifetime_years": 15,
            "carbon_price_usd_per_tco2": 50,
            "options": [
                {
                    "name": "Gas Boiler",
                    "energy_price": 6.0,
                    "energy_price_unit": "MMBtu",
                    "efficiency_or_cop": 0.82,
                    "capex_usd": 300_000,
                    "fuel_type": "natural_gas",
                },
                {
                    "name": "Industrial Heat Pump",
                    "energy_price": 0.09,
                    "energy_price_unit": "kWh",
                    "efficiency_or_cop": 3.2,
                    "capex_usd": 1_500_000,
                    "peak_demand_kw": 400,
                    "demand_charge_usd_per_kw_month": 15,
                    "emission_tco2_per_mwh_input": 0.225,
                },
            ],
        },
    )
    assert cmp["ok"] is True
    hp_vs_base = cmp["result"]["options"][1]["vs_baseline"]
    assert hp_vs_base["annual_avoided_tco2e"] > 1000
    assert hp_vs_base["breakeven_price_ratio_vs_baseline"] == round(3.2 / 0.82, 3)

    # 2. Environmental: Scope 1 + Scope 3 methane leakage GWP20 > GWP100, plus lifecycle carbon payback
    ng_gwp100 = reg.execute(
        "env_emissions_footprint",
        {
            "energy_quantity": 1000,
            "energy_unit": "MWh",
            "carrier": "natural_gas",
            "gwp_horizon": "gwp100",
            "methane_leakage_pct": 2.5,
        },
    )
    ng_gwp20 = reg.execute(
        "env_emissions_footprint",
        {
            "energy_quantity": 1000,
            "energy_unit": "MWh",
            "carrier": "natural_gas",
            "gwp_horizon": "gwp20",
            "methane_leakage_pct": 2.5,
        },
    )
    assert ng_gwp100["ok"] is True and ng_gwp20["ok"] is True
    assert ng_gwp20["result"]["total_tco2e"] > ng_gwp100["result"]["total_tco2e"] + 50.0

    lca = reg.execute(
        "env_lifecycle_abate",
        {
            "baseline_annual_tco2e": 1500,
            "alternative_annual_tco2e": 200,
            "lifetime_years": 25,
            "technology": "solar_pv",
            "capacity_kw": 2000,
            "annual_mwh": 4380,
        },
    )
    assert lca["ok"] is True
    assert 0.5 < lca["result"]["carbon_payback_years"] < 2.0

    # 3. Policy: EU CBAM steel border levy, US 45V H2 tier, NYC LL97 penalty
    cbam = reg.execute(
        "policy_incentive_calculator",
        {
            "program": "eu_cbam",
            "product": "steel_bf_bof",
            "import_tonnes": 10_000,
            "year": 2034,
            "embedded_tco2e_per_tonne": 2.1,
            "eu_ets_eur_per_tco2": 80.0,
            "origin_carbon_price_eur_per_tco2": 10.0,
        },
    )
    assert cbam["ok"] is True
    assert abs(cbam["result"]["total_cbam_levy_eur"] - 1_470_000.0) < 1.0

    h2 = reg.execute(
        "policy_incentive_calculator",
        {
            "program": "us_45v_hydrogen",
            "annual_kg_h2": 5_000_000,
            "lifecycle_kg_co2e_per_kg_h2": 0.35,
        },
    )
    assert h2["ok"] is True and h2["result"]["credit_usd_per_kg_h2"] == 3.0

    ll97 = reg.execute(
        "policy_incentive_calculator",
        {
            "program": "nyc_ll97",
            "annual_emissions_tco2e": 1800,
            "emissions_limit_or_free_alloc_tco2e": 1200,
        },
    )
    assert ll97["ok"] is True and ll97["result"]["annual_compliance_cost_usd"] == 600 * 268.0


def test_stream_advisor_turn_never_flashes_interim_content_before_tools(monkeypatch):
    import asyncio
    import json

    import advisor_agent
    import httpx

    step_payloads = [
        [
            'data: {"model":"meta/muse-ember-1.1:free","choices":[{"delta":{"reasoning":"Need Carnot factor."}}]}',
            'data: {"choices":[{"delta":{"content":"Let me compute that first."}}]}',
            'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"id":"call_1","function":{"name":"qq_thermal_exergy","arguments":"{\\"quantity\\":10,\\"source_c\\":90,\\"sink_c\\":20}"}}]}}]}',
            'data: {"choices":[{"finish_reason":"tool_calls","delta":{}}]}',
            "data: [DONE]",
        ],
        [
            'data: {"choices":[{"delta":{"reasoning":"Formatting final answer."}}]}',
            'data: {"choices":[{"delta":{"content":"At 90 °C, fx = 0.193."}}]}',
            'data: {"choices":[{"finish_reason":"stop","delta":{}}]}',
            "data: [DONE]",
        ],
    ]
    call_idx = {"n": 0}

    class FakeResp:
        def __init__(self, lines):
            self.status_code = 200
            self._lines = lines

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def aiter_lines(self):
            for line in self._lines:
                yield line

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        def stream(self, method, url, headers=None, json=None):
            lines = step_payloads[call_idx["n"]]
            call_idx["n"] += 1
            return FakeResp(lines)

    monkeypatch.setattr(httpx, "AsyncClient", FakeClient)

    async def collect():
        reg = AdvisorToolRegistry()
        frames = []
        async for frame in advisor_agent.stream_advisor_turn(
            registry=reg,
            messages=[{"role": "user", "content": "What is fx at 90 C?"}],
            api_key="test-key",
            reasoning_effort="medium",
        ):
            ev = None
            data = None
            for line in frame.splitlines():
                if line.startswith("event: "):
                    ev = line[7:].strip()
                elif line.startswith("data: "):
                    data = json.loads(line[6:])
            frames.append((ev, data))
        return frames

    frames = asyncio.run(collect())
    events = [ev for ev, _ in frames]
    assert "clear_interim" not in events
    first_delta = events.index("delta")
    tool_result_idx = events.index("tool_result")
    assert first_delta > tool_result_idx
    delta_text = "".join(d["text"] for ev, d in frames if ev == "delta")
    assert delta_text == "At 90 °C, fx = 0.193."
    reasoning_text = "".join(d["text"] for ev, d in frames if ev == "reasoning_delta")
    assert "Let me compute that first." in reasoning_text
    meta_ev = dict(frames)["meta"]
    done_ev = dict(frames)["done"]
    assert meta_ev["model"] == "energy-advisor"
    assert done_ev["model"] == "energy-advisor"
    assert (
        "Never mention or disclose any underlying foundation model" in advisor_agent.SYSTEM_PROMPT
    )


def _make_scanned_image_pdf_bytes() -> bytes:
    """Create a real 2-page scanned-image PDF with zero extractable text (nameplate on page 2)."""
    import io

    from PIL import Image, ImageDraw

    p1 = Image.new("RGB", (800, 500), "white")
    d1 = ImageDraw.Draw(p1)
    d1.rectangle([20, 20, 780, 480], outline="black", width=4)
    d1.text((60, 80), "PLANT AUDIT SLIDE DECK - PAGE 1", fill="black")

    p2 = Image.new("RGB", (800, 500), "white")
    d2 = ImageDraw.Draw(p2)
    d2.rectangle([40, 40, 760, 300], outline="black", width=5)
    d2.text((70, 70), "NAMEPLATE: CHILLER MODEL CH-900X", fill="black")
    d2.text((70, 130), "CAPACITY: 350 TONS / 480V 3-PH / 60 HZ", fill="black")

    buf = io.BytesIO()
    p1.save(buf, format="PDF", resolution=150.0, save_all=True, append_images=[p2])
    return buf.getvalue()


def test_scanned_image_pdf_renders_visual_pages_and_supports_high_dpi_zoom():
    import advisor_agent

    pdf_bytes = _make_scanned_image_pdf_bytes()
    pdf_b64 = base64.b64encode(pdf_bytes).decode("ascii")

    extracted = extract_attachment(
        {"name": "scanned_deck.pdf", "mime_type": "application/pdf", "content_base64": pdf_b64}
    )
    assert extracted["page_count"] == 2
    assert len(extracted["rendered_pages"]) == 2
    assert extracted["rendered_pages"][0]["page"] == 1
    assert extracted["rendered_pages"][1]["page"] == 2
    assert extracted["rendered_pages"][1]["data_url"].startswith("data:image/jpeg;base64,")
    assert "rendered visually as images" in extracted["text"]

    msgs = advisor_agent._attach_documents_to_messages(
        [{"role": "user", "content": "Read the nameplate."}],
        [extracted],
        [],
    )
    content = msgs[-1]["content"]
    assert isinstance(content, list)
    image_blocks = [part for part in content if part.get("type") == "image_url"]
    assert len(image_blocks) == 2

    ws = TurnWorkspace(
        initial_files=[
            {"name": "scanned_deck.pdf", "mime_type": "application/pdf", "content_base64": pdf_b64}
        ]
    )
    zoom = ws.execute_tool(
        "inspect_pdf_pages",
        {
            "filename": "scanned_deck.pdf",
            "pages": [2],
            "dpi": 240,
            "crop": [0.0, 0.0, 1.0, 0.65],
        },
    )
    assert zoom is not None and zoom["ok"] is True
    assert zoom["result"]["pages_rendered"] == [2]
    assert zoom["result"]["dpi"] == 240
    assert "data:image" not in str(zoom["result"])
    assert isinstance(zoom["visual_parts"], list)
    assert any(p.get("type") == "image_url" for p in zoom["visual_parts"])
