"""Exergy matching: pair a source's quality with the quality a task needs.

The Second Law (Gouy-Stodola) fixes the accounting used here:

    X_dest = X_source - X_demand = T0 * S_gen

so exergy destruction and entropy generation are two views of the same loss.
Matching a high-quality source to a low-quality demand wastes work potential;
matching quality to quality keeps it.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Dict, Optional, Sequence, Tuple

from ._matching_support import (
    KELVIN_OFFSET,
    SECOND_LAW_TOLERANCE,
    carnot_factor,
    exergy_factor,
    finite,
    nonnegative,
    positive,
    sink_kelvin,
)
from .separation import (
    CircularityExergyComparison,
    circularity_exergy_advantage,
)
from .separation import (
    mass_fraction_to_mole_fraction as mass_fraction_to_mole_fraction,
)
from .separation import (
    minimum_separation_work_detail as minimum_separation_work_detail,
)
from .separation import minimum_separation_work_mwh_per_t as _minimum_separation_work
from .units import convert_energy


def minimum_separation_work_mwh_per_t(
    target_mole_fraction: Optional[float] = None,
    *,
    molar_mass_g_per_mol: float,
    recovery_fraction: float = 1.0,
    sink_c: float = 20.0,
    target_mass_fraction: Optional[float] = None,
    matrix_molar_mass_g_per_mol: Optional[float] = None,
    feed_mole_fractions: Optional[Sequence[float]] = None,
    full_separation: bool = False,
    activity_coefficient: float = 1.0,
) -> float:
    """Ideal minimum separation work to recover a pure species, in MWh_ex per tonne."""

    return _minimum_separation_work(
        target_mole_fraction,
        molar_mass_g_per_mol=molar_mass_g_per_mol,
        recovery_fraction=recovery_fraction,
        sink_c=sink_c,
        target_mass_fraction=target_mass_fraction,
        matrix_molar_mass_g_per_mol=matrix_molar_mass_g_per_mol,
        feed_mole_fractions=feed_mole_fractions,
        full_separation=full_separation,
        activity_coefficient=activity_coefficient,
    )


def exergy_destroyed(source_exergy: float, demand_exergy: float) -> float:
    """Exergy destroyed between a source and a demand: ``X_in - X_out``.

    Raises ``ValueError`` when the demand carries more exergy than the source:
    that is a Second-Law violation, not a rounding detail.
    """

    source = nonnegative(source_exergy, "source_exergy")
    demand = nonnegative(demand_exergy, "demand_exergy")
    if demand > source + SECOND_LAW_TOLERANCE:
        raise ValueError(
            f"demand_exergy ({demand}) exceeds source_exergy ({source}): "
            "the Second Law forbids creating exergy"
        )
    return max(0.0, source - demand)


def entropy_generated(
    exergy_destroyed_value: float,
    *,
    sink_c: float = 20.0,
    energy_unit: str = "MWh",
) -> float:
    """Entropy generated in MJ/K by Gouy-Stodola: ``S_gen = X_dest / T0``."""

    destroyed = nonnegative(exergy_destroyed_value, "exergy_destroyed")
    return convert_energy(destroyed, energy_unit, "MJ") / sink_kelvin(sink_c)


@dataclass(frozen=True)
class ExergyMatchResult:
    """Quality match between one source and one demand."""

    source_fx: float
    demand_fx: float
    quality_mismatch: float
    source_energy: float
    demand_energy: float
    source_exergy: float
    demand_exergy: float
    exergy_destroyed: float
    entropy_generated_mj_per_k: float
    matching_efficiency: float
    first_law_efficiency: float
    match_grade: str
    recommendation: str
    sink_c: float
    unit: str

    def as_dict(self) -> Dict[str, Any]:
        return asdict(self)


def _match_grade(source_fx: float, demand_fx: float, efficiency: float, upgraded: bool) -> str:
    if source_fx < demand_fx and not upgraded:
        return "under_qualified"
    if efficiency >= 0.70:
        return "well_matched"
    if efficiency >= 0.35:
        return "moderate_mismatch"
    return "severe_mismatch"


def _recommendation(grade: str, source_fx: float, demand_fx: float) -> str:
    if grade == "under_qualified":
        return (
            "Source quality is below demand quality: use a heat pump or mechanical vapor "
            "recompression (MVR), or supply a higher-temperature source."
        )
    if grade == "well_matched":
        return "Use the source directly; little work potential is lost in the match."
    if grade == "moderate_mismatch":
        return (
            "Serve lower-temperature demands first with a thermal cascade, and reserve the "
            "high-quality source for the highest-temperature task."
        )
    if source_fx > demand_fx:
        return (
            "Source quality far exceeds the demand: cascade the source through several "
            "stages, or use a lower-quality source such as ambient heat with a heat pump."
        )
    return "Quality ranges are close but the match is poor; check the demand energy and sink."


def assess_exergy_match(
    source_fx: float,
    demand_fx: float,
    *,
    demand_energy: float = 1.0,
    first_law_efficiency: float = 1.0,
    cop: Optional[float] = None,
    sink_c: float = 20.0,
    unit: str = "MWh",
) -> ExergyMatchResult:
    """Match source quality to demand quality and account for the loss.

    ``first_law_efficiency`` is the source-to-demand conversion efficiency and
    must lie in ``(0, 1]``. A heat pump or chiller is expressed with ``cop``
    instead, which may exceed 1 because it moves heat rather than creating it;
    the Second-Law guard then still rejects a COP that would deliver more
    exergy than the electrical input carries.
    """

    source_factor = exergy_factor(source_fx, "source_fx")
    demand_factor = exergy_factor(demand_fx, "demand_fx")
    demand = nonnegative(demand_energy, "demand_energy")
    sink_k = sink_kelvin(sink_c)
    if cop is not None:
        efficiency = positive(cop, "cop")
    else:
        efficiency = finite(first_law_efficiency, "first_law_efficiency")
        if not 0.0 < efficiency <= 1.0:
            raise ValueError("first_law_efficiency must be between 0 and 1; use cop for > 1")
    source_energy = demand / efficiency
    source_exergy = source_energy * source_factor
    demand_exergy = demand * demand_factor
    if cop is not None:
        # A declared COP is a claim about a real device, so it must be feasible.
        destroyed = exergy_destroyed(source_exergy, demand_exergy)
    else:
        # A plain efficiency cannot conjure exergy either; the deficit is reported
        # as an under-qualified match (matching_efficiency above 1) instead of a
        # negative destruction.
        destroyed = max(0.0, source_exergy - demand_exergy)
    matching_efficiency = demand_exergy / source_exergy if source_exergy > 0.0 else 0.0
    grade = _match_grade(source_factor, demand_factor, matching_efficiency, cop is not None)
    return ExergyMatchResult(
        source_fx=source_factor,
        demand_fx=demand_factor,
        quality_mismatch=source_factor - demand_factor,
        source_energy=source_energy,
        demand_energy=demand,
        source_exergy=source_exergy,
        demand_exergy=demand_exergy,
        exergy_destroyed=destroyed,
        entropy_generated_mj_per_k=convert_energy(destroyed, unit, "MJ") / sink_k,
        matching_efficiency=matching_efficiency,
        first_law_efficiency=efficiency,
        match_grade=grade,
        recommendation=_recommendation(grade, source_factor, demand_factor),
        sink_c=float(sink_c),
        unit=unit,
    )


@dataclass(frozen=True)
class ThermalCascadeStage:
    """One thermal demand served from a shared high-temperature source."""

    temperature_c: float
    energy: float
    exergy_factor: float
    exergy_demand: float
    exergy_destroyed: float

    def as_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class ThermalCascadeResult:
    """Cascade versus un-cascaded direct heating from one source."""

    source_temp_c: float
    source_fx: float
    sink_c: float
    unit: str
    stages: Tuple[ThermalCascadeStage, ...]
    cascade_exergy_destroyed: float
    direct_exergy_destroyed: float
    exergy_destruction_avoided: float
    entropy_generated_avoided_mj_per_k: float

    def as_dict(self) -> Dict[str, Any]:
        payload = asdict(self)
        payload["stages"] = [stage.as_dict() for stage in self.stages]
        return payload


def thermal_cascade_match(
    source_temp_c: float,
    demands: Sequence[Tuple[float, float]],
    *,
    sink_c: float = 20.0,
    unit: str = "MWh",
) -> ThermalCascadeResult:
    """Serve ordered thermal demands from one source, highest temperature first.

    A cascade lets each demand take heat at the stage temperature it needs, so
    the exergy destroyed is the drop from that stage's inlet to the stage. Direct
    heating instead degrades the whole source to every demand temperature.
    """

    sink_k = sink_kelvin(sink_c)
    source_k = finite(source_temp_c, "source_temp_c") + KELVIN_OFFSET
    if source_k <= sink_k:
        raise ValueError("source_temp_c must be at least sink_c")
    if not demands:
        raise ValueError("demands must contain at least one (temperature_c, energy) pair")

    parsed: list[Tuple[float, float]] = []
    for index, pair in enumerate(demands):
        if len(tuple(pair)) != 2:
            raise ValueError(f"demands[{index}] must be a (temperature_c, energy) pair")
        temperature_c, energy = pair
        parsed.append(
            (
                finite(temperature_c, f"demands[{index}].temperature_c"),
                nonnegative(energy, f"demands[{index}].energy"),
            )
        )
    parsed.sort(key=lambda item: item[0], reverse=True)
    if parsed[0][0] > source_temp_c:
        raise ValueError("demand temperature must not exceed source_temp_c")

    source_factor = carnot_factor(source_temp_c, sink_k, "source_temp_c")
    stages: list[ThermalCascadeStage] = []
    cascade_destroyed = 0.0
    direct_destroyed = 0.0
    inlet_c = source_temp_c
    for temperature_c, energy in parsed:
        stage_factor = carnot_factor(temperature_c, sink_k, "demands.temperature_c")
        inlet_factor = carnot_factor(inlet_c, sink_k, "source_temp_c")
        needed = energy * stage_factor
        destroyed = max(0.0, energy * inlet_factor - needed)
        cascade_destroyed += destroyed
        direct_destroyed += max(0.0, energy * source_factor - needed)
        stages.append(
            ThermalCascadeStage(
                temperature_c=temperature_c,
                energy=energy,
                exergy_factor=stage_factor,
                exergy_demand=needed,
                exergy_destroyed=destroyed,
            )
        )
        inlet_c = max(temperature_c, sink_c)

    avoided = max(0.0, direct_destroyed - cascade_destroyed)
    return ThermalCascadeResult(
        source_temp_c=float(source_temp_c),
        source_fx=source_factor,
        sink_c=float(sink_c),
        unit=unit,
        stages=tuple(stages),
        cascade_exergy_destroyed=cascade_destroyed,
        direct_exergy_destroyed=direct_destroyed,
        exergy_destruction_avoided=avoided,
        entropy_generated_avoided_mj_per_k=convert_energy(avoided, unit, "MJ") / sink_k,
    )


__all__ = [
    "CircularityExergyComparison",
    "ExergyMatchResult",
    "ThermalCascadeResult",
    "ThermalCascadeStage",
    "assess_exergy_match",
    "circularity_exergy_advantage",
    "entropy_generated",
    "exergy_destroyed",
    "minimum_separation_work_mwh_per_t",
    "thermal_cascade_match",
]
