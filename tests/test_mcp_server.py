from __future__ import annotations

import io
import json

import pytest
from jsonschema import Draft202012Validator

from quantity_quality import __version__
from quantity_quality.mcp_server import create_mcp_server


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


def test_mcp_server_exposes_keyless_calculation_tools():
    server = create_mcp_server()
    init = _rpc(server, "initialize")
    assert init["serverInfo"]["name"] == "Quantity and Quality"
    assert "tools" in init["capabilities"]

    listed = _rpc(server, "tools/list")
    tool_names = {tool["name"] for tool in listed["tools"]}
    assert {
        "calculate_stream",
        "account_energy",
        "report_energy",
        "thermal_exergy",
        "cooling_exergy",
        "capabilities",
        "registry",
        "tiers",
        "reference_examples",
        "reference_example",
    } <= tool_names

    result = _call_tool(
        server,
        "thermal_exergy",
        {
            "quantity": 1,
            "source_c": 80,
            "sink_c": 20,
            "unit": "MWh_th",
        },
    )
    assert result["exergy_factor"] == pytest.approx(1 - 293.15 / 353.15)
    assert result["accessible_exergy_unit"] == "MWh_ex"


def test_mcp_stream_tool_uses_the_unified_calculation_contract():
    server = create_mcp_server()
    result = _call_tool(
        server,
        "calculate_stream",
        {
            "request": {
                "stream_type": "heat",
                "mass": 1000,
                "specific_heat_kj_kg_k": 4.186,
                "source_c": 80,
                "return_c": 50,
                "sink_c": 20,
            }
        },
    )
    assert result["method_id"] == "thermal.sensible.integrated.v1"
    assert result["distinguishability"]["basis"] == "sensible_temperature_path"


def test_mcp_stdio_roundtrip_and_unknown_tool_error():
    server = create_mcp_server()
    messages = [
        {"jsonrpc": "2.0", "id": 1, "method": "ping"},
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {"name": "no_such_tool", "arguments": {}},
        },
    ]
    stdin = io.BytesIO(b"".join(json.dumps(msg).encode("utf-8") + b"\n" for msg in messages))
    stdout = io.BytesIO()
    assert server.run_stdio(stdin=stdin, stdout=stdout) == 0
    lines = [json.loads(line) for line in stdout.getvalue().splitlines() if line]
    assert lines[0] == {"jsonrpc": "2.0", "id": 1, "result": {}}
    assert lines[1]["id"] == 2
    assert lines[1]["error"]["code"] == -32601


@pytest.mark.parametrize("protocol", ["2024-11-05", "2025-11-25"])
def test_mcp_advertises_flat_state_change_fields_and_solves_steam(protocol):
    pytest.importorskip("CoolProp")
    server = create_mcp_server()
    _rpc(server, "initialize", {"protocolVersion": protocol})
    spec = next(
        tool for tool in _rpc(server, "tools/list")["tools"] if tool["name"] == "calculate_stream"
    )
    steam = {
        "stream_type": "fluid",
        "fluid": "Water",
        "mass": 1000,
        "inlet_pressure_pa": 1_000_000,
        "inlet_vapor_quality": 1,
        "outlet_pressure_pa": 1_000_000,
        "outlet_vapor_quality": 0,
        "reference_temperature_c": 20,
        "reported_energy_basis": "enthalpy_change",
        "output_unit": "kWh",
    }
    properties = spec["inputSchema"]["properties"]["request"]["properties"]
    assert set(steam) <= properties.keys()
    assert "absolute pressure in Pa" in spec["description"]
    Draft202012Validator(spec["inputSchema"]).validate({"request": steam})
    actual = _call_tool(server, "calculate_stream", {"request": steam})
    assert actual["quantity"] == pytest.approx(559.60931507812)
    assert actual["accessible_exergy"] == pytest.approx(197.4915919769933)
    assert actual["accessible_exergy_unit"] == "kWh_ex"


FIXTURES = {
    "calculate_stream": {"request": {"stream_type": "electricity", "quantity": 1, "unit": "MWh_e"}},
    "account_energy": {"request": {"final": {"quantity": 1, "unit": "MWh_e", "fx": 1}}},
    "report_energy": {"quantity": 100, "unit": "kW", "exergy_factor": 0.7},
    "thermal_exergy": {"quantity": 1, "source_c": 80},
    "cooling_exergy": {"quantity": 1, "cold_service_c": 7, "ambient_sink_c": 30},
    "capabilities": {},
    "assess_exergy_match": {"source_fx": 1, "demand_fx": 0.2},
    "thermal_cascade_match": {"source_temp_c": 180, "demands": [[110, 1], [65, 2]]},
    "minimum_separation_work": {"target_mole_fraction": 0.005, "molar_mass_g_per_mol": 63.546},
    "circularity_exergy_advantage": {
        "virgin_mole_fraction": 0.006,
        "secondary_mole_fraction": 0.85,
        "molar_mass_g_per_mol": 63.546,
    },
    "registry": {},
    "tiers": {},
    "reference_examples": {"category": "electrical"},
    "reference_example": {"reference_id": "electricity-delivered"},
}


@pytest.mark.parametrize("protocol", ["2025-06-18", "2025-11-25"])
def test_every_tool_has_a_valid_structured_output_and_legacy_text(protocol):
    server = create_mcp_server()
    legacy = create_mcp_server()
    init = _rpc(server, "initialize", {"protocolVersion": protocol})
    assert init["serverInfo"]["version"] == __version__ == "0.15.0"
    assert init["protocolVersion"] == protocol
    assert not any("outputSchema" in t for t in _rpc(legacy, "tools/list")["tools"])

    tools = _rpc(server, "tools/list")["tools"]
    assert {tool["name"] for tool in tools} == FIXTURES.keys()
    for tool in tools:
        name = tool["name"]
        assert tool["annotations"] == {
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        }
        Draft202012Validator.check_schema(tool["inputSchema"])
        Draft202012Validator.check_schema(tool["outputSchema"])
        validator = Draft202012Validator(tool["outputSchema"])
        params = {"name": name, "arguments": FIXTURES[name]}
        actual = _rpc(server, "tools/call", params)
        historical = _rpc(legacy, "tools/call", params)
        assert actual["isError"] is False, actual
        assert actual["content"] == historical["content"]
        assert "structuredContent" not in historical
        text = json.loads(actual["content"][0]["text"])
        expected = {"items": text} if isinstance(text, list) else text
        assert actual["structuredContent"] == expected
        validator.validate(expected)


def test_protocol_with_no_structured_support_and_error_recovery():
    server = create_mcp_server()
    assert (
        _rpc(server, "initialize", {"protocolVersion": "2024-11-05"})["protocolVersion"]
        == "2024-11-05"
    )
    tools = _rpc(server, "tools/list")["tools"]
    assert len(tools) == 14
    assert all("outputSchema" not in tool and "annotations" not in tool for tool in tools)
    assert (
        _rpc(server, "initialize", {"protocolVersion": "2025-03-26"})["protocolVersion"]
        == "2025-03-26"
    )
    assert all("outputSchema" not in tool for tool in _rpc(server, "tools/list")["tools"])
    assert (
        _rpc(server, "initialize", {"protocolVersion": "2099-01-01"})["protocolVersion"]
        == "2025-11-25"
    )
    result = _rpc(
        server, "tools/call", {"name": "reference_example", "arguments": {"reference_id": "bad-id"}}
    )
    assert result["isError"]
    assert "structuredContent" not in result
    assert json.loads(result["content"][0]["text"])["code"] == "unknown_reference"
