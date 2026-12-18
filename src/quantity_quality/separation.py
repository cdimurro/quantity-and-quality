"""Minimum separation work and circularity exergy comparisons.

The reversible work to unmix an ideal mixture is the mixing-entropy difference
between feed and products, ``W_min = T0 * (S_feed - S_products)``. It is a lower
bound: no real separation process beats it.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from typing import Any, Dict, Optional, Sequence

from ._matching_support import JOULES_PER_MWH, mixing, nonnegative, open_unit, positive, sink_kelvin
from .physical import MOLAR_GAS_CONSTANT_J_MOL_K


def mass_fraction_to_mole_fraction(
    mass_fraction: float,
    *,
    target_molar_mass_g_per_mol: float,
    matrix_molar_mass_g_per_mol: float,
) -> float:
    """Convert target mass fraction (e.g., 0.006 for 0.6 wt% Cu) to binary mole fraction."""

    w = open_unit(mass_fraction, "mass_fraction")
    m_target = positive(target_molar_mass_g_per_mol, "target_molar_mass_g_per_mol")
    m_matrix = positive(matrix_molar_mass_g_per_mol, "matrix_molar_mass_g_per_mol")
    n_target = w / m_target
    n_matrix = (1.0 - w) / m_matrix
    return n_target / (n_target + n_matrix)


def _resolve_target_mole_fraction(
    target_mole_fraction: Optional[float],
    *,
    target_mass_fraction: Optional[float],
    molar_mass_g_per_mol: float,
    matrix_molar_mass_g_per_mol: Optional[float],
    feed_mole_fractions: Optional[Sequence[float]],
) -> float:
    if feed_mole_fractions is not None:
        fracs = [float(x) for x in feed_mole_fractions]
        if len(fracs) < 2 or any(not math.isfinite(x) or x <= 0.0 or x >= 1.0 for x in fracs):
            raise ValueError(
                "feed_mole_fractions must contain >= 2 values strictly between 0 and 1"
            )
        if abs(sum(fracs) - 1.0) > 1e-3:
            raise ValueError(f"feed_mole_fractions must sum to 1 (got {sum(fracs):.6g})")
        return fracs[0] / sum(fracs)
    if target_mass_fraction is not None:
        if matrix_molar_mass_g_per_mol is None:
            raise ValueError(
                "matrix_molar_mass_g_per_mol is required when target_mass_fraction is supplied"
            )
        return mass_fraction_to_mole_fraction(
            target_mass_fraction,
            target_molar_mass_g_per_mol=molar_mass_g_per_mol,
            matrix_molar_mass_g_per_mol=matrix_molar_mass_g_per_mol,
        )
    if target_mole_fraction is None:
        raise ValueError(
            "provide target_mole_fraction, target_mass_fraction, or feed_mole_fractions"
        )
    return open_unit(target_mole_fraction, "target_mole_fraction")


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
    """Reversible minimum separation work in MWh_ex per tonne of recovered species.

    Supports binary mole fractions, mass-fraction (wt%) feeds converted with
    ``matrix_molar_mass_g_per_mol``, multi-component ``feed_mole_fractions``
    (single-species recovery or ``full_separation=True`` into N pure streams),
    and dilute non-ideal ``activity_coefficient`` (gamma != 1).
    """

    molar_mass = positive(molar_mass_g_per_mol, "molar_mass_g_per_mol")
    recovery = positive(recovery_fraction, "recovery_fraction")
    if recovery > 1.0:
        raise ValueError("recovery_fraction must be between 0 and 1")
    gamma = positive(activity_coefficient, "activity_coefficient")
    sink_k = sink_kelvin(sink_c)
    mole_fraction = _resolve_target_mole_fraction(
        target_mole_fraction,
        target_mass_fraction=target_mass_fraction,
        molar_mass_g_per_mol=molar_mass,
        matrix_molar_mass_g_per_mol=matrix_molar_mass_g_per_mol,
        feed_mole_fractions=feed_mole_fractions,
    )

    target_moles = 1.0e6 / molar_mass
    feed_moles = target_moles / (recovery * mole_fraction)

    if feed_mole_fractions is not None and full_separation:
        total = sum(float(x) for x in feed_mole_fractions)
        norm = [float(x) / total for x in feed_mole_fractions]
        mix_sum = sum(x * math.log(x) for x in norm)
        joule_work = -MOLAR_GAS_CONSTANT_J_MOL_K * sink_k * feed_moles * mix_sum
    else:
        raffinate_moles = feed_moles - target_moles
        raffinate_fraction = (
            (feed_moles * mole_fraction - target_moles) / raffinate_moles
            if raffinate_moles > 0.0
            else 0.0
        )
        joule_work = (
            -MOLAR_GAS_CONSTANT_J_MOL_K
            * sink_k
            * (feed_moles * mixing(mole_fraction) - raffinate_moles * mixing(raffinate_fraction))
        )

    if gamma != 1.0:
        # Excess chemical potential correction for non-ideal binding in feed: -R*T0*ln(gamma)
        joule_work += -MOLAR_GAS_CONSTANT_J_MOL_K * sink_k * target_moles * math.log(gamma)
        joule_work = max(0.0, joule_work)

    return joule_work / JOULES_PER_MWH


def minimum_separation_work_detail(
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
    second_law_efficiency: Optional[float] = None,
) -> Dict[str, Any]:
    """Return reversible separation work floor plus optional practical Second-Law estimate."""

    mole_frac = _resolve_target_mole_fraction(
        target_mole_fraction,
        target_mass_fraction=target_mass_fraction,
        molar_mass_g_per_mol=molar_mass_g_per_mol,
        matrix_molar_mass_g_per_mol=matrix_molar_mass_g_per_mol,
        feed_mole_fractions=feed_mole_fractions,
    )
    w_min = minimum_separation_work_mwh_per_t(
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
    result: Dict[str, Any] = {
        "minimum_separation_work_mwh_ex_per_t": w_min,
        "target_mole_fraction": mole_frac,
        "activity_coefficient": float(activity_coefficient),
        "full_separation": bool(full_separation),
        "unit": "MWh_ex/t",
    }
    if second_law_efficiency is not None:
        eta2 = positive(second_law_efficiency, "second_law_efficiency")
        if eta2 > 1.0:
            raise ValueError("second_law_efficiency must be in (0, 1]")
        result["second_law_efficiency"] = eta2
        result["practical_work_mwh_ex_per_t"] = w_min / eta2
    return result


@dataclass(frozen=True)
class CircularityExergyComparison:
    """Virgin-ore versus secondary-feedstock minimum exergy, per tonne of product."""

    virgin_min_mwh_ex_per_t: float
    secondary_min_mwh_ex_per_t: float
    exergy_saved_mwh_ex_per_t: float
    entropy_avoided_mj_per_k_per_t: float
    advantage_ratio: float
    unit: str = "MWh_ex/t"
    virgin_practical_mwh_ex_per_t: Optional[float] = None
    secondary_practical_mwh_ex_per_t: Optional[float] = None

    def as_dict(self) -> Dict[str, Any]:
        raw = asdict(self)
        if raw["virgin_practical_mwh_ex_per_t"] is None:
            raw.pop("virgin_practical_mwh_ex_per_t")
        if raw["secondary_practical_mwh_ex_per_t"] is None:
            raw.pop("secondary_practical_mwh_ex_per_t")
        return raw


def circularity_exergy_advantage(
    virgin_mole_fraction: Optional[float] = None,
    secondary_mole_fraction: Optional[float] = None,
    *,
    molar_mass_g_per_mol: float,
    reduction_gibbs_mj_per_kg: float = 0.0,
    secondary_needs_reduction: bool = False,
    sink_c: float = 20.0,
    virgin_mass_fraction: Optional[float] = None,
    secondary_mass_fraction: Optional[float] = None,
    matrix_molar_mass_g_per_mol: Optional[float] = None,
    second_law_efficiency: Optional[float] = None,
) -> CircularityExergyComparison:
    """Compare minimum exergy to concentrate virgin ore versus recover secondary feed.

    Accepts either mole fractions or mass fractions (wt% grades paired with
    ``matrix_molar_mass_g_per_mol``), plus optional ``second_law_efficiency``
    for practical plant work comparison alongside the thermodynamic floor.
    """

    sink_k = sink_kelvin(sink_c)
    reduction = nonnegative(reduction_gibbs_mj_per_kg, "reduction_gibbs_mj_per_kg")
    virgin_work = minimum_separation_work_mwh_per_t(
        virgin_mole_fraction,
        molar_mass_g_per_mol=molar_mass_g_per_mol,
        sink_c=sink_c,
        target_mass_fraction=virgin_mass_fraction,
        matrix_molar_mass_g_per_mol=matrix_molar_mass_g_per_mol,
    )
    secondary_work = minimum_separation_work_mwh_per_t(
        secondary_mole_fraction,
        molar_mass_g_per_mol=molar_mass_g_per_mol,
        sink_c=sink_c,
        target_mass_fraction=secondary_mass_fraction,
        matrix_molar_mass_g_per_mol=matrix_molar_mass_g_per_mol,
    )
    reduction_mwh_per_t = reduction * 1000.0 / 3600.0
    virgin_total = virgin_work + reduction_mwh_per_t
    secondary_total = secondary_work + (reduction_mwh_per_t if secondary_needs_reduction else 0.0)
    saved = max(0.0, virgin_total - secondary_total)
    v_prac: Optional[float] = None
    s_prac: Optional[float] = None
    if second_law_efficiency is not None:
        eta2 = positive(second_law_efficiency, "second_law_efficiency")
        if eta2 > 1.0:
            raise ValueError("second_law_efficiency must be in (0, 1]")
        v_prac = virgin_total / eta2
        s_prac = secondary_total / eta2
    return CircularityExergyComparison(
        virgin_min_mwh_ex_per_t=virgin_total,
        secondary_min_mwh_ex_per_t=secondary_total,
        exergy_saved_mwh_ex_per_t=saved,
        entropy_avoided_mj_per_k_per_t=saved * 3600.0 / sink_k,
        advantage_ratio=virgin_total / secondary_total if secondary_total > 0.0 else 0.0,
        virgin_practical_mwh_ex_per_t=v_prac,
        secondary_practical_mwh_ex_per_t=s_prac,
    )
