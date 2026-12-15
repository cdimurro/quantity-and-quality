from __future__ import annotations

import json
import math

import pytest

import quantity_quality as qq
from quantity_quality.matching import (
    ExergyMatchResult,
    ThermalCascadeResult,
    assess_exergy_match,
    circularity_exergy_advantage,
    entropy_generated,
    exergy_destroyed,
    minimum_separation_work_mwh_per_t,
    thermal_cascade_match,
)
from quantity_quality.mcp_server import create_mcp_server
from quantity_quality.physical import MOLAR_GAS_CONSTANT_J_MOL_K

SINK_K = 293.15


def _closed_form_work_per_tonne(mole_fraction: float, molar_mass: float) -> float:
    """W_min per tonne of recovered species at 100 % recovery, in MWh."""

    moles = 1.0e6 / molar_mass
    joules = (
        -MOLAR_GAS_CONSTANT_J_MOL_K
        * SINK_K
        * moles
        * (
            math.log(mole_fraction)
            + (1.0 - mole_fraction) / mole_fraction * math.log(1.0 - mole_fraction)
        )
    )
    return joules / 3.6e9


def test_exergy_match_boiler_versus_heat_pump_analytical():
    boiler = assess_exergy_match(1.04, 0.120, first_law_efficiency=0.95)
    heat_pump = assess_exergy_match(1.0, 0.120, cop=4.0)

    assert isinstance(boiler, ExergyMatchResult)
    assert boiler.source_energy == pytest.approx(1.0 / 0.95)
    assert boiler.source_exergy == pytest.approx(1.04 / 0.95)
    assert boiler.demand_exergy == pytest.approx(0.120)
    assert boiler.exergy_destroyed == pytest.approx(1.04 / 0.95 - 0.120)
    assert boiler.entropy_generated_mj_per_k == pytest.approx(
        (1.04 / 0.95 - 0.120) * 3600.0 / SINK_K
    )
    assert boiler.matching_efficiency == pytest.approx(0.120 / (1.04 / 0.95))
    assert boiler.match_grade == "severe_mismatch"

    assert heat_pump.source_energy == pytest.approx(0.25)
    assert heat_pump.source_exergy == pytest.approx(0.25)
    assert heat_pump.exergy_destroyed == pytest.approx(0.13)
    assert heat_pump.entropy_generated_mj_per_k == pytest.approx(0.13 * 3600.0 / SINK_K)
    assert heat_pump.matching_efficiency == pytest.approx(0.48)
    assert heat_pump.first_law_efficiency == pytest.approx(4.0)

    # A heat pump moves heat instead of burning fuel, so it destroys far less exergy.
    assert heat_pump.exergy_destroyed < boiler.exergy_destroyed
    assert heat_pump.entropy_generated_mj_per_k < boiler.entropy_generated_mj_per_k


def test_exergy_match_grades_and_recommendations():
    well = assess_exergy_match(1.0, 0.9)
    moderate = assess_exergy_match(1.0, 0.5)
    under = assess_exergy_match(0.2, 0.9)

    assert well.match_grade == "well_matched"
    assert moderate.match_grade == "moderate_mismatch"
    assert under.match_grade == "under_qualified"
    assert "heat pump" in under.recommendation
    assert "cascade" in moderate.recommendation
    assert well.quality_mismatch == pytest.approx(0.1)
    assert well.as_dict()["match_grade"] == "well_matched"


def test_second_law_guard_rejects_impossible_cop():
    # fx = 0.12 at COP 10 would deliver 0.12 MWh_ex from 0.1 MWh_ex of input.
    with pytest.raises(ValueError, match="Second Law"):
        assess_exergy_match(1.0, 0.120, cop=10.0)
    with pytest.raises(ValueError):
        exergy_destroyed(1.0, 1.5)
    assert exergy_destroyed(1.0, 1.0) == pytest.approx(0.0)
    assert exergy_destroyed(2.0, 0.5) == pytest.approx(1.5)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"source_fx": -0.1},
        {"source_fx": 1.5},
        {"demand_fx": 1.3},
        {"demand_energy": -1.0},
        {"first_law_efficiency": 0.0},
        {"first_law_efficiency": 1.5},
        {"sink_c": -300.0},
    ],
)
def test_exergy_match_rejects_invalid_inputs(kwargs):
    base = {"source_fx": 1.0, "demand_fx": 0.2}
    base.update(kwargs)
    with pytest.raises(ValueError):
        assess_exergy_match(base.pop("source_fx"), base.pop("demand_fx"), **base)


def test_entropy_generated_converts_units():
    assert entropy_generated(1.0) == pytest.approx(3600.0 / SINK_K)
    assert entropy_generated(1000.0, energy_unit="kWh") == pytest.approx(3600.0 / SINK_K)
    assert entropy_generated(1.0, sink_c=0.0) == pytest.approx(3600.0 / 273.15)
    with pytest.raises(ValueError):
        entropy_generated(-1.0)


def test_thermal_cascade_lowers_exergy_destruction():
    result = thermal_cascade_match(300.0, [(60.0, 1.0), (120.0, 1.0)])

    assert isinstance(result, ThermalCascadeResult)
    # Stages are ordered hottest first regardless of input order.
    assert [stage.temperature_c for stage in result.stages] == [120.0, 60.0]
    assert result.source_fx == pytest.approx(1.0 - SINK_K / 573.15)
    assert result.cascade_exergy_destroyed < result.direct_exergy_destroyed
    assert result.exergy_destruction_avoided == pytest.approx(
        result.direct_exergy_destroyed - result.cascade_exergy_destroyed
    )
    assert result.entropy_generated_avoided_mj_per_k == pytest.approx(
        result.exergy_destruction_avoided * 3600.0 / SINK_K
    )
    assert result.as_dict()["stages"][0]["temperature_c"] == 120.0


def test_thermal_cascade_validation():
    with pytest.raises(ValueError):
        thermal_cascade_match(100.0, [(200.0, 1.0)])
    with pytest.raises(ValueError):
        thermal_cascade_match(10.0, [(5.0, 1.0)])
    with pytest.raises(ValueError):
        thermal_cascade_match(300.0, [])
    with pytest.raises(ValueError):
        thermal_cascade_match(300.0, [(120.0, -1.0)])


def test_separation_work_matches_closed_form():
    for mole_fraction, molar_mass in [(0.005, 63.546), (0.25, 63.546), (0.1, 197.0)]:
        value = minimum_separation_work_mwh_per_t(mole_fraction, molar_mass_g_per_mol=molar_mass)
        expected = _closed_form_work_per_tonne(mole_fraction, molar_mass)
        assert value == pytest.approx(expected, rel=1e-9)
        assert value > 0.0


def test_separation_work_decreases_with_feed_concentration():
    dilute = minimum_separation_work_mwh_per_t(0.005, molar_mass_g_per_mol=63.546)
    rich = minimum_separation_work_mwh_per_t(0.25, molar_mass_g_per_mol=63.546)
    assert dilute > rich > 0.0


def test_partial_recovery_matches_general_mixing_entropy():
    x, molar_mass = 0.25, 63.546
    target_moles = 1.0e6 / molar_mass
    for recovery in (0.5, 0.9, 0.99):
        feed_moles = target_moles / (recovery * x)
        raffinate_moles = feed_moles - target_moles
        raffinate_fraction = (feed_moles * x - target_moles) / raffinate_moles
        expected_joules = (
            MOLAR_GAS_CONSTANT_J_MOL_K
            * SINK_K
            * (
                raffinate_moles
                * (
                    raffinate_fraction * math.log(raffinate_fraction)
                    + (1.0 - raffinate_fraction) * math.log(1.0 - raffinate_fraction)
                )
                - feed_moles * (x * math.log(x) + (1.0 - x) * math.log(1.0 - x))
            )
        )
        value = minimum_separation_work_mwh_per_t(
            x, molar_mass_g_per_mol=molar_mass, recovery_fraction=recovery
        )
        assert value > 0.0
        assert value == pytest.approx(expected_joules / 3.6e9, rel=1e-12)


@pytest.mark.parametrize(
    "mole_fraction, recovery",
    [(0.0, 1.0), (1.0, 1.0), (1.2, 1.0), (0.5, 0.0), (0.5, 1.5)],
)
def test_separation_work_rejects_invalid_inputs(mole_fraction, recovery):
    with pytest.raises(ValueError):
        minimum_separation_work_mwh_per_t(
            mole_fraction, molar_mass_g_per_mol=63.546, recovery_fraction=recovery
        )


def test_circularity_advantage_favours_secondary_feedstock():
    result = circularity_exergy_advantage(
        0.005,
        0.25,
        molar_mass_g_per_mol=63.546,
        reduction_gibbs_mj_per_kg=2.0,
    )
    assert result.virgin_min_mwh_ex_per_t == pytest.approx(
        minimum_separation_work_mwh_per_t(0.005, molar_mass_g_per_mol=63.546)
        + 2.0 * 1000.0 / 3600.0
    )
    assert result.secondary_min_mwh_ex_per_t == pytest.approx(
        minimum_separation_work_mwh_per_t(0.25, molar_mass_g_per_mol=63.546)
    )
    assert result.exergy_saved_mwh_ex_per_t > 0.0
    assert result.entropy_avoided_mj_per_k_per_t == pytest.approx(
        result.exergy_saved_mwh_ex_per_t * 3600.0 / SINK_K
    )
    assert result.advantage_ratio > 1.0

    needs_reduction = circularity_exergy_advantage(
        0.005,
        0.25,
        molar_mass_g_per_mol=63.546,
        reduction_gibbs_mj_per_kg=2.0,
        secondary_needs_reduction=True,
    )
    assert needs_reduction.exergy_saved_mwh_ex_per_t < result.exergy_saved_mwh_ex_per_t
    assert needs_reduction.as_dict()["unit"] == "MWh_ex/t"


def test_public_exports():
    for name in (
        "ExergyMatchResult",
        "ThermalCascadeStage",
        "ThermalCascadeResult",
        "CircularityExergyComparison",
        "assess_exergy_match",
        "thermal_cascade_match",
        "minimum_separation_work_mwh_per_t",
        "circularity_exergy_advantage",
        "exergy_destroyed",
        "entropy_generated",
    ):
        assert name in qq.__all__
        assert hasattr(qq, name)
    assert qq.__version__ == "0.14.4rc1"


def test_cli_match_json(capsys):
    from quantity_quality.cli import main

    assert (
        main(["match", "--source-fx", "1.0", "--demand-fx", "0.12", "--cop", "4.0", "--json"]) == 0
    )
    payload = json.loads(capsys.readouterr().out)
    assert payload["match"]["exergy_destroyed"] == pytest.approx(0.13)
    assert payload["match"]["match_grade"] == "moderate_mismatch"

    assert main(["match", "--source-fx", "1.0", "--demand-fx", "0.2"]) == 0
    assert "exergy destroyed" in capsys.readouterr().out

    assert main(["match", "--source-fx", "1.0", "--demand-fx", "0.12", "--cop", "10"]) == 2


def _rpc(server, method: str, params: dict | None = None, req_id: int = 1) -> dict:
    response = server.handle_message(
        {"jsonrpc": "2.0", "id": req_id, "method": method, "params": params or {}}
    )
    assert response is not None
    assert "result" in response, response
    return response["result"]


def _call_tool(server, name: str, arguments: dict | None = None):
    raw = _rpc(server, "tools/call", {"name": name, "arguments": arguments or {}})
    assert raw["isError"] is False, raw
    return json.loads(raw["content"][0]["text"])


def test_mcp_exposes_matching_tools():
    server = create_mcp_server()
    names = {tool["name"] for tool in _rpc(server, "tools/list")["tools"]}
    assert {
        "assess_exergy_match",
        "thermal_cascade_match",
        "minimum_separation_work",
        "circularity_exergy_advantage",
    } <= names

    match = _call_tool(
        server, "assess_exergy_match", {"source_fx": 1.0, "demand_fx": 0.12, "cop": 4.0}
    )
    assert match["exergy_destroyed"] == pytest.approx(0.13)

    cascade = _call_tool(
        server,
        "thermal_cascade_match",
        {"source_temp_c": 300.0, "demands": [[120.0, 1.0], [60.0, 1.0]]},
    )
    assert cascade["cascade_exergy_destroyed"] < cascade["direct_exergy_destroyed"]

    separation = _call_tool(
        server,
        "minimum_separation_work",
        {"target_mole_fraction": 0.005, "molar_mass_g_per_mol": 63.546},
    )
    assert separation["minimum_separation_work_mwh_ex_per_t"] == pytest.approx(
        _closed_form_work_per_tonne(0.005, 63.546), rel=1e-9
    )

    circular = _call_tool(
        server,
        "circularity_exergy_advantage",
        {
            "virgin_mole_fraction": 0.005,
            "secondary_mole_fraction": 0.25,
            "molar_mass_g_per_mol": 63.546,
        },
    )
    assert circular["exergy_saved_mwh_ex_per_t"] > 0.0

    violation = _rpc(
        server,
        "tools/call",
        {
            "name": "assess_exergy_match",
            "arguments": {"source_fx": 1.0, "demand_fx": 0.12, "cop": 10.0},
        },
    )
    assert violation["isError"] is True
