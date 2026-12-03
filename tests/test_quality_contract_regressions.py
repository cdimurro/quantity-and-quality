"""Public contract regressions from the 2026-10-11 quality audit."""

import pytest

import quantity_quality as qq


def test_kelvin_fluid_reference_is_the_declared_dead_state():
    request = {
        "stream_type": "fluid",
        "mass": 1,
        "property_model": "ideal_gas",
        "temperature_c": 126.85,
        "pressure_pa": 101325,
        "output_unit": "J_m",
        "reference_temperature_k": 400,
    }
    record = qq.calculate_stream(request)
    assert record.quantity == pytest.approx(0, abs=1e-10)
    assert record.sink_c == pytest.approx(126.85)
    with pytest.raises(qq.StreamCalculationError) as conflict:
        qq.calculate_stream({**request, "reference_temperature_c": 20})
    assert conflict.value.code == "conflicting_inputs"
    assert conflict.value.field == "reference_temperature_k"
    with pytest.raises(qq.StreamCalculationError) as invalid:
        qq.calculate_stream({**request, "reference_temperature_k": float("nan")})
    assert invalid.value.code == "invalid_number"


def test_classical_plasma_requires_mass_to_establish_model_validity():
    request = {
        "stream_type": "plasma",
        "volume_m3": 1,
        "plasma_species": [
            {"name": "electron-1", "particle_count": 1e20, "temperature_ev": 100000}
        ],
    }
    with pytest.raises(qq.StreamCalculationError) as missing:
        qq.calculate_stream(request)
    assert missing.value.code == "missing_input"
    assert missing.value.field == "plasma_species"
    request["plasma_species"][0]["particle_mass_kg"] = qq.ELECTRON_MASS_KG
    with pytest.raises(qq.StreamCalculationError) as invalid:
        qq.calculate_stream(request)
    assert invalid.value.code == "relativistic_plasma"


def test_field_cells_reject_material_typos_and_boolean_measurements():
    request = {
        "stream_type": "electromagnetic_field",
        "output_unit": "J_em",
        "field_cells": [{"volume_m3": 1, "electric_field_v_m": 1000, "relative_permitivity": 1000}],
    }
    with pytest.raises(qq.StreamCalculationError) as unknown:
        qq.calculate_stream(request)
    assert unknown.value.code == "unknown_input"
    assert unknown.value.field == "field_cells[0].relative_permitivity"
    request["field_cells"][0] = {
        "volume_m3": 1,
        "electric_field_v_m": 1000,
        "relative_permittivity": 1000,
    }
    assert qq.calculate_stream(request).quantity == pytest.approx(0.0044270939094)
    request["field_cells"][0]["relative_permittivity"] = True
    with pytest.raises(qq.StreamCalculationError) as invalid:
        qq.calculate_stream(request)
    assert invalid.value.code == "invalid_number"


def test_inductor_dispatches_one_stored_energy_path():
    request = {
        "stream_type": "electricity",
        "inductance_h": 2,
        "current_a": 3,
        "output_unit": "J_e",
    }
    record = qq.calculate_stream(request)
    assert record.quantity == pytest.approx(9)
    assert record.unit == "J_e"
    assert record.fx == 1
    assert record.quantity_method_id == "quantity.electricity.inductor.v1"
    with pytest.raises(qq.StreamCalculationError) as conflict:
        qq.calculate_stream({**request, "voltage_v": 10, "duration_hours": 1})
    assert conflict.value.code == "conflicting_inputs"


def test_blackbody_notation_verifies_petela_not_carnot():
    record = qq.calculate_stream(
        {
            "stream_type": "radiation",
            "quantity": 1,
            "unit": "MWh_rad",
            "source_temperature_k": 1000,
            "reference_temperature_k": 300,
        }
    )
    verification = qq.verify_notation(record.full_notation)
    assert verification.verifiable
    assert verification.agrees
    assert verification.recomputed_exergy_factor == pytest.approx(0.6027)
    unsupported = qq.calculate_stream(
        {
            "stream_type": "radiation",
            "quantity": 1,
            "unit": "kWh_rad",
            "radiation_model": "spectral_entropy",
            "radiation_entropy_j_k": 3600,
            "reference_temperature_k": 300,
        }
    )
    assert not qq.verify_notation(unsupported.full_notation).verifiable


def test_custom_factor_aliases_cannot_conflict():
    with pytest.raises(qq.StreamCalculationError) as conflict:
        qq.calculate_stream(
            {
                "stream_type": "custom",
                "quantity": 1,
                "unit": "MWh",
                "fx": 0.1,
                "exergy_factor": 0.9,
            }
        )
    assert conflict.value.code == "conflicting_inputs"
    assert conflict.value.field == "fx"


def test_heat_does_not_retain_an_electricity_carrier():
    request = {"stream_type": "heat", "quantity": 1, "unit": "MWh_e", "source_c": 80, "sink_c": 20}
    with pytest.raises(qq.StreamCalculationError) as invalid:
        qq.calculate_stream(request)
    assert invalid.value.code == "invalid_carrier"
    with pytest.raises(ValueError, match="carrier"):
        qq.thermal(1, "MWh_e", source_c=80, sink_c=20)
    assert qq.thermal(1, "MWh", source_c=80, sink_c=20).unit == "MWh_th"


def test_invalid_unified_heat_has_a_stable_field_error():
    with pytest.raises(qq.StreamCalculationError) as invalid:
        qq.calculate_stream(
            {"stream_type": "heat", "quantity": 1, "unit": "MWh_th", "source_c": 10, "sink_c": 20}
        )
    assert invalid.value.code == "invalid_temperature_order"
    assert invalid.value.field == "source_c"


def test_coolprop_kelvin_state_and_reference_resolve_before_property_calls():
    pytest.importorskip("CoolProp")
    record = qq.calculate_stream(
        {
            "stream_type": "fluid",
            "fluid": "Air",
            "mass": 1,
            "property_model": "coolprop",
            "temperature_k": 400,
            "pressure_pa": 101325,
            "reference_temperature_k": 400,
            "output_unit": "J_m",
        }
    )
    assert record.quantity == pytest.approx(0, abs=1e-9)


def test_radiation_rejects_inapplicable_reference_and_source_fields():
    blackbody = {
        "stream_type": "radiation",
        "quantity": 1,
        "unit": "MWh_rad",
        "source_temperature_k": 1000,
    }
    with pytest.raises(qq.StreamCalculationError) as inapplicable:
        qq.calculate_stream({**blackbody, "reference_temperature_c": 30})
    assert inapplicable.value.code == "inapplicable_input"
    assert inapplicable.value.field == "reference_temperature_c"
    with pytest.raises(qq.StreamCalculationError) as unsupported:
        qq.calculate_stream({**blackbody, "radiation_model": "coherent"})
    assert unsupported.value.code == "inapplicable_input"
    assert unsupported.value.field == "source_temperature_k"


def test_biomass_malformed_component_is_a_typed_input_error():
    with pytest.raises(qq.StreamCalculationError) as invalid:
        qq.calculate_stream({"stream_type": "biomass", "mass": 1, "components": [None]})
    assert invalid.value.code == "invalid_composition"
    assert invalid.value.field == "components"


def test_unified_request_rejects_schema_invalid_numeric_strings_and_unknown_null():
    with pytest.raises(qq.StreamCalculationError) as numeric:
        qq.calculate_stream({"stream_type": "electricity", "quantity": "1", "unit": "MWh_e"})
    assert numeric.value.code == "invalid_number"
    with pytest.raises(qq.StreamCalculationError) as unknown:
        qq.calculate_stream(
            {"stream_type": "electricity", "quantity": 1, "unit": "MWh_e", "quanitty": None}
        )
    assert unknown.value.code == "unknown_input"
    assert unknown.value.field == "quanitty"


def test_nested_field_measurements_use_json_numbers_not_numeric_strings():
    with pytest.raises(qq.StreamCalculationError) as invalid:
        qq.calculate_stream(
            {
                "stream_type": "electromagnetic_field",
                "field_cells": [
                    {"volume_m3": 1, "electric_field_v_m": 1000, "relative_permittivity": "1000"}
                ],
            }
        )
    assert invalid.value.code == "invalid_number"


@pytest.mark.parametrize(
    "payload",
    [
        {
            "stream_type": "fluid",
            "property_model": "supplied_properties",
            "mass": 1,
            "enthalpy_kj_kg": 500,
            "entropy_kj_kg_k": 1.5,
            "reference_enthalpy_kj_kg": 100,
            "reference_entropy_kj_kg_k": 0.5,
        },
        {
            "stream_type": "humid_air",
            "dry_air_mass_kg": 1,
            "temperature_k": 400,
            "pressure_pa": 101325,
            "humidity_ratio": 0.01,
            "reference_humidity_ratio": 0.01,
        },
    ],
)
def test_kelvin_reference_is_equivalent_in_other_property_models(payload):
    kelvin = qq.calculate_stream({**payload, "reference_temperature_k": 400})
    celsius = qq.calculate_stream({**payload, "reference_temperature_c": 126.85})
    assert kelvin.quantity == pytest.approx(celsius.quantity, abs=1e-10)
    assert kelvin.sink_c == pytest.approx(126.85)


def test_two_state_fluid_uses_the_equivalent_kelvin_reference():
    pytest.importorskip("CoolProp")
    request = {
        "stream_type": "fluid",
        "fluid": "Water",
        "mass": 1,
        "inlet_temperature_c": 150,
        "inlet_pressure_pa": 1000000,
        "outlet_temperature_c": 50,
        "outlet_pressure_pa": 1000000,
    }
    kelvin = qq.calculate_stream({**request, "reference_temperature_k": 300})
    celsius = qq.calculate_stream({**request, "reference_temperature_c": 26.85})
    assert kelvin.fx == pytest.approx(celsius.fx, abs=1e-12)
    assert kelvin.quantity == pytest.approx(celsius.quantity, abs=1e-12)
    assert kelvin.sink_c == pytest.approx(26.85)


def test_supplied_plasma_cannot_silently_choose_a_factor_alias():
    with pytest.raises(qq.StreamCalculationError) as conflict:
        qq.calculate_stream(
            {
                "stream_type": "plasma",
                "quantity": 1,
                "unit": "MWh_plasma",
                "fx": 0.1,
                "exergy_factor": 0.9,
            }
        )
    assert conflict.value.code == "conflicting_inputs"
    assert conflict.value.field == "fx"


@pytest.mark.parametrize("unit", ["ton_hour", "ton_hrs", "ton-hours", "ton hours"])
def test_carrier_validation_preserves_supported_energy_unit_aliases(unit):
    direct = qq.thermal(1, unit, source_c=80, sink_c=20)
    stream = qq.calculate_stream(
        {"stream_type": "heat", "quantity": 1, "unit": unit, "source_c": 80, "sink_c": 20}
    )
    assert qq.is_energy_unit(direct.unit)
    assert stream.accessible_exergy_mwh == pytest.approx(direct.accessible_exergy_mwh)
