"""Minimum separation work and circularity exergy comparisons.

The reversible work to unmix an ideal mixture is the mixing-entropy difference
between feed and products, ``W_min = T0 * (S_feed - S_products)``. It is a lower
bound: no real separation process beats it.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Dict

from ._matching_support import JOULES_PER_MWH, mixing, nonnegative, open_unit, positive, sink_kelvin
from .physical import MOLAR_GAS_CONSTANT_J_MOL_K


def minimum_separation_work_mwh_per_t(
    target_mole_fraction: float,
    *,
    molar_mass_g_per_mol: float,
    recovery_fraction: float = 1.0,
    sink_c: float = 20.0,
) -> float:
    """Ideal minimum separation work to recover a pure species, in MWh_ex per tonne.

    The feed is a binary ideal mixture at ``target_mole_fraction``. Removing the
    target and leaving a depleted raffinate is the reversible mixing-entropy
    difference between feed and products. The work falls as the feed gets richer
    and rises as recovery approaches 100 %.
    """

    mole_fraction = open_unit(target_mole_fraction, "target_mole_fraction")
    molar_mass = positive(molar_mass_g_per_mol, "molar_mass_g_per_mol")
    recovery = positive(recovery_fraction, "recovery_fraction")
    if recovery > 1.0:
        raise ValueError("recovery_fraction must be between 0 and 1")
    sink_k = sink_kelvin(sink_c)

    target_moles = 1.0e6 / molar_mass
    feed_moles = target_moles / (recovery * mole_fraction)
    raffinate_moles = feed_moles - target_moles
    raffinate_fraction = (
        (feed_moles * mole_fraction - target_moles) / raffinate_moles
        if raffinate_moles > 0.0
        else 0.0
    )
    # Mixing Gibbs energy of the feed minus that of the two product streams. The
    # pure target stream carries no mixing term.
    joule_work = (
        -MOLAR_GAS_CONSTANT_J_MOL_K
        * sink_k
        * (feed_moles * mixing(mole_fraction) - raffinate_moles * mixing(raffinate_fraction))
    )
    return joule_work / JOULES_PER_MWH


@dataclass(frozen=True)
class CircularityExergyComparison:
    """Virgin-ore versus secondary-feedstock minimum exergy, per tonne of product."""

    virgin_min_mwh_ex_per_t: float
    secondary_min_mwh_ex_per_t: float
    exergy_saved_mwh_ex_per_t: float
    entropy_avoided_mj_per_k_per_t: float
    advantage_ratio: float
    unit: str = "MWh_ex/t"

    def as_dict(self) -> Dict[str, Any]:
        return asdict(self)


def circularity_exergy_advantage(
    virgin_mole_fraction: float,
    secondary_mole_fraction: float,
    *,
    molar_mass_g_per_mol: float,
    reduction_gibbs_mj_per_kg: float = 0.0,
    secondary_needs_reduction: bool = False,
    sink_c: float = 20.0,
) -> CircularityExergyComparison:
    """Compare minimum exergy to concentrate virgin ore versus recover secondary feed.

    Secondary feedstocks are already concentrated (e-waste boards, slag,
    tailings), so their concentration term is small; metallic scrap also skips
    the chemical reduction step that ``reduction_gibbs_mj_per_kg`` charges to
    virgin oxide ore.
    """

    sink_k = sink_kelvin(sink_c)
    reduction = nonnegative(reduction_gibbs_mj_per_kg, "reduction_gibbs_mj_per_kg")
    virgin_work = minimum_separation_work_mwh_per_t(
        virgin_mole_fraction, molar_mass_g_per_mol=molar_mass_g_per_mol, sink_c=sink_c
    )
    secondary_work = minimum_separation_work_mwh_per_t(
        secondary_mole_fraction, molar_mass_g_per_mol=molar_mass_g_per_mol, sink_c=sink_c
    )
    # 1 MJ/kg * 1000 kg/t / 3600 MJ/MWh = (reduction / 3.6) MWh/t
    reduction_mwh_per_t = reduction * 1000.0 / 3600.0
    virgin_total = virgin_work + reduction_mwh_per_t
    secondary_total = secondary_work + (reduction_mwh_per_t if secondary_needs_reduction else 0.0)
    saved = max(0.0, virgin_total - secondary_total)
    return CircularityExergyComparison(
        virgin_min_mwh_ex_per_t=virgin_total,
        secondary_min_mwh_ex_per_t=secondary_total,
        exergy_saved_mwh_ex_per_t=saved,
        entropy_avoided_mj_per_k_per_t=saved * 3600.0 / sink_k,
        advantage_ratio=virgin_total / secondary_total if secondary_total > 0.0 else 0.0,
    )
