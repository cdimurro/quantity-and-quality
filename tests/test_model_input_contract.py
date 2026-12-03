"""Public cooling, radiation, and nested material input contracts."""

import json

import pytest
from jsonschema import Draft202012Validator

import quantity_quality as qq
from quantity_quality.cli import main


@pytest.mark.parametrize(
    "cold,ambient,code,field",
    [
        (40, 20, "invalid_temperature_order", "cold_service_c"),
        (-273.15, 20, "out_of_range", "cold_service_c"),
        (7, -273.15, "out_of_range", "ambient_sink_c"),
    ],
)
def test_cooling_domain_errors_identify_the_measurement(cold, ambient, code, field):
    request = {
        "stream_type": "cooling",
        "quantity": 1,
        "unit": "MWh_cooling",
        "cold_service_c": cold,
        "ambient_sink_c": ambient,
    }
    with pytest.raises(qq.StreamCalculationError) as error:
        qq.calculate_stream(request)
    assert error.value.code == code
    assert error.value.field == field


def test_cooling_http_and_cli_errors_identify_the_cold_service(monkeypatch, capsys):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from quantity_quality.api_server import create_app

    monkeypatch.setenv("QQ_API_REQUIRE_KEY", "0")
    monkeypatch.setenv("QQ_MCP_HTTP_ENABLED", "0")
    response = TestClient(create_app()).post(
        "/v1/calculate",
        json={
            "stream_type": "cooling",
            "quantity": 1,
            "unit": "MWh_cooling",
            "cold_service_c": 40,
            "ambient_sink_c": 20,
        },
    )
    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "invalid_temperature_order"
    assert response.json()["detail"]["field"] == "cold_service_c"
    assert (
        main(
            [
                "calc",
                "cooling",
                "--quantity",
                "1",
                "--unit",
                "MWh_cooling",
                "--cold-service-c",
                "40",
                "--ambient-sink-c",
                "20",
                "--json",
            ]
        )
        == 2
    )
    captured = capsys.readouterr()
    assert captured.out == ""
    assert json.loads(captured.err)["error"]["field"] == "cold_service_c"


@pytest.mark.parametrize(
    "model,extras,valid",
    [
        ("blackbody", {"source_temperature_k": 1000, "reference_c": 100}, True),
        ("blackbody", {"source_temperature_k": 1000, "reference_temperature_c": 100}, False),
        ("blackbody", {"source_temperature_k": 1000, "radiation_entropy_j_k": 1}, False),
        ("spectral_entropy", {"radiation_entropy_j_k": 1, "reference_c": 100}, True),
        ("spectral_entropy", {"radiation_entropy_j_k": 1, "source_temperature_k": 1000}, False),
        ("coherent", {"reference_temperature_k": 300}, True),
        ("coherent", {"source_temperature_c": 100}, False),
        ("coherent", {"radiation_entropy_j_k": 1}, False),
    ],
)
def test_radiation_schema_matches_model_specific_inputs(model, extras, valid, monkeypatch):
    request = {
        "stream_type": "radiation",
        "quantity": 1,
        "unit": "MWh_rad",
        "radiation_model": model,
        **extras,
    }
    assert Draft202012Validator(qq.load_stream_request_schema()).is_valid(request) is valid
    if valid:
        assert qq.calculate_stream(request).quantity == 1
    else:
        with pytest.raises(qq.StreamCalculationError):
            qq.calculate_stream(request)
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from quantity_quality.api_server import create_app

    monkeypatch.setenv("QQ_API_REQUIRE_KEY", "0")
    monkeypatch.setenv("QQ_MCP_HTTP_ENABLED", "0")
    response = TestClient(create_app()).post("/v1/calculate", json=request)
    assert response.status_code == (200 if valid else 400)
    if not valid:
        assert response.json()["detail"]["field"] in extras


@pytest.mark.parametrize(
    "payload,field",
    [
        (
            {
                "stream_type": "biomass",
                "mass": 1,
                "mass_unit": "kg",
                "components": [
                    {
                        "name": "wood",
                        "mass_fraction": 1,
                        "heating_value_mj_kg": 20,
                        "chemical_exergy_mj_kg": 21,
                        "heating_vaule_mj_kg": 40,
                    }
                ],
            },
            "components[0].heating_vaule_mj_kg",
        ),
        (
            {
                "stream_type": "nuclear",
                "nuclear_mode": "reaction",
                "q_value_mev": 1,
                "reaction_count": 1e10,
                "reaction_channels": [
                    {
                        "name": "photon",
                        "carrier": "photon",
                        "fraction": 1,
                        "exergy_factor": 1,
                        "exergy_fator": 0.1,
                    }
                ],
            },
            "reaction_channels[0].exergy_fator",
        ),
    ],
)
def test_other_schema_closed_material_maps_reject_unknown_fields(payload, field):
    assert not Draft202012Validator(qq.load_stream_request_schema()).is_valid(payload)
    with pytest.raises(qq.StreamCalculationError) as error:
        qq.calculate_stream(payload)
    assert error.value.code == "unknown_input"
    assert error.value.field == field
    correct = {**payload}
    array_name = field.split("[")[0]
    correct[array_name] = [
        {k: v for k, v in payload[array_name][0].items() if k != field.split(".")[1]}
    ]
    assert Draft202012Validator(qq.load_stream_request_schema()).is_valid(correct)
    assert qq.calculate_stream(correct).quantity > 0
