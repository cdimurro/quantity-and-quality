"""Shared input checks and constants for the matching and separation kernels."""

from __future__ import annotations

import math

JOULES_PER_MWH = 3.6e9
KELVIN_OFFSET = 273.15
MAX_EXERGY_FACTOR = 1.2
SECOND_LAW_TOLERANCE = 1e-12


def finite(value: object, field: str) -> float:
    if isinstance(value, (str, bool)):
        raise ValueError(f"{field} must be a finite number")
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be a finite number") from exc
    if not math.isfinite(number):
        raise ValueError(f"{field} must be a finite number")
    return number


def nonnegative(value: object, field: str) -> float:
    number = finite(value, field)
    if number < 0.0:
        raise ValueError(f"{field} must be nonnegative")
    return number


def positive(value: object, field: str) -> float:
    number = finite(value, field)
    if number <= 0.0:
        raise ValueError(f"{field} must be positive")
    return number


def open_unit(value: object, field: str) -> float:
    number = finite(value, field)
    if not 0.0 < number < 1.0:
        raise ValueError(f"{field} must be strictly between 0 and 1")
    return number


def exergy_factor(value: object, field: str) -> float:
    number = finite(value, field)
    if not 0.0 <= number <= MAX_EXERGY_FACTOR:
        raise ValueError(f"{field} must be between 0 and {MAX_EXERGY_FACTOR}")
    return number


def sink_kelvin(sink_c: object) -> float:
    temperature = finite(sink_c, "sink_c") + KELVIN_OFFSET
    if temperature <= 0.0:
        raise ValueError("sink_c must be above absolute zero")
    return temperature


def carnot_factor(temperature_c: object, sink_k: float, field: str) -> float:
    temperature_k = finite(temperature_c, field) + KELVIN_OFFSET
    if temperature_k <= 0.0:
        raise ValueError(f"{field} must be above absolute zero")
    if temperature_k < sink_k:
        raise ValueError(f"{field} must be greater than or equal to sink_c")
    return 1.0 - sink_k / temperature_k


def mixing(mole_fraction: float) -> float:
    """``x ln x + (1-x) ln(1-x)`` with the ``0 ln 0 = 0`` limit."""

    if mole_fraction <= 0.0:
        return 0.0
    return mole_fraction * math.log(mole_fraction) + (1.0 - mole_fraction) * math.log(
        1.0 - mole_fraction
    )
