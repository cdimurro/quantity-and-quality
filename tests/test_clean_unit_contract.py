"""Row-level unit validation must retain the rest of a cleaning batch."""

import pytest

import quantity_quality as qq


@pytest.mark.parametrize(
    "bad",
    [
        {"quantity": 1, "unit": "bananas", "fx": 1},
        {"power": 1, "unit": "MWh", "fx": 1},
        {"quantity": 1, "unit": "MW", "fx": 1},
    ],
)
def test_annotation_and_cleaning_retain_unit_errors_and_valid_rows(bad):
    annotated = qq.annotate_record(bad)
    assert not annotated.ok
    assert any(issue.field == "unit" for issue in annotated.issues)
    assert annotated.record["accessible_exergy"] is None
    assert annotated.record.get("accessible_exergy_rate") is None
    assert annotated.record["needs_attention"]

    rows = qq.clean_records(
        [
            {"quantity": 2, "unit": "MWh_e", "fx": 1},
            bad,
            {"power": 3, "unit": "MW_e", "fx": 1},
        ]
    )
    assert len(rows) == 3
    assert rows[0]["accessible_exergy"] == 2
    assert rows[1]["issues"]
    assert rows[1]["accessible_exergy"] is None
    assert rows[1].get("accessible_exergy_rate") is None
    assert rows[2]["type"] == "power"
    assert rows[2]["accessible_exergy_rate"] == 3


def test_validate_returns_unit_issues_without_aborting_the_mixed_batch(monkeypatch):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from quantity_quality.api_server import create_app

    monkeypatch.setenv("QQ_API_REQUIRE_KEY", "0")
    monkeypatch.setenv("QQ_MCP_HTTP_ENABLED", "0")
    bad = [
        {"quantity": 1, "unit": "bananas", "fx": 1},
        {"power": 1, "unit": "MWh", "fx": 1},
        {"quantity": 1, "unit": "MW", "fx": 1},
    ]
    response = TestClient(create_app()).post(
        "/v1/validate",
        json={
            "records": [
                {"quantity": 2, "unit": "MWh_e", "fx": 1},
                *bad,
                {"power": 3, "unit": "MW_e", "fx": 1},
            ]
        },
    )
    assert response.status_code == 200
    result = response.json()
    assert not result["ok"]
    assert result["clean_records"] == 2
    assert result["invalid_records"] == 3
    assert {issue["row"] for issue in result["issues"]} == {2, 3, 4}
    assert result["records"][0]["accessible_exergy"] == 2
    assert result["records"][-1]["accessible_exergy_rate"] == 3
    for row in result["records"][1:-1]:
        assert row["accessible_exergy"] is None
        assert row.get("accessible_exergy_rate") is None
        assert row["needs_attention"]


@pytest.mark.parametrize(
    "rate",
    [
        {"notation": "1 MW_e, fx = 1.0"},
        {"power": 1, "unit": "MW_e", "fx": 1, "notation": "1 MW_e, fx = 1.0"},
    ],
)
def test_power_notation_remains_a_rate_in_single_record_cleaning(rate):
    clean = qq.clean_record(rate)
    assert not clean.get("issues")
    assert clean["type"] == "power"
    assert clean["power"] == 1
    assert clean["accessible_exergy_rate"] == 1
    assert "quantity" not in clean


def test_power_and_energy_notation_keep_their_kind_in_a_mixed_cleaning_batch():
    rows = qq.clean_records(
        [
            {"notation": "1 MW_e, fx = 1.0"},
            {"power": 1, "unit": "MWh_e", "fx": 1},
            {"notation": "2 MWh_e, fx = 1.0"},
        ]
    )
    assert not rows[0].get("issues")
    assert rows[0]["accessible_exergy_rate"] == 1
    assert "quantity" not in rows[0]
    assert rows[1]["issues"][0]["field"] == "unit"
    assert rows[1]["accessible_exergy"] is None
    assert not rows[2].get("issues")
    assert rows[2]["accessible_exergy"] == 2


def test_validate_accepts_power_notation_and_preserves_the_bad_row(monkeypatch):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from quantity_quality.api_server import create_app

    monkeypatch.setenv("QQ_API_REQUIRE_KEY", "0")
    monkeypatch.setenv("QQ_MCP_HTTP_ENABLED", "0")
    response = TestClient(create_app()).post(
        "/v1/validate",
        json={
            "records": [
                {"notation": "1 MW_e, fx = 1.0"},
                {"quantity": 1, "unit": "MW_e", "fx": 1},
                {"notation": "2 MWh_e, fx = 1.0"},
            ]
        },
    )
    assert response.status_code == 200
    result = response.json()
    assert not result["ok"]
    assert result["clean_records"] == 2
    assert result["invalid_records"] == 1
    assert result["records"][0]["accessible_exergy_rate"] == 1
    assert result["issues"][0]["row"] == 2
    assert result["issues"][0]["field"] == "unit"
    assert result["records"][2]["accessible_exergy"] == 2


def test_serialized_power_record_cleans_without_inventing_accumulated_quantity():
    serialized = qq.report(1, "MW_e", fx=1).as_dict()
    cleaned = qq.clean_record(serialized)
    assert not cleaned.get("issues")
    assert cleaned["power"] == serialized["power"]
    assert cleaned["accessible_exergy_rate"] == serialized["accessible_exergy_rate"]
    assert "quantity" not in cleaned
