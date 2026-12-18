from __future__ import annotations

import math
from pathlib import Path
from typing import Iterable, List, Mapping, Optional, Union

from .core import (
    EnergyReport,
    chemical_exergy_factor,
    cooling_exergy_factor_c,
    parse_energy_notation,
    petela_exergy_factor,
    sensible_cooling_exergy_factor_c,
    sensible_heat_exergy_factor_c,
    thermal_exergy_factor_c,
    verify_notation,
)
from .diagnostics import exergy_capital_efficiency
from .model import QuantityQualityRecord
from .reference import extract_temperature_context, get_reference_example
from .units import convert_energy, convert_power, is_energy_unit, is_power_unit, split_unit

DEFAULT_SINK_C = 20.0

FUEL_FACTORS = {
    "methane": {"HHV": 0.93, "LHV": 1.04},
    "natural_gas": {"HHV": 0.93, "LHV": 1.04},
    "hydrogen": {"HHV": 0.83, "LHV": 0.98},
    "diesel": {"LHV": 1.06},
    "gasoline": {"LHV": 1.07},
    "crude_oil": {"LHV": 1.06},
    "coal": {"LHV": 1.05},
}

FUEL_SYMBOLS = {
    "methane": "CH4",
    "natural_gas": "NG",
    "hydrogen": "H2",
    "diesel": "diesel",
    "gasoline": "gasoline",
    "crude_oil": "crude",
    "coal": "coal",
    "biomass": "biomass",
    "biogas": "biogas",
    "syngas": "syngas",
    "ammonia": "NH3",
    "methanol": "CH3OH",
    "ethanol": "C2H5OH",
    "propane": "C3H8",
    "lpg": "LPG",
    "biodiesel": "biodiesel",
    "renewable_diesel": "renewable_diesel",
    "jet_fuel": "jet_fuel",
}


def report(
    quantity: float,
    unit: str,
    fx: Optional[float] = None,
    *,
    exergy_factor: Optional[float] = None,
    reference: str = "",
    boundary: str = "",
    basis: str = "",
    label: Optional[str] = None,
    method: str = "supplied",
    tier: str = "",
) -> QuantityQualityRecord:
    """Create the simplest possible Quantity + Quality record.

    This is the adoption entry point: provide a quantity, a unit, and `fx`.
    Context can be added later for auditability.
    """

    factor = _resolve_factor(fx, exergy_factor)
    warnings = _context_warnings(unit=unit, reference=reference, boundary=boundary, basis=basis)
    return QuantityQualityRecord(
        quantity=quantity,
        unit=unit,
        exergy_factor=factor,
        reference=reference,
        boundary=boundary,
        basis=basis,
        method=method,
        tier=tier,
        label=label,
        warnings=tuple(warnings),
    )


def from_notation(text: str, **context: object) -> QuantityQualityRecord:
    """Parse short or full notation without discarding its audit context."""

    parsed = parse_energy_notation(text)
    values = dict(context)
    source_c = values.pop("source_c", parsed.source_c)
    return_c = values.pop("return_c", parsed.return_c)
    sink_c = values.pop("sink_c", parsed.sink_c)
    cold_service_c = values.pop("cold_service_c", parsed.cold_service_c)
    ambient_sink_c = values.pop(
        "ambient_sink_c",
        parsed.sink_c if parsed.cold_service_c is not None else None,
    )
    energy_basis = values.pop("energy_basis", parsed.energy_basis)

    method = str(values.pop("method", "supplied"))
    tier = str(values.pop("tier", ""))
    reference = str(values.pop("reference", ""))
    boundary = str(values.pop("boundary", ""))
    basis = str(values.pop("basis", ""))
    label = values.pop("label", None)
    if values:
        unexpected = ", ".join(sorted(values))
        raise TypeError(f"unexpected notation context: {unexpected}")

    method_id = None
    if source_c is not None and return_c is not None and sink_c is not None:
        method = "thermal" if method == "supplied" else method
        method_id = "thermal.sensible.integrated.v1"
        tier = tier or "F2"
        reference = reference or f"T0 = {float(sink_c):g} C"
        boundary = boundary or "sensible heat stream"
        basis = basis or (
            "integrated sensible-heat factor, "
            f"supply={float(source_c):g} C, return={float(return_c):g} C, "
            f"sink={float(sink_c):g} C"
        )
    elif source_c is not None and sink_c is not None:
        method = "thermal" if method == "supplied" else method
        tier = tier or "F2"
        reference = reference or f"T0 = {float(sink_c):g} C"
        boundary = boundary or "thermal stream"
        basis = basis or (f"Carnot factor, source={float(source_c):g} C, sink={float(sink_c):g} C")
    elif cold_service_c is not None and ambient_sink_c is not None:
        method = "cooling" if method == "supplied" else method
        tier = tier or "F2"
        reference = reference or f"T0 = {float(ambient_sink_c):g} C"
        boundary = boundary or "cooling service boundary"
        basis = basis or (
            "minimum work potential per unit cooling service, "
            f"cold={float(cold_service_c):g} C, ambient={float(ambient_sink_c):g} C"
        )

    warnings = _context_warnings(
        unit=parsed.unit,
        reference=reference,
        boundary=boundary,
        basis=basis,
    )
    verification = verify_notation(text)
    if verification.verifiable and not verification.agrees:
        warnings.append("stated Exergy Factor does not agree with the temperatures in the notation")

    return QuantityQualityRecord(
        quantity=parsed.quantity,
        unit=parsed.unit,
        exergy_factor=parsed.exergy_factor,
        reference=reference,
        boundary=boundary,
        basis=basis,
        method=method,
        tier=tier,
        label=str(label) if label is not None else None,
        source_c=float(source_c) if source_c is not None else None,
        return_c=float(return_c) if return_c is not None else None,
        sink_c=float(sink_c) if sink_c is not None else None,
        cold_service_c=(float(cold_service_c) if cold_service_c is not None else None),
        ambient_sink_c=(float(ambient_sink_c) if ambient_sink_c is not None else None),
        energy_basis=str(energy_basis) if energy_basis is not None else None,
        method_id=method_id,
        warnings=tuple(warnings),
    )


def thermal(
    quantity: float = 1.0,
    unit: str = "MWh_th",
    *,
    source_c: float,
    sink_c: Optional[float] = None,
    return_c: Optional[float] = None,
    reference: str = "",
    boundary: str = "thermal stream",
    basis: str = "",
    label: Optional[str] = None,
) -> QuantityQualityRecord:
    """Create a self-verifying thermal stream record.

    If ``return_c`` is given, uses the constant-cp sensible log-mean temperature
    model (F3). If ``sink_c`` is omitted, the paper default ``T0 = 20 C`` is used.
    """

    if not (is_energy_unit(unit) or is_power_unit(unit)):
        raise ValueError(f"{unit} is not a supported energy or power unit")
    base, carrier = split_unit(unit)
    if carrier and carrier != "_th":
        raise ValueError(f"{unit} conflicts with the thermal carrier")
    if not carrier:
        base = base if "_" in unit else unit
        unit = f"{base}_th"
    assumptions = []
    if sink_c is None:
        sink_c = DEFAULT_SINK_C
        assumptions.append("default reference sink assumed: T0 = 20 C")
    if return_c is not None:
        factor = sensible_heat_exergy_factor_c(source_c, return_c, sink_c)
        t_s, t_r = float(source_c) + 273.15, float(return_c) + 273.15
        t_lm_c = (t_s - t_r) / math.log(t_s / t_r) - 273.15
        default_basis = (
            f"sensible log-mean Carnot factor, supply={source_c:g} C, "
            f"return={return_c:g} C (T_lm={t_lm_c:.2f} C), sink={sink_c:g} C"
        )
        default_label = f"{source_c:g}->{return_c:g} C sensible heat to {sink_c:g} C sink"
        tier = "F3"
        metadata = {"return_c": float(return_c), "log_mean_temperature_c": t_lm_c}
    else:
        factor = thermal_exergy_factor_c(source_c, sink_c)
        default_basis = f"Carnot factor, source={source_c:g} C, sink={sink_c:g} C"
        default_label = f"{source_c:g} C heat to {sink_c:g} C sink"
        tier = "F2"
        metadata = {}
    return QuantityQualityRecord(
        quantity=quantity,
        unit=unit,
        exergy_factor=factor,
        reference=reference or f"T0 = {sink_c:g} C",
        boundary=boundary,
        basis=basis or default_basis,
        method="thermal",
        tier=tier,
        label=label or default_label,
        source_c=source_c,
        sink_c=sink_c,
        assumptions=tuple(assumptions),
        metadata=metadata,
    )


def electricity(
    quantity: float = 1.0,
    unit: str = "MWh",
    *,
    boundary: str = "electrical delivery boundary",
    label: Optional[str] = None,
) -> QuantityQualityRecord:
    """Create an electricity record using the standard work-quality convention `fx = 1`."""

    return QuantityQualityRecord(
        quantity=quantity,
        unit=unit,
        exergy_factor=1.0,
        reference="electrical work boundary",
        boundary=boundary,
        basis="electrical work potential per unit delivered electricity",
        method="electricity",
        tier="F1",
        label=label or "electricity",
    )


def cooling(
    quantity: float = 1.0,
    unit: str = "MWh_cooling",
    *,
    cold_service_c: float,
    ambient_sink_c: float,
    return_c: Optional[float] = None,
    boundary: str = "cooling service boundary",
    label: Optional[str] = None,
) -> QuantityQualityRecord:
    """Create a cooling-service record (isothermal or sensible chilled-loop when return_c is given)."""

    if return_c is not None:
        factor = sensible_cooling_exergy_factor_c(cold_service_c, return_c, ambient_sink_c)
        t_s, t_r = float(cold_service_c) + 273.15, float(return_c) + 273.15
        t_lm_c = (t_r - t_s) / math.log(t_r / t_s) - 273.15
        basis = (
            "sensible log-mean minimum work potential per unit cooling service, "
            f"supply={cold_service_c:g} C, return={return_c:g} C "
            f"(T_lm={t_lm_c:.2f} C), ambient={ambient_sink_c:g} C"
        )
        default_label = (
            f"{cold_service_c:g}->{return_c:g} C cooling against {ambient_sink_c:g} C ambient"
        )
        tier = "F3"
        metadata = {"return_c": float(return_c), "log_mean_temperature_c": t_lm_c}
    else:
        factor = cooling_exergy_factor_c(cold_service_c, ambient_sink_c)
        basis = (
            "minimum work potential per unit cooling service, "
            f"cold={cold_service_c:g} C, ambient={ambient_sink_c:g} C"
        )
        default_label = f"{cold_service_c:g} C cooling against {ambient_sink_c:g} C ambient"
        tier = "F2"
        metadata = {}
    return QuantityQualityRecord(
        quantity=quantity,
        unit=unit,
        exergy_factor=factor,
        reference=f"T0 = {ambient_sink_c:g} C",
        boundary=boundary,
        basis=basis,
        method="cooling",
        tier=tier,
        label=label or default_label,
        cold_service_c=cold_service_c,
        ambient_sink_c=ambient_sink_c,
        metadata=metadata,
    )


def solar(
    quantity: float = 1.0,
    unit: str = "MWh_solar",
    *,
    reference_c: float = DEFAULT_SINK_C,
    reference: str = "",
    boundary: str = "solar resource boundary",
    basis: str = "",
    label: Optional[str] = None,
) -> QuantityQualityRecord:
    """Create a solar radiation record using the Petela radiation factor."""

    factor = petela_exergy_factor(reference_c + 273.15)
    return QuantityQualityRecord(
        quantity=quantity,
        unit=unit,
        exergy_factor=factor,
        reference=reference or f"T0 = {reference_c:g} C",
        boundary=boundary,
        basis=basis or "Petela radiation factor",
        method="solar",
        tier="F2",
        label=label or f"solar radiation at {reference_c:g} C reference",
        sink_c=reference_c,
    )


def chemical(
    quantity: float,
    unit: str,
    *,
    chemical_exergy: float,
    energy_basis: float,
    basis_label: str = "declared energy basis",
    boundary: str = "fuel inventory or fuel-flow meter",
    label: Optional[str] = None,
) -> QuantityQualityRecord:
    """Create a chemical energy record from chemical exergy and an energy denominator."""

    factor = chemical_exergy_factor(chemical_exergy, energy_basis)
    return QuantityQualityRecord(
        quantity=quantity,
        unit=unit,
        exergy_factor=factor,
        reference=basis_label,
        boundary=boundary,
        basis="chemical exergy divided by declared energy basis",
        method="chemical",
        tier="F2",
        label=label or "chemical energy",
        energy_basis=basis_label,
        metadata={"chemical_exergy": chemical_exergy, "energy_basis": energy_basis},
    )


def fuel(
    quantity: float,
    fuel: str,
    *,
    basis: str = "HHV",
    unit: Optional[str] = None,
    boundary: str = "fuel inventory or fuel-flow meter",
) -> QuantityQualityRecord:
    """Create a common fuel record with a bundled Exergy Factor preset."""

    fuel_key = fuel.lower().replace(" ", "_").replace("-", "_")
    basis_key = basis.upper()
    try:
        factor = FUEL_FACTORS[fuel_key][basis_key]
    except KeyError as exc:
        known = ", ".join(sorted(FUEL_FACTORS))
        raise ValueError(
            f"unknown fuel/basis preset: {fuel} {basis}. Known fuels: {known}"
        ) from exc
    return QuantityQualityRecord(
        quantity=quantity,
        unit=unit or _fuel_unit(fuel_key, basis_key),
        exergy_factor=factor,
        reference=f"declared {basis_key} energy basis",
        boundary=boundary,
        basis=f"chemical exergy divided by {basis_key}",
        method="fuel",
        tier="F1",
        label=f"{fuel_key.replace('_', ' ')} on {basis_key} basis",
        fuel=fuel_key,
        energy_basis=basis_key,
    )


def fission(
    quantity: float,
    fx: float,
    *,
    unit: str = "MWh_fission",
    isotope: str = "",
    enrichment: str = "",
    burnup: str = "",
    boundary: str = "nuclear fuel inventory",
    label: Optional[str] = None,
) -> QuantityQualityRecord:
    """Create a nuclear fission fuel-inventory record.

    No universal fission `fx` is assumed; callers must provide a declared factor
    and enough fuel-cycle metadata for the record's intended use.
    """

    metadata = {
        "isotope": isotope,
        "enrichment": enrichment,
        "burnup": burnup,
    }
    return QuantityQualityRecord(
        quantity=quantity,
        unit=unit,
        exergy_factor=fx,
        reference="declared nuclear fuel reference",
        boundary=boundary,
        basis="declared fission energy potential and fuel-cycle boundary",
        method="fission",
        tier="F2",
        label=label or "nuclear fission energy potential",
        metadata={key: value for key, value in metadata.items() if value},
    )


def exergy_capital_efficiency_for_record(
    record: QuantityQualityRecord,
    capital_cost: float,
) -> float:
    """Return ECE using a record's accessible exergy as the numerator."""

    return exergy_capital_efficiency(record.accessible_exergy, capital_cost)


def lookup(
    reference_id: str,
    *,
    quantity: float = 1.0,
    unit: Optional[str] = None,
) -> QuantityQualityRecord:
    """Create a record from the bundled reference-example database."""

    example = get_reference_example(reference_id)
    temperatures = extract_temperature_context(example)
    energy_basis = str(example.get("fuel_basis", "") or "") or None
    return QuantityQualityRecord(
        quantity=quantity,
        unit=unit or str(example["quantity_unit"]),
        exergy_factor=float(example["exergy_factor"]),
        reference=str(example.get("reference", "")),
        boundary=str(example.get("boundary", "")),
        basis=str(example.get("basis", "")),
        method="reference",
        label=str(example.get("name", reference_id)),
        source_c=temperatures.get("source_c"),
        sink_c=temperatures.get("sink_c"),
        cold_service_c=temperatures.get("cold_service_c"),
        ambient_sink_c=temperatures.get("ambient_sink_c"),
        energy_basis=energy_basis,
        reference_id=reference_id,
        tier=str(example.get("tier", "")) or "F1",
        metadata={
            "category": example.get("category", ""),
            "carrier": example.get("carrier", ""),
            "calculation": example.get("calculation", ""),
            "adoption_note": example.get("adoption_note", ""),
            "source": example.get("source", ""),
        },
    )


def _fuel_unit(fuel_key: str, basis_key: str) -> str:
    symbol = FUEL_SYMBOLS.get(fuel_key, fuel_key)
    return f"MWh_{basis_key}_{symbol}"


def source_temperature_for_fx_c(fx: float, *, sink_c: float = DEFAULT_SINK_C) -> float:
    """Return the thermal source temperature implied by `fx` and a sink."""

    factor = float(fx)
    if not math.isfinite(factor) or factor < 0 or factor >= 1:
        raise ValueError("thermal fx must be greater than or equal to 0 and less than 1")
    sink_k = float(sink_c) + 273.15
    if not math.isfinite(sink_k) or sink_k <= 0:
        raise ValueError("sink temperature must be finite and above absolute zero")
    return sink_k / (1.0 - factor) - 273.15


def annotate_file(
    input_path: Union[str, Path], *, output: Optional[Union[str, Path]] = None
) -> dict:
    """Annotate CSV/JSON energy records with notation, fx, context, and warnings."""

    from .clean import clean_file

    return clean_file(input_path, output=output)


RecordLike = Union[QuantityQualityRecord, EnergyReport, Mapping[str, object]]


def compare(records: Iterable[RecordLike], *, sort: bool = True) -> List[dict]:
    """Return comparison rows with raw and normalized accessible exergy when possible."""

    rows = [_comparison_row(_coerce_record(record)) for record in records]
    if sort:
        rows.sort(key=lambda row: row.get("sort_value", float("-inf")), reverse=True)
    for row in rows:
        row.pop("sort_value", None)
    return rows


def _comparison_row(record: QuantityQualityRecord) -> dict:
    row = {
        "label": record.label or record.notation,
        "notation": record.full_notation,
        "quantity": record.quantity,
        "unit": record.unit,
        "fx": record.fx,
        "accessible_exergy": record.accessible_exergy,
        "accessible_exergy_unit": record.accessible_exergy_unit,
        "capabilities": list(record.capabilities),
        "missing_context": list(record.missing_context),
        "warnings": list(record.warnings),
    }
    if is_energy_unit(record.unit):
        row["accessible_exergy_mwh"] = convert_energy(
            record.accessible_exergy,
            record.accessible_exergy_unit,
            "MWh",
        )
        row["sort_value"] = row["accessible_exergy_mwh"]
    elif is_power_unit(record.unit):
        row["accessible_exergy_mw"] = convert_power(
            record.accessible_exergy,
            record.accessible_exergy_unit,
            "MW",
        )
        row["sort_value"] = row["accessible_exergy_mw"]
    else:
        row["sort_value"] = record.accessible_exergy
        row["warnings"].append("unit could not be normalized for comparison")
    return row


def _coerce_record(record: RecordLike) -> QuantityQualityRecord:
    if isinstance(record, QuantityQualityRecord):
        return record
    if isinstance(record, EnergyReport):
        return QuantityQualityRecord(
            quantity=record.quantity,
            unit=record.unit,
            exergy_factor=record.exergy_factor,
            reference=record.context.reference,
            boundary=record.context.boundary,
            basis=record.context.operating_basis,
            method="energy_report",
            label=record.label,
        )
    if isinstance(record, Mapping):
        quantity = record.get("quantity", record.get("power"))
        factor = record.get("exergy_factor", record.get("fx"))
        unit = record.get("unit")
        if quantity is None or factor is None or unit is None:
            raise ValueError("mapping records must include quantity, unit, and exergy_factor/fx")
        return QuantityQualityRecord(
            quantity=float(quantity),
            unit=str(unit),
            exergy_factor=float(factor),
            reference=str(record.get("reference", "")),
            boundary=str(record.get("boundary", "")),
            basis=str(record.get("basis", record.get("operating_basis", ""))),
            method=str(record.get("method", "mapping")),
            label=str(record.get("label", "")) or None,
        )
    raise TypeError(f"unsupported record type: {type(record)!r}")


def _resolve_factor(fx: Optional[float], exergy_factor: Optional[float]) -> float:
    if fx is None and exergy_factor is None:
        raise ValueError("fx or exergy_factor is required")
    if fx is not None and exergy_factor is not None and float(fx) != float(exergy_factor):
        raise ValueError("fx and exergy_factor disagree")
    return float(exergy_factor if exergy_factor is not None else fx)


def _context_warnings(*, unit: str, reference: str, boundary: str, basis: str) -> List[str]:
    return []
