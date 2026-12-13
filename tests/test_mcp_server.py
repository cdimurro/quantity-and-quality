from __future__ import annotations

import io
import json

import pytest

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
