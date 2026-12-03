"""Nested plasma material inputs share the declared stream contract."""

import pytest

import quantity_quality as qq


def plasma_request(**fields):
    return {
        "stream_type": "plasma",
        "volume_m3": 1,
        "output_unit": "J_plasma",
        "plasma_species": [
            {
                "name": "electron",
                "particle_count": 1e20,
                "temperature_ev": 1,
                **fields,
            }
        ],
    }


def test_plasma_species_typo_rejects_in_calculation_and_schema():
    from jsonschema import Draft202012Validator

    correct = plasma_request(degrees_of_freedom=1000)
    assert qq.calculate_stream(correct).quantity == pytest.approx(
        0.5 * 1000 * 1e20 * qq.ELEMENTARY_CHARGE_C
    )
    validator = Draft202012Validator(qq.load_stream_request_schema())
    assert validator.is_valid(correct)
    typo = plasma_request(degrees_of_fredom=1000)
    assert not validator.is_valid(typo)
    with pytest.raises(qq.StreamCalculationError) as error:
        qq.calculate_stream(typo)
    assert error.value.code == "unknown_input"
    assert error.value.field == "plasma_species[0].degrees_of_fredom"


def test_plasma_species_typo_rejects_over_http(monkeypatch):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from quantity_quality.api_server import create_app

    monkeypatch.setenv("QQ_API_REQUIRE_KEY", "0")
    monkeypatch.setenv("QQ_MCP_HTTP_ENABLED", "0")
    response = TestClient(create_app()).post(
        "/v1/calculate", json=plasma_request(degrees_of_fredom=1000)
    )
    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "unknown_input"
    assert response.json()["detail"]["field"] == "plasma_species[0].degrees_of_fredom"


def test_plasma_species_typo_rejects_through_the_mcp_tool():
    pytest.importorskip("mcp.server.fastmcp")
    from quantity_quality.mcp_server import create_mcp_server

    tool = create_mcp_server()._tool_manager._tools["calculate_stream"]
    with pytest.raises(qq.StreamCalculationError) as error:
        tool.fn(plasma_request(degrees_of_fredom=1000))
    assert error.value.code == "unknown_input"
    assert error.value.field == "plasma_species[0].degrees_of_fredom"
