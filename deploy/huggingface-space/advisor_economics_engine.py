"""Deterministic Energy Economics Engine for Energy Advisor (LCOE/LCOH/LCOS/LCOEx & Project Finance)."""

from __future__ import annotations

import math
from typing import Any

# Exact energy conversion constants to MWh (aligned with quantity-and-quality).
UNIT_TO_MWH: dict[str, float] = {
    "kwh": 0.001,
    "mwh": 1.0,
    "gwh": 1000.0,
    "mmbtu": 0.29307107,
    "therm": 0.029307107,
    "gj": 1.0 / 3.6,
    "mj": 1.0 / 3600.0,
    "gal_diesel": 0.04065,  # ~138,700 Btu/gal HHV
    "gal_gasoline": 0.03640,  # ~124,200 Btu/gal HHV
    "gal_propane": 0.02682,  # ~91,500 Btu/gal HHV
    "kg_h2_lhv": 0.03333,  # 120 MJ/kg LHV
    "kg_h2_hhv": 0.03940,  # 141.8 MJ/kg HHV
    "mcf_ng": 0.3042,  # ~1.038 MMBtu/Mcf HHV
}

# Default EPA/IPCC CO2 factors in tCO2 per MWh_fuel (HHV) for optional carbon-cost add-on.
DEFAULT_FUEL_TCO2_PER_MWH: dict[str, float] = {
    "natural_gas": 0.1809,
    "coal": 0.3260,
    "diesel": 0.2495,
    "fuel_oil": 0.2660,
    "propane": 0.2145,
    "gasoline": 0.2420,
    "biomass": 0.0,
    "hydrogen_green": 0.0,
    "electricity": 0.0,
}


def _normalize_price_to_usd_per_mwh(price: float, unit: str) -> float:
    key = (unit or "mwh").strip().lower().replace("$/", "").replace("usd/", "").replace(" ", "_")
    factor = UNIT_TO_MWH.get(key)
    if factor is None or factor <= 0:
        raise ValueError(
            f"Unsupported energy price unit '{unit}'. Supported: {', '.join(sorted(UNIT_TO_MWH))}."
        )
    return float(price) / factor


def _crf(discount_rate: float, years: int) -> float:
    if years <= 0:
        raise ValueError("lifetime_years must be >= 1.")
    if abs(discount_rate) < 1e-12:
        return 1.0 / years
    factor = (1.0 + discount_rate) ** years
    return discount_rate * factor / (factor - 1.0)


def _pv_factor(discount_rate: float, years: int) -> float:
    if years <= 0:
        return 0.0
    if abs(discount_rate) < 1e-12:
        return float(years)
    return (1.0 - (1.0 + discount_rate) ** (-years)) / discount_rate


def _solve_irr(cashflows: list[float]) -> float | None:
    """Solve IRR via robust bisection when cashflows cross zero once."""
    if not cashflows or cashflows[0] >= 0 or sum(cashflows) <= 0:
        return None

    def npv(r: float) -> float:
        return sum(cf / ((1.0 + r) ** t) for t, cf in enumerate(cashflows))

    lo, hi = -0.95, 5.0
    f_lo, f_hi = npv(lo), npv(hi)
    if f_lo * f_hi > 0:
        return None
    for _ in range(80):
        mid = 0.5 * (lo + hi)
        f_mid = npv(mid)
        if abs(f_mid) < 1e-9:
            return mid
        if f_lo * f_mid <= 0:
            hi, f_hi = mid, f_mid
        else:
            lo, f_lo = mid, f_mid
    return 0.5 * (lo + hi)


def econ_levelized_cost(args: dict[str, Any]) -> dict[str, Any]:
    """Compute LCOE, LCOH, LCOS, and optional LCOEx ($/MWh_ex) with full breakdown."""
    mode = str(args.get("mode") or "lcoe").strip().lower()
    capex_per_kw = float(args.get("capex_usd_per_kw", 0.0))
    fixed_om_per_kw_yr = float(args.get("fixed_om_usd_per_kw_yr", 0.0))
    var_om_per_mwh = float(args.get("variable_om_usd_per_mwh", 0.0))
    capacity_factor = float(args.get("capacity_factor", 0.30))
    lifetime_years = int(args.get("lifetime_years", 25))
    discount_rate = float(args.get("discount_rate", 0.07))
    degradation = float(args.get("degradation_rate", 0.0))
    itc_pct = float(args.get("itc_pct", 0.0))
    ptc_usd_per_mwh = float(args.get("ptc_usd_per_mwh", 0.0))
    ptc_years = int(args.get("ptc_years", 10))
    fuel_price = float(args.get("fuel_price", 0.0))
    fuel_price_unit = str(args.get("fuel_price_unit") or "MMBtu")
    efficiency = float(args.get("efficiency_or_cop", 1.0))
    carbon_price = float(args.get("carbon_price_usd_per_tco2", 0.0))
    fuel_type = str(args.get("fuel_type") or "electricity").strip().lower()
    emission_tco2_per_mwh_input = args.get("emission_tco2_per_mwh_input")

    if efficiency <= 0:
        return {"ok": False, "error": "efficiency_or_cop must be > 0."}
    if lifetime_years <= 0 or lifetime_years > 80:
        return {"ok": False, "error": "lifetime_years must be between 1 and 80."}

    # Storage mode (LCOS) uses cycles/yr, duration_hours, depth_of_discharge, round_trip_efficiency
    if mode == "lcos":
        duration_h = float(args.get("duration_hours", 4.0))
        cycles_per_yr = float(args.get("cycles_per_year", 300.0))
        dod = float(args.get("depth_of_discharge", 0.90))
        rte = float(args.get("round_trip_efficiency", efficiency if efficiency <= 1.0 else 0.85))
        if rte <= 0 or rte > 1.0:
            return {"ok": False, "error": "round_trip_efficiency must be in (0, 1]."}
        capex_per_kwh = args.get("capex_usd_per_kwh")
        if capex_per_kwh is not None:
            capex_per_kw = float(capex_per_kwh) * duration_h
        yr1_mwh_per_kw = duration_h * dod * cycles_per_yr / 1000.0
        charging_usd_per_mwh = _normalize_price_to_usd_per_mwh(
            float(args.get("charging_price", fuel_price)),
            str(args.get("charging_price_unit") or fuel_price_unit or "MWh"),
        )
        fuel_component = charging_usd_per_mwh / rte
    else:
        if capacity_factor <= 0 or capacity_factor > 1.0:
            return {"ok": False, "error": "capacity_factor must be in (0, 1]."}
        yr1_mwh_per_kw = 8.760 * capacity_factor
        input_price_mwh = (
            _normalize_price_to_usd_per_mwh(fuel_price, fuel_price_unit) if fuel_price else 0.0
        )
        fuel_component = input_price_mwh / efficiency

    # Discounted energy output over lifetime (handles annual degradation accurately).
    pv_energy_mwh_per_kw = sum(
        yr1_mwh_per_kw * ((1.0 - degradation) ** (t - 1)) / ((1.0 + discount_rate) ** t)
        for t in range(1, lifetime_years + 1)
    )
    if pv_energy_mwh_per_kw <= 0:
        return {"ok": False, "error": "Discounted lifetime output is zero."}

    pv_life = _pv_factor(discount_rate, lifetime_years)
    net_capex_per_kw = capex_per_kw * max(0.0, 1.0 - itc_pct / 100.0)
    capex_component = net_capex_per_kw / pv_energy_mwh_per_kw
    fixed_om_component = (fixed_om_per_kw_yr * pv_life) / pv_energy_mwh_per_kw

    # Levelized PTC reduction over project lifetime.
    ptc_credit_component = 0.0
    if ptc_usd_per_mwh > 0 and ptc_years > 0:
        eff_ptc_years = min(ptc_years, lifetime_years)
        pv_ptc_energy = sum(
            yr1_mwh_per_kw * ((1.0 - degradation) ** (t - 1)) / ((1.0 + discount_rate) ** t)
            for t in range(1, eff_ptc_years + 1)
        )
        ptc_credit_component = (ptc_usd_per_mwh * pv_ptc_energy) / pv_energy_mwh_per_kw

    # Carbon price component.
    if emission_tco2_per_mwh_input is not None:
        ef_in = float(emission_tco2_per_mwh_input)
    else:
        ef_in = DEFAULT_FUEL_TCO2_PER_MWH.get(fuel_type, 0.0)
    carbon_component = (ef_in / efficiency) * carbon_price if carbon_price > 0 else 0.0

    total_usd_per_mwh = (
        capex_component
        + fixed_om_component
        + var_om_per_mwh
        + fuel_component
        + carbon_component
        - ptc_credit_component
    )

    result: dict[str, Any] = {
        "ok": True,
        "metric": mode.upper(),
        "levelized_cost_usd_per_mwh": round(total_usd_per_mwh, 2),
        "levelized_cost_usd_per_kwh": round(total_usd_per_mwh / 1000.0, 4),
        "levelized_cost_usd_per_mmbtu": round(total_usd_per_mwh * UNIT_TO_MWH["mmbtu"], 2),
        "levelized_cost_usd_per_therm": round(total_usd_per_mwh * UNIT_TO_MWH["therm"], 3),
        "crf": round(_crf(discount_rate, lifetime_years), 5),
        "year1_output_mwh_per_kw": round(yr1_mwh_per_kw, 3),
        "components_usd_per_mwh": {
            "capex_net_of_itc": round(capex_component, 2),
            "fixed_om": round(fixed_om_component, 2),
            "variable_om": round(var_om_per_mwh, 2),
            "fuel_or_charging": round(fuel_component, 2),
            "carbon": round(carbon_component, 2),
            "ptc_credit": round(-ptc_credit_component, 2),
        },
        "assumptions": {
            "capex_usd_per_kw": capex_per_kw,
            "itc_pct": itc_pct,
            "net_capex_usd_per_kw": round(net_capex_per_kw, 2),
            "discount_rate": discount_rate,
            "lifetime_years": lifetime_years,
            "degradation_rate": degradation,
            "efficiency_or_cop": efficiency,
        },
    }

    # Optional Exergy-normalized levelized cost (LCOEx) when fx or thermal temperatures given.
    fx = args.get("fx")
    source_c = args.get("source_c")
    sink_c = float(args.get("sink_c", 20.0))
    if fx is None and source_c is not None:
        th_k = float(source_c) + 273.15
        t0_k = sink_c + 273.15
        if th_k > t0_k > 0:
            fx = 1.0 - t0_k / th_k
    if fx is not None and float(fx) > 0:
        fx_val = float(fx)
        result["fx"] = round(fx_val, 4)
        result["levelized_cost_usd_per_mwh_ex"] = round(total_usd_per_mwh / fx_val, 2)

    return result


def econ_compare_options(args: dict[str, Any]) -> dict[str, Any]:
    """Compare competing energy options on delivered cost, demand charges, NPV, IRR, payback, and MAC."""
    annual_service_mwh = float(args.get("annual_delivered_mwh", 0.0))
    if annual_service_mwh <= 0:
        return {"ok": False, "error": "annual_delivered_mwh must be > 0."}
    discount_rate = float(args.get("discount_rate", 0.07))
    lifetime_years = int(args.get("lifetime_years", 15))
    carbon_price = float(args.get("carbon_price_usd_per_tco2", 0.0))
    options = args.get("options") or []
    if not isinstance(options, list) or len(options) < 2:
        return {"ok": False, "error": "Provide at least 2 items in options."}

    crf = _crf(discount_rate, lifetime_years)
    pv_life = _pv_factor(discount_rate, lifetime_years)
    rows: list[dict[str, Any]] = []

    for opt in options[:6]:
        name = str(opt.get("name") or "Option")
        price_raw = float(opt.get("energy_price", 0.0))
        price_unit = str(opt.get("energy_price_unit") or "MWh")
        eff = float(opt.get("efficiency_or_cop", 1.0))
        if eff <= 0:
            return {"ok": False, "error": f"efficiency_or_cop for '{name}' must be > 0."}

        capex = float(opt.get("capex_usd", 0.0))
        itc_pct = float(opt.get("itc_pct", 0.0))
        net_capex = capex * max(0.0, 1.0 - itc_pct / 100.0)
        fixed_om_yr = float(opt.get("fixed_om_usd_per_yr", 0.0))
        peak_kw = float(opt.get("peak_demand_kw", 0.0))
        demand_rate = float(opt.get("demand_charge_usd_per_kw_month", 0.0))
        annual_demand_cost = peak_kw * demand_rate * 12.0

        input_price_mwh = _normalize_price_to_usd_per_mwh(price_raw, price_unit)
        annual_input_mwh = annual_service_mwh / eff
        annual_energy_cost = annual_input_mwh * input_price_mwh

        ef_in = opt.get("emission_tco2_per_mwh_input")
        if ef_in is None:
            ef_in = DEFAULT_FUEL_TCO2_PER_MWH.get(str(opt.get("fuel_type") or "").lower(), 0.0)
        annual_tco2 = annual_input_mwh * float(ef_in)
        annual_carbon_cost = annual_tco2 * carbon_price

        annual_opex = annual_energy_cost + annual_demand_cost + fixed_om_yr + annual_carbon_cost
        annualized_total = net_capex * crf + annual_opex
        delivered_usd_per_mwh = annualized_total / annual_service_mwh
        opex_usd_per_mwh = annual_opex / annual_service_mwh

        rows.append(
            {
                "name": name,
                "net_capex_usd": round(net_capex, 2),
                "annual_input_mwh": round(annual_input_mwh, 2),
                "input_price_usd_per_mwh": round(input_price_mwh, 2),
                "annual_energy_cost_usd": round(annual_energy_cost, 2),
                "annual_demand_charge_usd": round(annual_demand_cost, 2),
                "annual_carbon_cost_usd": round(annual_carbon_cost, 2),
                "annual_opex_usd": round(annual_opex, 2),
                "annualized_total_cost_usd": round(annualized_total, 2),
                "delivered_opex_usd_per_mwh": round(opex_usd_per_mwh, 2),
                "delivered_total_usd_per_mwh": round(delivered_usd_per_mwh, 2),
                "delivered_total_usd_per_kwh": round(delivered_usd_per_mwh / 1000.0, 4),
                "delivered_total_usd_per_mmbtu": round(
                    delivered_usd_per_mwh * UNIT_TO_MWH["mmbtu"], 2
                ),
                "annual_emissions_tco2e": round(annual_tco2, 2),
                "efficiency_or_cop": eff,
            }
        )

    baseline = rows[0]
    for row in rows[1:]:
        inc_capex = row["net_capex_usd"] - baseline["net_capex_usd"]
        annual_savings = baseline["annual_opex_usd"] - row["annual_opex_usd"]
        npv_vs_base = -inc_capex + annual_savings * pv_life
        simple_payback = (
            round(inc_capex / annual_savings, 2) if inc_capex > 0 and annual_savings > 0 else None
        )
        disc_payback = None
        if inc_capex > 0 and annual_savings > 0:
            if discount_rate <= 0:
                disc_payback = simple_payback
            else:
                ratio = 1.0 - (inc_capex * discount_rate) / annual_savings
                if ratio > 0:
                    disc_payback = round(-math.log(ratio) / math.log(1.0 + discount_rate), 2)
        irr = (
            _solve_irr([-inc_capex] + [annual_savings] * lifetime_years) if inc_capex > 0 else None
        )
        avoided_tco2_yr = baseline["annual_emissions_tco2e"] - row["annual_emissions_tco2e"]
        mac_usd_per_tco2 = None
        if avoided_tco2_yr > 1e-6:
            inc_annual_cost = (
                row["annualized_total_cost_usd"] - baseline["annualized_total_cost_usd"]
            )
            mac_usd_per_tco2 = round(inc_annual_cost / avoided_tco2_yr, 2)

        row["vs_baseline"] = {
            "baseline_name": baseline["name"],
            "incremental_capex_usd": round(inc_capex, 2),
            "annual_opex_savings_usd": round(annual_savings, 2),
            "npv_usd": round(npv_vs_base, 2),
            "irr_pct": round(irr * 100.0, 2) if irr is not None else None,
            "simple_payback_years": simple_payback,
            "discounted_payback_years": disc_payback,
            "annual_avoided_tco2e": round(avoided_tco2_yr, 2),
            "marginal_abatement_cost_usd_per_tco2e": mac_usd_per_tco2,
            "breakeven_price_ratio_vs_baseline": round(
                row["efficiency_or_cop"] / baseline["efficiency_or_cop"], 3
            ),
        }

    ranked = sorted(rows, key=lambda r: r["annualized_total_cost_usd"])
    return {
        "ok": True,
        "annual_delivered_mwh": annual_service_mwh,
        "discount_rate": discount_rate,
        "lifetime_years": lifetime_years,
        "carbon_price_usd_per_tco2": carbon_price,
        "lowest_total_cost_option": ranked[0]["name"],
        "options": rows,
    }
