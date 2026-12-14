"""Unit and smoke tests for the Energy Advisor backend modules."""

from __future__ import annotations

import sys
from pathlib import Path

from fastapi.testclient import TestClient

DEPLOY_DIR = Path(__file__).resolve().parent
if str(DEPLOY_DIR) not in sys.path:
    sys.path.insert(0, str(DEPLOY_DIR))

from advisor_standard_tools import _is_safe_public_url, query_ledger_sql, run_python  # noqa: E402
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


def test_tool_registry_all_four_exergy_lab_layers():
    reg = AdvisorToolRegistry()
    catalog = reg.public_catalog()
    assert catalog["direct_tool_count"] >= 30
    assert catalog["total_exergy_lab_tools"] >= 60
    for layer in ("qq", "ledger", "imperative", "infophys", "standard"):
        assert catalog["layers"][layer]["available"] is True

    # Layer 2: quantity-and-quality
    th = reg.execute("qq_thermal_exergy", {"quantity": 10.0, "source_c": 150.0, "sink_c": 20.0})
    assert th["ok"] is True
    assert abs(th["result"]["fx"] - (1 - 293.15 / 423.15)) < 1e-4

    # Layer 3: exergy-ledger (if DB present locally)
    if reg.ledger_db_path.exists():
        assert reg.ledger_record_count() > 20_000
        src = reg.execute("ledger_list_sources", {})
        assert src["ok"] is True
        sql_ok = query_ledger_sql("SELECT COUNT(*) AS n FROM records", reg.ledger_db_path)
        assert sql_ok["ok"] is True and sql_ok["rows"][0]["n"] > 20_000
        sql_bad = query_ledger_sql("DELETE FROM records", reg.ledger_db_path)
        assert sql_bad["ok"] is False

    # Layer 4: exergy-imperative
    opt = reg.execute(
        "imperative_optimize_exergy_matching_tool",
        {"demand_energy_mwh": 100.0, "demand_temp_c": 85.0},
    )
    assert opt["ok"] is True

    # Layer 5: information-physics
    examples = reg.execute(
        "exergy_lab_invoke", {"tool_name": "infophys_list_worked_examples", "arguments": {}}
    )
    assert examples["ok"] is True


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
    assert "muse-ember" in body["model"]
    assert body["direct_tool_count"] >= 30
