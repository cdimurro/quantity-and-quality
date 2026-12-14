"""Deterministic Environmental, GHG (Scope 1/2/3), and Lifecycle Abatement Engine."""

from __future__ import annotations

from typing import Any

from advisor_economics_engine import UNIT_TO_MWH

# IPCC AR6 Global Warming Potentials (fossil CH4 = 29.8 for GWP100, 82.5 for GWP20).
GWP_AR6 = {
    "gwp100": {"ch4": 29.8, "n2o": 273.0},
    "gwp20": {"ch4": 82.5, "n2o": 273.0},
}

# EPA GHG Emission Factors Hub (2024) direct combustion factors (HHV basis).
# Units: kg CO2 / MWh_HHV, g CH4 / MWh_HHV, g N2O / MWh_HHV, plus screening NOx/SO2/PM2.5 (g/MWh_HHV).
FUEL_COMBUSTION_FACTORS: dict[str, dict[str, Any]] = {
    "natural_gas": {
        "label": "Natural gas (pipeline)",
        "kg_co2_per_mwh": 180.9,
        "g_ch4_per_mwh": 3.41,
        "g_n2o_per_mwh": 0.34,
        "g_nox_per_mwh": 140.0,
        "g_so2_per_mwh": 0.9,
        "g_pm25_per_mwh": 11.0,
        "default_ch4_leakage_pct": 1.5,
        "kg_ch4_per_mwh_fuel": 65.1,  # ~55.5 MJ/kg CH4 -> 3600/55.5 kg/MWh
        "water_m3_per_mwh": 0.05,
    },
    "coal": {
        "label": "Bituminous coal",
        "kg_co2_per_mwh": 318.2,
        "g_ch4_per_mwh": 37.5,
        "g_n2o_per_mwh": 5.46,
        "g_nox_per_mwh": 650.0,
        "g_so2_per_mwh": 900.0,
        "g_pm25_per_mwh": 80.0,
        "default_ch4_leakage_pct": 0.0,
        "water_m3_per_mwh": 0.40,
    },
    "diesel": {
        "label": "Diesel / Distillate fuel oil No. 2",
        "kg_co2_per_mwh": 252.3,
        "g_ch4_per_mwh": 10.2,
        "g_n2o_per_mwh": 2.05,
        "g_nox_per_mwh": 350.0,
        "g_so2_per_mwh": 25.0,
        "g_pm25_per_mwh": 25.0,
        "default_ch4_leakage_pct": 0.0,
        "water_m3_per_mwh": 0.10,
    },
    "fuel_oil": {
        "label": "Residual fuel oil No. 6",
        "kg_co2_per_mwh": 256.3,
        "g_ch4_per_mwh": 10.2,
        "g_n2o_per_mwh": 2.05,
        "g_nox_per_mwh": 420.0,
        "g_so2_per_mwh": 450.0,
        "g_pm25_per_mwh": 45.0,
        "default_ch4_leakage_pct": 0.0,
        "water_m3_per_mwh": 0.12,
    },
    "gasoline": {
        "label": "Motor gasoline",
        "kg_co2_per_mwh": 239.6,
        "g_ch4_per_mwh": 10.2,
        "g_n2o_per_mwh": 2.05,
        "g_nox_per_mwh": 220.0,
        "g_so2_per_mwh": 10.0,
        "g_pm25_per_mwh": 15.0,
        "default_ch4_leakage_pct": 0.0,
        "water_m3_per_mwh": 0.10,
    },
    "propane": {
        "label": "Propane / LPG",
        "kg_co2_per_mwh": 214.5,
        "g_ch4_per_mwh": 10.2,
        "g_n2o_per_mwh": 2.05,
        "g_nox_per_mwh": 160.0,
        "g_so2_per_mwh": 1.0,
        "g_pm25_per_mwh": 12.0,
        "default_ch4_leakage_pct": 0.0,
        "water_m3_per_mwh": 0.06,
    },
    "biomass": {
        "label": "Wood / solid biomass (biogenic CO2 tracked separately)",
        "kg_co2_per_mwh": 0.0,
        "biogenic_kg_co2_per_mwh": 320.0,
        "g_ch4_per_mwh": 24.6,
        "g_n2o_per_mwh": 12.3,
        "g_nox_per_mwh": 300.0,
        "g_so2_per_mwh": 20.0,
        "g_pm25_per_mwh": 120.0,
        "default_ch4_leakage_pct": 0.0,
        "water_m3_per_mwh": 0.15,
    },
    "hydrogen_grey": {
        "label": "Grey hydrogen (unabated SMR, ~10.5 kg CO2e/kg H2)",
        "kg_co2_per_mwh": 266.5,  # 10.5 / 0.0394 MWh_HHV
        "g_ch4_per_mwh": 0.0,
        "g_n2o_per_mwh": 0.0,
        "g_nox_per_mwh": 40.0,
        "g_so2_per_mwh": 0.0,
        "g_pm25_per_mwh": 0.0,
        "default_ch4_leakage_pct": 0.0,
        "water_m3_per_mwh": 0.35,
    },
    "hydrogen_blue": {
        "label": "Blue hydrogen (SMR/ATR + ~90% CCS, ~2.5 kg CO2e/kg H2)",
        "kg_co2_per_mwh": 63.5,
        "g_ch4_per_mwh": 0.0,
        "g_n2o_per_mwh": 0.0,
        "g_nox_per_mwh": 35.0,
        "g_so2_per_mwh": 0.0,
        "g_pm25_per_mwh": 0.0,
        "default_ch4_leakage_pct": 0.0,
        "water_m3_per_mwh": 0.45,
    },
    "hydrogen_green": {
        "label": "Green hydrogen (renewable electrolysis, ~0.4 kg CO2e/kg H2)",
        "kg_co2_per_mwh": 10.2,
        "g_ch4_per_mwh": 0.0,
        "g_n2o_per_mwh": 0.0,
        "g_nox_per_mwh": 0.0,
        "g_so2_per_mwh": 0.0,
        "g_pm25_per_mwh": 0.0,
        "default_ch4_leakage_pct": 0.0,
        "water_m3_per_mwh": 0.38,
    },
}

# Grid Scope 2 average emission intensities (kg CO2e / MWh) — EPA eGRID 2022/2023 & IEA/EEA 2024.
GRID_FACTORS_KG_PER_MWH: dict[str, tuple[str, float]] = {
    "US_AVG": ("United States average (EPA eGRID)", 371.0),
    "CAMX": ("California (eGRID CAMX)", 225.0),
    "ERCT": ("Texas / ERCOT (eGRID ERCT)", 368.0),
    "NYCW": ("New York City / Westchester (eGRID NYCW)", 367.0),
    "NYUP": ("Upstate New York (eGRID NYUP)", 114.0),
    "NEWE": ("New England (eGRID NEWE)", 242.0),
    "RFCE": ("Mid-Atlantic / PJM East (eGRID RFCE)", 295.0),
    "RFCW": ("Midwest / PJM West (eGRID RFCW)", 451.0),
    "SRSO": ("Southeast US (eGRID SRSO)", 392.0),
    "SRMW": ("Central Midwest (eGRID SRMW)", 619.0),
    "NWPP": ("Northwest US (eGRID NWPP)", 269.0),
    "AZNM": ("Southwest US (eGRID AZNM)", 351.0),
    "FRCC": ("Florida (eGRID FRCC)", 375.0),
    "EU_AVG": ("European Union average (EEA 2024)", 213.0),
    "UK": ("United Kingdom grid (DESNZ 2024)", 193.0),
    "FR": ("France grid (nuclear/hydro dominated)", 52.0),
    "DE": ("Germany grid", 344.0),
    "SE": ("Sweden grid", 24.0),
    "CA": ("Canada national average", 110.0),
    "JP": ("Japan grid", 457.0),
    "AU": ("Australia grid", 549.0),
    "CN": ("China grid", 557.0),
    "IN": ("India grid", 713.0),
    "GLOBAL_AVG": ("Global electricity average (IEA 2024)", 445.0),
}

# Screening embodied carbon, water consumption, and land footprint (NREL LCA Harmonization).
TECH_FOOTPRINT_BENCHMARKS: dict[str, dict[str, float]] = {
    "solar_pv": {
        "embodied_kg_co2e_per_kw": 750.0,
        "water_m3_per_mwh": 0.02,
        "land_m2_per_mwh_yr": 12.0,
    },
    "onshore_wind": {
        "embodied_kg_co2e_per_kw": 350.0,
        "water_m3_per_mwh": 0.004,
        "land_m2_per_mwh_yr": 2.0,
    },
    "offshore_wind": {
        "embodied_kg_co2e_per_kw": 450.0,
        "water_m3_per_mwh": 0.004,
        "land_m2_per_mwh_yr": 0.5,
    },
    "nuclear": {
        "embodied_kg_co2e_per_kw": 600.0,
        "water_m3_per_mwh": 2.3,
        "land_m2_per_mwh_yr": 0.3,
    },
    "bess_lfp": {
        "embodied_kg_co2e_per_kwh": 75.0,
        "water_m3_per_mwh": 0.05,
        "land_m2_per_mwh_yr": 0.2,
    },
    "heat_pump": {
        "embodied_kg_co2e_per_kw": 120.0,
        "water_m3_per_mwh": 0.0,
        "land_m2_per_mwh_yr": 0.1,
    },
    "gas_ccgt": {
        "embodied_kg_co2e_per_kw": 200.0,
        "water_m3_per_mwh": 0.85,
        "land_m2_per_mwh_yr": 0.5,
    },
}


def env_emissions_footprint(args: dict[str, Any]) -> dict[str, Any]:
    """Calculate Scope 1, Scope 2, and upstream Scope 3 (methane) GHG emissions, criteria pollutants, and SCC."""
    quantity = float(args.get("energy_quantity", 0.0))
    unit = str(args.get("energy_unit") or "MWh").strip().lower()
    if quantity <= 0:
        return {"ok": False, "error": "energy_quantity must be > 0."}
    if unit not in UNIT_TO_MWH:
        return {
            "ok": False,
            "error": f"Unsupported energy_unit '{unit}'. Supported: {', '.join(sorted(UNIT_TO_MWH))}.",
        }

    energy_mwh = quantity * UNIT_TO_MWH[unit]
    carrier = str(args.get("carrier") or "natural_gas").strip().lower()
    gwp_horizon = str(args.get("gwp_horizon") or "gwp100").strip().lower()
    gwp = GWP_AR6.get(gwp_horizon, GWP_AR6["gwp100"])
    scc = float(args.get("social_cost_of_carbon_usd_per_tco2", 190.0))

    scope1_tco2e = 0.0
    scope2_tco2e = 0.0
    scope3_methane_tco2e = 0.0
    biogenic_tco2 = 0.0
    pollutants_kg = {"nox_kg": 0.0, "so2_kg": 0.0, "pm25_kg": 0.0}
    basis_label = ""
    water_m3 = 0.0

    if carrier == "electricity":
        region = str(args.get("grid_region") or "US_AVG").strip().upper()
        custom_ef = args.get("custom_grid_kg_co2e_per_mwh")
        if custom_ef is not None:
            ef_kg_mwh = float(custom_ef)
            basis_label = f"Custom grid ({ef_kg_mwh} kg CO2e/MWh)"
        else:
            if region not in GRID_FACTORS_KG_PER_MWH:
                return {
                    "ok": False,
                    "error": f"Unknown grid_region '{region}'. Available: {', '.join(sorted(GRID_FACTORS_KG_PER_MWH))}.",
                }
            basis_label, ef_kg_mwh = GRID_FACTORS_KG_PER_MWH[region]
        scope2_tco2e = energy_mwh * ef_kg_mwh / 1000.0
        water_m3 = energy_mwh * 1.1
    else:
        entry = FUEL_COMBUSTION_FACTORS.get(carrier)
        if not entry:
            return {
                "ok": False,
                "error": f"Unknown carrier '{carrier}'. Available: electricity, {', '.join(sorted(FUEL_COMBUSTION_FACTORS))}.",
            }
        basis_label = entry["label"]
        co2_kg = energy_mwh * entry["kg_co2_per_mwh"]
        ch4_co2e_kg = energy_mwh * (entry["g_ch4_per_mwh"] / 1000.0) * gwp["ch4"]
        n2o_co2e_kg = energy_mwh * (entry["g_n2o_per_mwh"] / 1000.0) * gwp["n2o"]
        scope1_tco2e = (co2_kg + ch4_co2e_kg + n2o_co2e_kg) / 1000.0
        biogenic_tco2 = energy_mwh * entry.get("biogenic_kg_co2_per_mwh", 0.0) / 1000.0
        pollutants_kg = {
            "nox_kg": round(energy_mwh * entry["g_nox_per_mwh"] / 1000.0, 2),
            "so2_kg": round(energy_mwh * entry["g_so2_per_mwh"] / 1000.0, 2),
            "pm25_kg": round(energy_mwh * entry["g_pm25_per_mwh"] / 1000.0, 2),
        }
        water_m3 = energy_mwh * entry.get("water_m3_per_mwh", 0.0)
        leak_pct = args.get("methane_leakage_pct")
        if leak_pct is None and args.get("include_upstream_methane"):
            leak_pct = entry.get("default_ch4_leakage_pct", 0.0)
        if leak_pct is not None and float(leak_pct) > 0 and entry.get("kg_ch4_per_mwh_fuel"):
            leaked_ch4_kg = energy_mwh * entry["kg_ch4_per_mwh_fuel"] * (float(leak_pct) / 100.0)
            scope3_methane_tco2e = leaked_ch4_kg * gwp["ch4"] / 1000.0

    total_tco2e = scope1_tco2e + scope2_tco2e + scope3_methane_tco2e
    intensity_kg_per_mwh = (total_tco2e * 1000.0) / energy_mwh

    out: dict[str, Any] = {
        "ok": True,
        "carrier": carrier,
        "basis": basis_label,
        "energy_mwh": round(energy_mwh, 3),
        "gwp_basis": f"IPCC AR6 {gwp_horizon.upper()} (CH4={gwp['ch4']}, N2O={gwp['n2o']})",
        "scope1_tco2e": round(scope1_tco2e, 3),
        "scope2_tco2e": round(scope2_tco2e, 3),
        "scope3_upstream_methane_tco2e": round(scope3_methane_tco2e, 3),
        "biogenic_tco2_separate": round(biogenic_tco2, 3),
        "total_tco2e": round(total_tco2e, 3),
        "intensity_kg_co2e_per_mwh": round(intensity_kg_per_mwh, 2),
        "intensity_kg_co2e_per_kwh": round(intensity_kg_per_mwh / 1000.0, 4),
        "criteria_pollutants_screening": pollutants_kg,
        "water_consumption_m3_est": round(water_m3, 1),
        "social_cost_of_carbon_usd": round(total_tco2e * scc, 2),
        "social_cost_of_carbon_rate_usd_per_tco2": scc,
    }

    fx = args.get("fx")
    if fx is not None and float(fx) > 0:
        out["fx"] = round(float(fx), 4)
        out["intensity_kg_co2e_per_mwh_ex"] = round(intensity_kg_per_mwh / float(fx), 2)

    return out


def env_lifecycle_abate(args: dict[str, Any]) -> dict[str, Any]:
    """Compare baseline vs clean option on lifecycle GHG abatement, embodied carbon payback, water, and land."""
    base_tco2_yr = float(args.get("baseline_annual_tco2e", 0.0))
    alt_tco2_yr = float(args.get("alternative_annual_tco2e", 0.0))
    lifetime_years = int(args.get("lifetime_years", 15))
    if lifetime_years <= 0:
        return {"ok": False, "error": "lifetime_years must be >= 1."}

    embodied_tco2e = args.get("embodied_tco2e")
    tech = str(args.get("technology") or "").strip().lower()
    capacity_kw = float(args.get("capacity_kw", 0.0))
    capacity_kwh = float(args.get("capacity_kwh", 0.0))
    annual_mwh = float(args.get("annual_mwh", 0.0))

    bench = TECH_FOOTPRINT_BENCHMARKS.get(tech)
    if embodied_tco2e is None:
        if bench and "embodied_kg_co2e_per_kw" in bench and capacity_kw > 0:
            embodied_tco2e = capacity_kw * bench["embodied_kg_co2e_per_kw"] / 1000.0
        elif bench and "embodied_kg_co2e_per_kwh" in bench and capacity_kwh > 0:
            embodied_tco2e = capacity_kwh * bench["embodied_kg_co2e_per_kwh"] / 1000.0
        else:
            embodied_tco2e = 0.0
    else:
        embodied_tco2e = float(embodied_tco2e)

    annual_avoided = base_tco2_yr - alt_tco2_yr
    gross_lifetime_avoided = annual_avoided * lifetime_years
    net_lifetime_avoided = gross_lifetime_avoided - embodied_tco2e
    carbon_payback_yr = (
        round(embodied_tco2e / annual_avoided, 2)
        if embodied_tco2e > 0 and annual_avoided > 0
        else 0.0
    )
    pct_reduction = (
        round((net_lifetime_avoided / (base_tco2_yr * lifetime_years)) * 100.0, 1)
        if base_tco2_yr > 0
        else None
    )

    result: dict[str, Any] = {
        "ok": True,
        "lifetime_years": lifetime_years,
        "baseline_annual_tco2e": round(base_tco2_yr, 2),
        "alternative_annual_tco2e": round(alt_tco2_yr, 2),
        "annual_avoided_tco2e": round(annual_avoided, 2),
        "embodied_tco2e": round(embodied_tco2e, 2),
        "carbon_payback_years": carbon_payback_yr,
        "net_lifetime_avoided_tco2e": round(net_lifetime_avoided, 2),
        "net_lifecycle_reduction_pct": pct_reduction,
    }

    inc_cost_usd = args.get("incremental_lifetime_cost_usd")
    if inc_cost_usd is not None and net_lifetime_avoided > 1e-6:
        result["marginal_abatement_cost_usd_per_tco2e"] = round(
            float(inc_cost_usd) / net_lifetime_avoided, 2
        )

    if bench and annual_mwh > 0:
        result["water_consumption_m3_per_yr"] = round(annual_mwh * bench["water_m3_per_mwh"], 1)
        land_m2 = annual_mwh * bench["land_m2_per_mwh_yr"]
        result["land_footprint_m2"] = round(land_m2, 1)
        result["land_footprint_hectares"] = round(land_m2 / 10_000.0, 3)

    return result
