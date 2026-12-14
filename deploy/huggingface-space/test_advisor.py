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
    assert catalog["direct_tool_count"] >= 30
    assert catalog["total_exergy_lab_tools"] >= 60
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
    assert body["file_uploads_supported"] is True
    assert body["file_downloads_supported"] is True
