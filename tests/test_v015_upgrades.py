"""Tests for quantity-and-quality 0.15.0 physics & psychrometric upgrades."""

from __future__ import annotations

import json
import math

import pytest

from quantity_quality import (
    calculate_stream,
    circularity_exergy_advantage,
    cooling,
    fluid_physical_exergy,
    fluid_state_change_exergy,
    humid_air_psychrometric_state,
    mass_fraction_to_mole_fraction,
    minimum_separation_work_detail,
    minimum_separation_work_mwh_per_t,
    sensible_cooling_exergy_factor_c,
    thermal,
)
from quantity_quality.mcp_server import create_mcp_server


def test_coolprop_ph_ps_hs_state_pairs_roundtrip() -> None:
    pytest.importorskip("CoolProp")
    base = fluid_physical_exergy("Water", 1.0, temperature_c=450.0, pressure_pa=4_000_000.0)
    by_ph = fluid_physical_exergy(
        "Water", 1.0, pressure_pa=4_000_000.0, enthalpy_kj_kg=base["enthalpy_kj_kg"]
    )
    by_ps = fluid_physical_exergy(
        "Water", 1.0, pressure_pa=4_000_000.0, entropy_kj_kg_k=base["entropy_kj_kg_k"]
    )
    by_hs = fluid_physical_exergy(
        "Water",
        1.0,
        enthalpy_kj_kg=base["enthalpy_kj_kg"],
        entropy_kj_kg_k=base["entropy_kj_kg_k"],
    )
    assert math.isclose(by_ph["temperature_c"], 450.0, rel_tol=1e-4)
    assert math.isclose(by_ps["enthalpy_kj_kg"], base["enthalpy_kj_kg"], rel_tol=1e-4)
    assert math.isclose(by_hs["pressure_pa"], 4_000_000.0, rel_tol=1e-3)
    assert math.isclose(by_ph["quantity"], base["quantity"], rel_tol=1e-4)


def test_isentropic_turbine_compressor_and_valve_components() -> None:
    pytest.importorskip("CoolProp")
    turb = fluid_state_change_exergy(
        "Water",
        1.0,
        inlet_temperature_c=500.0,
        inlet_pressure_pa=8_000_000.0,
        outlet_pressure_pa=100_000.0,
        component_type="turbine",
        isentropic_efficiency=0.85,
        output_unit="kJ",
    )
    assert turb["actual_work"] > 0.0
    assert turb["exergy_destroyed"] > 0.0
    assert 0.7 < turb["second_law_efficiency"] < 1.0
    # Gouy-Stodola balance: physical_exergy_change == actual_work + exergy_destroyed
    assert math.isclose(
        turb["physical_exergy_change"],
        turb["actual_work"] + turb["exergy_destroyed"],
        rel_tol=1e-3,
    )

    comp = fluid_state_change_exergy(
        "Air",
        1.0,
        inlet_temperature_c=25.0,
        inlet_pressure_pa=101_325.0,
        outlet_pressure_pa=800_000.0,
        component_type="compressor",
        isentropic_efficiency=0.82,
        output_unit="kJ",
    )
    assert comp["actual_work"] > comp["physical_exergy_gain"] > 0.0
    assert math.isclose(
        comp["actual_work"], comp["physical_exergy_gain"] + comp["exergy_destroyed"], rel_tol=1e-3
    )

    valve = fluid_state_change_exergy(
        "R134a",
        1.0,
        inlet_pressure_pa=1_200_000.0,
        inlet_vapor_quality=0.0,
        outlet_pressure_pa=250_000.0,
        component_type="valve",
        output_unit="kJ",
    )
    assert math.isclose(
        valve["inlet"]["enthalpy_kj_kg"], valve["outlet"]["enthalpy_kj_kg"], rel_tol=1e-4
    )
    assert valve["exergy_destroyed"] > 0.0


def test_coolprop_mixture_and_stream_interface() -> None:
    pytest.importorskip("CoolProp")
    rec = calculate_stream(
        {
            "stream_type": "fluid",
            "fluid": "HEOS",
            "mixture_components": {"Nitrogen": 0.79, "Oxygen": 0.21},
            "mass": 10.0,
            "mass_unit": "kg",
            "temperature_c": 200.0,
            "pressure_pa": 500_000.0,
            "output_unit": "kWh",
        }
    )
    assert rec.quantity > 0.0
    assert "Nitrogen" in rec.metadata["fluid"]


def test_humid_air_psychrometrics_and_cooling_coil_process() -> None:
    pytest.importorskip("CoolProp")
    st = humid_air_psychrometric_state(30.0, 101_325.0, relative_humidity=0.6)
    assert st["wet_bulb_c"] < 30.0
    assert st["dew_point_c"] < st["wet_bulb_c"]
    # Roundtrip via wet-bulb temperature
    st_wb = humid_air_psychrometric_state(30.0, 101_325.0, wet_bulb_c=st["wet_bulb_c"])
    assert math.isclose(st_wb["humidity_ratio"], st["humidity_ratio"], rel_tol=1e-3)

    coil = calculate_stream(
        {
            "stream_type": "humid_air",
            "dry_air_mass_kg": 100.0,
            "inlet_temperature_c": 32.0,
            "inlet_relative_humidity": 0.7,
            "outlet_temperature_c": 14.0,
            "outlet_relative_humidity": 0.95,
            "reference_temperature_c": 32.0,
            "reference_relative_humidity": 0.7,
            "output_unit": "kWh",
        }
    )
    assert coil.metadata["condensate_mass_kg"] > 0.0
    assert coil.metadata["latent_enthalpy_removed_kj"] > 0.0
    assert coil.metadata["sensible_enthalpy_removed_kj"] > 0.0


def test_sensible_thermal_and_cooling_exergy() -> None:
    iso = thermal(100.0, source_c=90.0, sink_c=20.0)
    sens = thermal(100.0, source_c=90.0, return_c=50.0, sink_c=20.0)
    assert sens.fidelity_tier == "F3"
    assert 0.0 < sens.exergy_factor < iso.exergy_factor

    iso_c = cooling(100.0, cold_service_c=6.0, ambient_sink_c=30.0)
    sens_c = cooling(100.0, cold_service_c=6.0, return_c=12.0, ambient_sink_c=30.0)
    assert sens_c.fidelity_tier == "F3"
    assert 0.0 < sens_c.exergy_factor < iso_c.exergy_factor
    assert math.isclose(sens_c.exergy_factor, sensible_cooling_exergy_factor_c(6.0, 12.0, 30.0))


def test_separation_wt_percent_multicomponent_and_practical_bands() -> None:
    x_cu = mass_fraction_to_mole_fraction(
        0.006, target_molar_mass_g_per_mol=63.546, matrix_molar_mass_g_per_mol=60.08
    )
    w_mole = minimum_separation_work_mwh_per_t(x_cu, molar_mass_g_per_mol=63.546)
    w_wt = minimum_separation_work_mwh_per_t(
        target_mass_fraction=0.006,
        molar_mass_g_per_mol=63.546,
        matrix_molar_mass_g_per_mol=60.08,
    )
    assert math.isclose(w_mole, w_wt, rel_tol=1e-9)

    w_full = minimum_separation_work_mwh_per_t(
        feed_mole_fractions=[0.04, 0.78, 0.18],
        molar_mass_g_per_mol=44.01,
        full_separation=True,
    )
    w_single = minimum_separation_work_mwh_per_t(
        feed_mole_fractions=[0.04, 0.78, 0.18],
        molar_mass_g_per_mol=44.01,
        full_separation=False,
    )
    assert w_full > w_single > 0.0

    detail = minimum_separation_work_detail(
        target_mass_fraction=0.006,
        molar_mass_g_per_mol=63.546,
        matrix_molar_mass_g_per_mol=60.08,
        activity_coefficient=0.5,
        second_law_efficiency=0.10,
    )
    assert detail["minimum_separation_work_mwh_ex_per_t"] > w_wt
    assert math.isclose(
        detail["practical_work_mwh_ex_per_t"],
        detail["minimum_separation_work_mwh_ex_per_t"] / 0.10,
    )

    circ = circularity_exergy_advantage(
        virgin_mass_fraction=0.006,
        secondary_mass_fraction=0.20,
        molar_mass_g_per_mol=63.546,
        matrix_molar_mass_g_per_mol=60.08,
        reduction_gibbs_mj_per_kg=2.5,
        second_law_efficiency=0.25,
    )
    d = circ.as_dict()
    assert d["advantage_ratio"] > 5.0
    assert math.isclose(d["virgin_practical_mwh_ex_per_t"], d["virgin_min_mwh_ex_per_t"] / 0.25)


def test_mcp_server_still_exposes_exact_14_tools_and_supports_v015_args() -> None:
    server = create_mcp_server()
    tools_resp = server.handle_message(
        {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
    )
    assert len(tools_resp["result"]["tools"]) == 14
    res_msg = server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {
                "name": "thermal_exergy",
                "arguments": {"quantity": 10.0, "source_c": 90.0, "return_c": 50.0},
            },
        }
    )
    res = json.loads(res_msg["result"]["content"][0]["text"])
    assert res["fidelity_tier"] == "F3"
    sep_msg = server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {
                "name": "minimum_separation_work",
                "arguments": {
                    "target_mass_fraction": 0.01,
                    "molar_mass_g_per_mol": 63.546,
                    "matrix_molar_mass_g_per_mol": 60.08,
                    "second_law_efficiency": 0.2,
                },
            },
        }
    )
    sep = json.loads(sep_msg["result"]["content"][0]["text"])
    assert sep["practical_work_mwh_ex_per_t"] > sep["minimum_separation_work_mwh_ex_per_t"]
