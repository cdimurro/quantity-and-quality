import pytest
from jsonschema import validate

import quantity_quality as qq


@pytest.mark.parametrize(
    ("record", "expected_rate"),
    [
        (qq.thermal(1, "MW_th", source_c=80, sink_c=20), 0.170),
        (qq.report(1, "MW_e", fx=1), 1),
    ],
)
def test_direct_power_records_serialize_as_rates(record, expected_rate):
    payload = record.as_dict()

    assert payload["type"] == "power"
    assert payload["power"] == 1
    assert payload["accessible_exergy_rate"] == pytest.approx(expected_rate, abs=0.001)
    assert payload["accessible_exergy_rate_unit"] == "MW_ex"
    assert payload["accessible_exergy_mw"] == pytest.approx(expected_rate, abs=0.001)
    assert not {"quantity", "accessible_exergy", "accessible_exergy_unit"} & payload.keys()
    assert "accessible_exergy_mwh" not in payload
    validate(payload, qq.load_record_schema())


@pytest.mark.parametrize("create_record", [qq.report, qq.QuantityQualityRecord])
def test_direct_records_reject_unsupported_units(create_record):
    with pytest.raises(ValueError, match="not a supported energy or power unit"):
        create_record(1, "bananas", exergy_factor=1)


@pytest.mark.parametrize("unit", ["MWh_e", "MW_e"])
def test_direct_records_reject_nonfinite_accessible_exergy(unit):
    with pytest.raises(ValueError, match="accessible exergy must be finite"):
        qq.report(1e308, unit, fx=2)


@pytest.mark.parametrize(
    ("record", "expected_exergy", "expected_unit"),
    [
        (qq.thermal(1, "MWh_th", source_c=80, sink_c=20), 0.170, "MWh_ex"),
        (qq.report(1, "MWh_e", fx=1), 1, "MWh_ex"),
        (qq.report(1000, "kWh", fx=0.5), 500, "kWh_ex"),
    ],
)
def test_direct_energy_records_keep_energy_fields(record, expected_exergy, expected_unit):
    payload = record.as_dict()

    assert payload["type"] == "energy"
    assert payload["quantity"] == record.quantity
    assert payload["accessible_exergy"] == pytest.approx(expected_exergy, abs=0.001)
    assert payload["accessible_exergy_unit"] == expected_unit
    assert not {"power", "accessible_exergy_rate", "accessible_exergy_rate_unit"} & payload.keys()
    assert "accessible_exergy_mw" not in payload
    validate(payload, qq.load_record_schema())
