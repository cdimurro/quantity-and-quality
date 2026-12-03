"""The published request schema admits supported physical input variants."""

import pytest
from jsonschema import Draft202012Validator

import quantity_quality as qq


def test_schema_accepts_kelvin_ideal_gas_state():

    request = {
        "stream_type": "fluid",
        "mass": 1,
        "property_model": "ideal_gas",
        "temperature_k": 300,
        "pressure_pa": 200000,
    }

    Draft202012Validator(qq.load_stream_request_schema()).validate(request)

    assert qq.calculate_stream(request).quantity > 0


@pytest.mark.parametrize(
    "stream, expected",
    [
        (
            {
                "stream_type": "mechanical",
                "mechanical_mode": "kinetic",
                "velocity_m_s": 5,
                "output_unit": "J_m",
            },
            45000,
        ),
        (
            {
                "stream_type": "mechanical",
                "mechanical_mode": "gravitational",
                "height_difference_m": 2,
                "output_unit": "J_m",
            },
            70607.88,
        ),
        (
            {
                "stream_type": "heat",
                "latent_heat_kj_kg": 2250,
                "phase_change_c": 100,
                "output_unit": "J_th",
            },
            8100000000,
        ),
    ],
)
def test_schema_accepts_integrated_mass_flow(stream, expected):

    request = {**stream, "mass_flow_kg_s": 1, "duration_hours": 1}

    validator = Draft202012Validator(qq.load_stream_request_schema())

    validator.validate(request)

    assert qq.calculate_stream(request).quantity == pytest.approx(expected)

    assert not validator.is_valid({**request, "mass": 3600})

    assert not validator.is_valid({k: v for k, v in request.items() if k != "duration_hours"})


@pytest.mark.parametrize(
    "state",
    [
        {"property_model": "ideal_gas", "temperature_k": 300, "pressure_pa": 200000},
        {
            "property_model": "supplied_properties",
            "enthalpy_kj_kg": 500,
            "entropy_kj_kg_k": 1,
            "reference_enthalpy_kj_kg": 100,
            "reference_entropy_kj_kg_k": 0,
        },
    ],
)
def test_schema_accepts_fluid_integrated_mass_flow(state):

    request = {
        "stream_type": "fluid",
        "mass_flow_kg_s": 1,
        "duration_hours": 1,
        **state,
    }

    validator = Draft202012Validator(qq.load_stream_request_schema())

    validator.validate(request)

    reference_request = {"stream_type": "fluid", "mass": 3600, **state}

    assert qq.calculate_stream(request).quantity == pytest.approx(
        qq.calculate_stream(reference_request).quantity
    )

    assert not validator.is_valid({**request, "mass": 3600})

    assert not validator.is_valid({k: v for k, v in request.items() if k != "duration_hours"})


@pytest.mark.parametrize(
    "alias, canonical, inputs",
    [
        ("electric", "electricity", {"quantity": 1, "unit": "MWh_e"}),
        ("electrical", "electricity", {"quantity": 1, "unit": "MWh_e"}),
        ("thermal", "heat", {"quantity": 1, "unit": "MWh_th", "source_c": 80}),
        ("heating", "heat", {"quantity": 1, "unit": "MWh_th", "source_c": 80}),
        ("chemical", "fuel", {"quantity": 1, "unit": "MWh_HHV_NG"}),
        (
            "shaft",
            "mechanical",
            {"torque_nm": 1, "rotational_speed_rpm": 60, "duration_hours": 1},
        ),
        ("hydraulic", "mechanical", {"pressure_difference": 1, "volume": 1}),
        (
            "pressure",
            "fluid",
            {"mass": 1, "property_model": "ideal_gas", "temperature_k": 300, "pressure_pa": 200000},
        ),
        (
            "compressed_air",
            "fluid",
            {"mass": 1, "property_model": "ideal_gas", "temperature_k": 300, "pressure_pa": 200000},
        ),
        ("friction", "dissipation", {"friction_force_n": 1, "distance_m": 1}),
        (
            "drag",
            "dissipation",
            {
                "fluid_density_kg_m3": 1,
                "drag_coefficient": 1,
                "frontal_area_m2": 1,
                "relative_speed_m_s": 1,
                "distance_m": 1,
            },
        ),
        ("electromagnetic", "electromagnetic_field", {"volume_m3": 1, "electric_field_v_m": 1}),
        ("em_field", "electromagnetic_field", {"volume_m3": 1, "electric_field_v_m": 1}),
        ("field", "electromagnetic_field", {"volume_m3": 1, "electric_field_v_m": 1}),
        ("fission", "nuclear", {"mass_defect_kg": 1e-9, "accessible_fraction": 0.5}),
        (
            "fusion",
            "nuclear",
            {"nuclear_mode": "reaction", "reaction_preset": "dt_fusion", "reaction_count": 1},
        ),
        (
            "thermonuclear",
            "nuclear",
            {"nuclear_mode": "reaction", "reaction_preset": "dt_fusion", "reaction_count": 1},
        ),
        (
            "biomass",
            "fuel",
            {
                "fuel": "biomass",
                "mass": 1,
                "heating_value": 18,
                "chemical_exergy": 19,
                "energy_basis_value": 18,
            },
        ),
        (
            "bioenergy",
            "fuel",
            {
                "fuel": "biomass",
                "mass": 1,
                "heating_value": 18,
                "chemical_exergy": 19,
                "energy_basis_value": 18,
            },
        ),
    ],
)
def test_schema_aliases_preserve_canonical_input_requirements(alias, canonical, inputs):

    validator = Draft202012Validator(qq.load_stream_request_schema())

    alias_request = {"stream_type": alias, **inputs}

    canonical_request = {"stream_type": canonical, **inputs}

    validator.validate(alias_request)

    alias_record = qq.calculate_stream(alias_request)

    canonical_record = qq.calculate_stream(canonical_request)

    assert alias_record.quantity == pytest.approx(canonical_record.quantity)

    assert alias_record.fx == pytest.approx(canonical_record.fx)

    assert not validator.is_valid({"stream_type": alias})


@pytest.mark.parametrize(
    "state",
    [
        {"property_model": "ideal", "temperature_k": 300, "pressure": 2, "pressure_unit": "bar"},
        {"cp_j_kg_k": 1005, "temperature_k": 300, "pressure": 200000},
        {"property_model": "supplied"},
        {"property_model": "refprop"},
        {},
    ],
)
def test_schema_matches_fluid_property_model_selection(state):

    supplied_properties = {
        "enthalpy_kj_kg": 500,
        "entropy_kj_kg_k": 1,
        "reference_enthalpy_kj_kg": 100,
        "reference_entropy_kj_kg_k": 0,
    }

    if "temperature_k" not in state:
        state = {**state, **supplied_properties}

    request = {"stream_type": "fluid", "mass": 1, **state}

    Draft202012Validator(qq.load_stream_request_schema()).validate(request)

    assert qq.calculate_stream(request).quantity > 0


@pytest.mark.parametrize(
    "state",
    [
        {"temperature_k": 400, "pressure": 101325},
        {"pressure": 1000000, "vapor_quality": 1},
        {"temperature_k": 400, "vapor_quality": 1},
    ],
)
def test_schema_accepts_normalized_coolprop_single_state(state):

    pytest.importorskip("CoolProp")

    request = {
        "stream_type": "fluid",
        "fluid": "Water",
        "mass_flow_kg_s": 1,
        "duration_hours": 1,
        "reference_temperature_k": 293.15,
        **state,
    }

    Draft202012Validator(qq.load_stream_request_schema()).validate(request)

    record = qq.calculate_stream(request)

    assert record.quantity > 0

    assert record.metadata["property_backend"] == "CoolProp"


@pytest.mark.parametrize(
    "inlet, outlet",
    [
        (
            {"inlet_temperature_c": 200, "inlet_pressure_pa": 1000000},
            {"outlet_pressure_pa": 1000000, "outlet_vapor_quality": 0},
        ),
        (
            {"inlet_pressure_pa": 1000000, "inlet_vapor_quality": 1},
            {"outlet_temperature_c": 100, "outlet_pressure_pa": 1000000},
        ),
        (
            {"inlet_temperature_c": 200, "inlet_vapor_quality": 1},
            {"outlet_temperature_c": 100, "outlet_vapor_quality": 0},
        ),
    ],
)
def test_schema_accepts_independently_defined_coolprop_endpoint_states(inlet, outlet):

    pytest.importorskip("CoolProp")

    request = {
        "stream_type": "fluid",
        "fluid": "Water",
        "mass_flow_kg_s": 1,
        "duration_hours": 1,
        **inlet,
        **outlet,
    }

    Draft202012Validator(qq.load_stream_request_schema()).validate(request)

    record = qq.calculate_stream(request)

    assert record.quantity > 0

    assert record.metadata["property_backend"] == "CoolProp"


@pytest.mark.parametrize(
    "state",
    [
        {"property_model": "ideal_gas", "pressure_pa": 1000000, "vapor_quality": 1},
        {"property_model": "supplied_properties", "temperature_c": 200, "pressure_pa": 1000000},
        {"temperature_c": 200, "pressure_pa": 1000000, "vapor_quality": 1},
        {"inlet_temperature_c": 200, "inlet_pressure_pa": 1000000},
        {
            "inlet_temperature_c": 200,
            "inlet_pressure_pa": 1000000,
            "inlet_vapor_quality": 1,
            "outlet_temperature_c": 100,
            "outlet_pressure_pa": 1000000,
        },
    ],
)
def test_schema_rejects_incomplete_or_overspecified_fluid_models(state):

    request = {"stream_type": "fluid", "fluid": "Water", "mass": 1, **state}

    assert not Draft202012Validator(qq.load_stream_request_schema()).is_valid(request)

    with pytest.raises(qq.StreamCalculationError):
        qq.calculate_stream(request)


@pytest.mark.parametrize(
    "stream_type, inputs, duplicates",
    [
        (
            "fluid",
            {"mass": 1, "property_model": "ideal_gas", "temperature_k": 300, "pressure_pa": 200000},
            {"temperature_c": 26.85},
        ),
        (
            "fluid",
            {
                "mass": 1,
                "property_model": "coolprop",
                "temperature_k": 400,
                "pressure_pa": 1000000,
                "vapor_quality": 1,
            },
            {"temperature_c": 126.85},
        ),
        (
            "fluid",
            {"mass": 1, "property_model": "ideal_gas", "temperature_k": 300, "pressure_pa": 200000},
            {"reference_temperature_c": 20, "reference_temperature_k": 293.15},
        ),
        (
            "compressed_air",
            {
                "mass": 1,
                "property_model": "supplied_properties",
                "enthalpy_kj_kg": 500,
                "entropy_kj_kg_k": 1,
                "reference_enthalpy_kj_kg": 100,
                "reference_entropy_kj_kg_k": 0,
            },
            {"reference_temperature_c": 20, "reference_temperature_k": 293.15},
        ),
        (
            "humid_air",
            {
                "dry_air_mass_kg": 1,
                "temperature_k": 300,
                "pressure_pa": 101325,
                "humidity_ratio": 0.01,
                "reference_humidity_ratio": 0.008,
            },
            {"temperature_c": 26.85},
        ),
        (
            "humid_air",
            {
                "dry_air_mass_kg": 1,
                "temperature_k": 300,
                "pressure_pa": 101325,
                "humidity_ratio": 0.01,
                "reference_humidity_ratio": 0.008,
            },
            {"reference_temperature_c": 20, "reference_temperature_k": 293.15},
        ),
        (
            "separation",
            {"amount_mol": 1, "mole_fractions": [0.5, 0.5], "temperature_k": 300},
            {"temperature_c": 26.85},
        ),
        (
            "radiation",
            {"quantity": 1, "unit": "MWh_rad", "source_temperature_k": 1000},
            {"source_temperature_c": 726.85},
        ),
        (
            "radiation",
            {"quantity": 1, "unit": "MWh_rad", "source_temperature_k": 1000},
            {"reference_c": 20, "reference_temperature_k": 293.15},
        ),
    ],
)
def test_schema_rejects_source_backed_temperature_alias_conflicts(stream_type, inputs, duplicates):

    request = {"stream_type": stream_type, **inputs, **duplicates}

    assert not Draft202012Validator(qq.load_stream_request_schema()).is_valid(request)

    with pytest.raises(qq.StreamCalculationError) as error:
        qq.calculate_stream(request)

    assert error.value.code == "conflicting_inputs"


def test_schema_accepts_humid_air_pressure_units():

    request = {
        "stream_type": "humid_air",
        "dry_air_mass_kg": 1,
        "temperature_k": 300,
        "pressure": 1,
        "pressure_unit": "atm",
        "humidity_ratio": 0.01,
        "reference_humidity_ratio": 0.008,
    }

    Draft202012Validator(qq.load_stream_request_schema()).validate(request)

    assert qq.calculate_stream(request).quantity > 0


def test_schema_rejects_duplicate_inventory_mass_even_without_flow_duration():

    request = {
        "stream_type": "fluid",
        "mass": 1,
        "mass_flow_kg_s": 1,
        "property_model": "ideal_gas",
        "temperature_k": 300,
        "pressure_pa": 200000,
    }

    assert not Draft202012Validator(qq.load_stream_request_schema()).is_valid(request)

    with pytest.raises(qq.StreamCalculationError) as error:
        qq.calculate_stream(request)

    assert error.value.code == "conflicting_inputs"
