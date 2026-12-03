import pytest

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient

from quantity_quality.api_server import create_app


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("QQ_MCP_HTTP_ENABLED", "0")
    monkeypatch.setenv("QQ_API_REQUIRE_KEY", "0")
    monkeypatch.setenv("QQ_API_EMAIL_MODE", "disabled")
    monkeypatch.setenv("QQ_API_KEY_DB", str(tmp_path / "keys.sqlite3"))
    with TestClient(create_app(), raise_server_exceptions=False) as http_client:
        yield http_client


@pytest.mark.parametrize(
    ("field", "value"),
    [("quantity", True), ("quantity", False), ("quantity", "1"), ("source_c", True)],
)
def test_calculation_rejects_coerced_measurements(client, field, value):
    payload = {
        "stream_type": "heat",
        "quantity": 1,
        "unit": "MWh_th",
        "source_c": 80,
        "sink_c": 20,
    }
    payload[field] = value
    response = client.post("/v1/calculate", json=payload)
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", field]


def test_report_rejects_conflicting_factor_aliases(client):
    response = client.post(
        "/v1/report",
        json={"quantity": 1, "unit": "MWh", "fx": 0.1, "exergy_factor": 0.9},
    )
    assert response.status_code == 400
    detail = response.json()["detail"]
    assert detail["code"] == "invalid_input"
    assert "disagree" in detail["message"]


@pytest.mark.parametrize("value", [True, False, "1"])
def test_accounting_rejects_coerced_final_quantity(client, value):
    response = client.post(
        "/v1/account",
        json={"final": {"quantity": value, "unit": "MWh_e", "fx": 1}},
    )
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "final", "quantity"]


@pytest.mark.parametrize("value", [1, "true"])
def test_calculation_requires_real_boolean_values(client, value):
    response = client.post(
        "/v1/calculate",
        json={
            "stream_type": "thermonuclear",
            "reaction_preset": "dt_fusion",
            "reaction_count": 1e20,
            "identical_reactants": value,
        },
    )
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "identical_reactants"]


@pytest.mark.parametrize("quantity", [1, 1.5])
def test_valid_json_numbers_keep_calculation_and_accounting(client, quantity):
    calculation = client.post(
        "/v1/calculate",
        json={"stream_type": "electricity", "quantity": quantity, "unit": "MWh_e"},
    )
    assert calculation.status_code == 200
    assert calculation.json()["record"]["accessible_exergy"] == quantity
    accounting = client.post(
        "/v1/account",
        json={"final": {"quantity": quantity, "unit": "MWh_e", "fx": 1}},
    )
    assert accounting.status_code == 200
    assert accounting.json()["stages"]["final"]["exergy_mwh"] == quantity


@pytest.mark.parametrize(
    "factors", [{"fx": 0.5}, {"exergy_factor": 0.5}, {"fx": 0.5, "exergy_factor": 0.5}]
)
def test_report_keeps_valid_factor_aliases(client, factors):
    response = client.post("/v1/report", json={"quantity": 2, "unit": "MWh", **factors})
    assert response.status_code == 200
    assert response.json()["record"]["accessible_exergy"] == 1


def test_calculation_keeps_typed_domain_error(client):
    response = client.post(
        "/v1/calculate", json={"stream_type": "heat", "quantity": 1, "unit": "MWh_th"}
    )
    assert response.status_code == 400
    assert response.json()["detail"] == {
        "code": "missing_input",
        "message": "source_c is required",
        "field": "source_c",
    }


@pytest.mark.parametrize(
    ("path", "payload", "location"),
    [
        (
            "/v1/calculate",
            '{"stream_type":"electricity","quantity":1e400,"unit":"MWh_e"}',
            ["body", "quantity"],
        ),
        (
            "/v1/account",
            '{"final":{"quantity":1e400,"unit":"MWh_e","fx":1}}',
            ["body", "final", "quantity"],
        ),
    ],
)
def test_rejects_nonfinite_json_number(client, path, payload, location):
    response = client.post(path, content=payload, headers={"Content-Type": "application/json"})
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == location


@pytest.mark.parametrize("value", [True, False])
def test_calculation_accepts_real_boolean_values(client, value):
    response = client.post(
        "/v1/calculate",
        json={
            "stream_type": "thermonuclear",
            "reaction_preset": "dt_fusion",
            "reaction_count": 1e20,
            "identical_reactants": value,
        },
    )
    assert response.status_code == 200
    assert response.json()["record"]["quantity"] == pytest.approx(78.328635 / 1000)
