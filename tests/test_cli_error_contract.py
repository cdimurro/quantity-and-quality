import json

from quantity_quality.cli import main


def test_json_cli_rejects_reversed_heat_temperatures(capsys):
    exit_code = main(
        [
            "calc",
            "thermal",
            "--quantity",
            "1",
            "--unit",
            "MWh_th",
            "--source-c",
            "10",
            "--sink-c",
            "20",
            "--json",
        ]
    )

    captured = capsys.readouterr()
    assert exit_code == 2
    assert captured.out == ""
    payload = json.loads(captured.err)
    assert payload["ok"] is False
    assert payload["error"]["code"] == "invalid_input"
    assert payload["error"]["field"] == "source_c"
    assert payload["error"]["message"]


def test_json_cli_rejects_nonfinite_custom_quantity(capsys):
    exit_code = main(
        ["calc", "custom", "--quantity", "nan", "--unit", "MWh", "--fx", "0.5", "--json"]
    )

    captured = capsys.readouterr()
    assert exit_code == 2
    assert captured.out == ""
    payload = json.loads(captured.err)
    assert payload["ok"] is False
    assert payload["error"]["code"] == "invalid_input"
    assert payload["error"]["field"] == "quantity"
    assert payload["error"]["message"]


def test_json_cli_rejects_unknown_fuel_preset(capsys):
    exit_code = main(
        ["calc", "fuel", "--quantity", "1", "--fuel", "unobtainium", "--basis", "HHV", "--json"]
    )

    captured = capsys.readouterr()
    assert exit_code == 2
    assert captured.out == ""
    payload = json.loads(captured.err)
    assert payload["ok"] is False
    assert payload["error"]["code"] == "invalid_input"
    assert payload["error"]["field"] == "fuel"
    assert payload["error"]["message"]


def test_json_cli_rejects_malformed_notation(capsys):
    exit_code = main(["parse", "not an energy record", "--json"])

    captured = capsys.readouterr()
    assert exit_code == 2
    assert captured.out == ""
    payload = json.loads(captured.err)
    assert payload["ok"] is False
    assert payload["error"]["code"] == "invalid_input"
    assert payload["error"]["field"] == "notation"
    assert payload["error"]["message"]


def test_json_cli_preserves_typed_invalid_json_error(capsys):
    assert main(["calculate", "{broken}", "--json"]) == 2

    captured = capsys.readouterr()
    assert captured.out == ""
    assert json.loads(captured.err) == {
        "ok": False,
        "error": {"code": "invalid_json", "message": "stream request must be valid JSON"},
    }


def test_json_cli_preserves_verify_mismatch_exit_code(capsys):
    assert main(["verify", "1 MWh_th, fx = 0.900 [Th = 80 C, T0 = 20 C]", "--json"]) == 1

    captured = capsys.readouterr()
    assert captured.err == ""
    payload = json.loads(captured.out)
    assert payload["verifiable"] is True
    assert payload["agrees"] is False


def test_cli_preserves_documented_thermal_demonstration(capsys):
    assert (
        main(
            [
                "calc",
                "thermal",
                "--quantity",
                "1",
                "--unit",
                "MWh_th",
                "--source-c",
                "80",
                "--sink-c",
                "20",
            ]
        )
        == 0
    )

    captured = capsys.readouterr()
    assert captured.err == ""
    assert captured.out.startswith(
        "80 C heat to 20 C sink\n"
        "report: 1 MWh_th, fx = 0.170 [Th = 80 C, T0 = 20 C]\n"
        "accessible exergy: 0.169899 MWh_ex\n"
    )
