"""Deterministic Energy Policy, Tax Credit, Carbon Pricing & CBAM Compliance Engine."""

from __future__ import annotations

from typing import Any

# Default EU CBAM direct + indirect screening benchmarks (tCO2e / tonne product) when user omits.
CBAM_DEFAULT_BENCHMARKS: dict[str, dict[str, float]] = {
    "steel_bf_bof": {"default_embedded": 2.00, "eu_free_alloc_benchmark": 1.33},
    "steel_eaf": {"default_embedded": 0.45, "eu_free_alloc_benchmark": 0.28},
    "cement_clinker": {"default_embedded": 0.85, "eu_free_alloc_benchmark": 0.69},
    "aluminum_primary": {"default_embedded": 8.50, "eu_free_alloc_benchmark": 1.46},
    "fertilizer_ammonia": {"default_embedded": 2.40, "eu_free_alloc_benchmark": 1.57},
    "hydrogen": {"default_embedded": 10.0, "eu_free_alloc_benchmark": 6.84},
}

# EU CBAM gradual phase-in share of emissions subject to CBAM (2026-2034 schedule).
CBAM_PHASEIN_SHARE: dict[int, float] = {
    2026: 0.025,
    2027: 0.05,
    2028: 0.10,
    2029: 0.225,
    2030: 0.485,
    2031: 0.61,
    2032: 0.735,
    2033: 0.86,
    2034: 1.00,
}

# Statutory Building Performance Standards & Carbon Pricing reference rates.
COMPLIANCE_PRESETS: dict[str, dict[str, Any]] = {
    "nyc_ll97": {
        "name": "NYC Local Law 97",
        "penalty_usd_per_tco2e": 268.0,
        "currency": "USD",
        "source_url": "https://www.nyc.gov/site/sustainablebuildings/ll97/local-law-97.page",
    },
    "boston_berdo": {
        "name": "Boston BERDO 2.0",
        "penalty_usd_per_tco2e": 234.0,
        "currency": "USD",
        "source_url": "https://www.boston.gov/departments/environment/building-emissions-reduction-and-disclosure",
    },
    "eu_ets": {
        "name": "EU Emissions Trading System (EU ETS)",
        "default_price_eur_per_tco2": 70.0,
        "currency": "EUR",
        "source_url": "https://climate.ec.europa.eu/eu-action/eu-emissions-trading-system-eu-ets_en",
    },
    "uk_ets": {
        "name": "UK Emissions Trading Scheme (UK ETS)",
        "default_price_usd_per_tco2": 52.0,
        "currency": "USD",
        "source_url": "https://www.gov.uk/government/publications/participating-in-the-uk-ets",
    },
    "ca_cap_and_trade": {
        "name": "California Cap-and-Trade (CARB / WCI)",
        "default_price_usd_per_tco2": 38.0,
        "currency": "USD",
        "source_url": "https://ww2.arb.ca.gov/our-work/programs/cap-and-trade-program",
    },
    "rggi": {
        "name": "Regional Greenhouse Gas Initiative (RGGI)",
        "default_price_usd_per_tco2": 22.0,
        "currency": "USD",
        "source_url": "https://www.rggi.org/",
    },
}

POLICY_FRAMEWORKS: dict[str, dict[str, Any]] = {
    "us_federal": {
        "jurisdiction": "United States (Federal)",
        "programs": [
            "45Y / 48E Clean Electricity PTC & ITC (tech-neutral zero-GHG generation & storage; prevailing wage 5x multiplier; +10% domestic content; +10% energy community).",
            "45V Clean Hydrogen PTC (4 lifecycle GHG tiers: <0.45 -> $3.00/kg, 0.45-1.5 -> $1.00/kg, 1.5-2.5 -> $0.75/kg, 2.5-4.0 -> $0.60/kg over 10 yrs).",
            "45Q Carbon Oxide Sequestration ($85/t saline storage, $60/t utilization/EOR, $180/t DAC storage, $130/t DAC utilization over 12 yrs).",
            "25C / 25D Residential Clean Energy & Heat Pump credits; 179D Commercial Building Efficiency Deduction.",
        ],
        "currency_note": "Verify 2025-2026 federal tax-credit phaseouts or legislative amendments via web_search for current project eligibility.",
        "official_urls": [
            "https://www.irs.gov/credits-and-deductions-under-the-inflation-reduction-act-of-2022",
            "https://www.energy.gov/lpo/inflation-reduction-act-2022",
        ],
    },
    "us_state": {
        "jurisdiction": "United States (State & Municipal)",
        "programs": [
            "NYC Local Law 97: $268/tCO2e annual penalty for emissions above occupancy-specific limits (2024-2029 and stricter 2030-2034 periods).",
            "Boston BERDO 2.0: $234/tCO2e alternative compliance payment / penalty for large buildings.",
            "California Cap-and-Trade (CARB), Low Carbon Fuel Standard (LCFS), Title 24 electrification standards.",
            "RGGI (Northeast power-sector cap-and-trade) and state Renewable Portfolio Standards (RPS) / Clean Energy Standards.",
        ],
        "currency_note": "Check state PUC / CARB / NYC DOB updates via web_search for latest auction clearing prices and rule amendments.",
        "official_urls": [
            "https://www.nyc.gov/site/sustainablebuildings/ll97/local-law-97.page",
            "https://ww2.arb.ca.gov/our-work/programs/cap-and-trade-program",
            "https://www.rggi.org/",
        ],
    },
    "eu": {
        "jurisdiction": "European Union",
        "programs": [
            "EU ETS: Cap-and-trade covering power, heavy industry, aviation, and maritime (~40% of EU GHG); free allocation phasing down 2026-2034.",
            "EU CBAM: Definitive regime starts Jan 1, 2026 for steel, cement, aluminum, fertilizers, electricity, and hydrogen; charges (embedded emissions - EU free allocation) * (EU ETS - origin carbon price).",
            "RED III (42.5% binding 2030 renewable target), EED (Energy Efficiency Directive), EPBD (Energy Performance of Buildings Directive), ReFuelEU Aviation/FuelEU Maritime.",
        ],
        "currency_note": "Check live EU ETS EUA price and latest CBAM implementing acts via web_search when quoting current market prices.",
        "official_urls": [
            "https://taxation-customs.ec.europa.eu/carbon-border-adjustment-mechanism_en",
            "https://climate.ec.europa.eu/eu-action/eu-emissions-trading-system-eu-ets_en",
        ],
    },
    "uk": {
        "jurisdiction": "United Kingdom",
        "programs": [
            "UK ETS (power, industry, aviation), UK CBAM (scheduled 2027), Contracts for Difference (CfD) renewable auctions, Boiler Upgrade Scheme (heat pump grants).",
        ],
        "currency_note": "Check GOV.UK via web_search for latest CfD allocation round strike prices and UK CBAM scope.",
        "official_urls": [
            "https://www.gov.uk/government/collections/uk-emissions-trading-scheme-uk-ets"
        ],
    },
    "canada": {
        "jurisdiction": "Canada",
        "programs": [
            "Federal Output-Based Pricing System (OBPS) for industrial emitters, Clean Electricity / Clean Technology / Clean Hydrogen Investment Tax Credits (15%-40% refundable ITCs).",
        ],
        "currency_note": "Check Canada.ca via web_search for current carbon backstop and Clean Economy ITC status.",
        "official_urls": [
            "https://www.canada.ca/en/services/environment/weather/climatechange/climate-action/pricing-carbon-pollution.html"
        ],
    },
}


def policy_incentive_calculator(args: dict[str, Any]) -> dict[str, Any]:
    """Calculate statutory tax credits, CBAM border levies, and carbon compliance exposure."""
    program = str(args.get("program") or "").strip().lower()
    fx_eur_to_usd = float(args.get("eur_to_usd", 1.08))

    if program in {"us_48e_itc", "itc"}:
        capex = float(args.get("capex_usd", 0.0))
        prevailing_wage = bool(args.get("prevailing_wage", True))
        domestic_content = bool(args.get("domestic_content", False))
        energy_community = bool(args.get("energy_community", False))
        base_pct = 30.0 if prevailing_wage else 6.0
        bonus_pct = (10.0 if domestic_content else 0.0) + (10.0 if energy_community else 0.0)
        total_pct = base_pct + bonus_pct
        credit_usd = capex * (total_pct / 100.0)
        return {
            "ok": True,
            "program": "US Section 48E Clean Electricity ITC",
            "credit_rate_pct": total_pct,
            "base_rate_pct": base_pct,
            "bonus_rate_pct": bonus_pct,
            "capex_usd": round(capex, 2),
            "tax_credit_usd": round(credit_usd, 2),
            "net_capex_after_credit_usd": round(capex - credit_usd, 2),
            "note": "Statutory IRA baseline; check current 2025-2026 legislative phaseout rules via web_search for project-specific start-of-construction deadlines.",
        }

    if program in {"us_45y_ptc", "ptc"}:
        annual_mwh = float(args.get("annual_mwh", 0.0))
        prevailing_wage = bool(args.get("prevailing_wage", True))
        domestic_content = bool(args.get("domestic_content", False))
        energy_community = bool(args.get("energy_community", False))
        base_rate = float(args.get("ptc_rate_usd_per_mwh", 30.0 if prevailing_wage else 6.0))
        mult = 1.0 + (0.10 if domestic_content else 0.0) + (0.10 if energy_community else 0.0)
        effective_rate = base_rate * mult
        years = int(args.get("credit_years", 10))
        annual_credit = annual_mwh * effective_rate
        return {
            "ok": True,
            "program": "US Section 45Y Clean Electricity PTC",
            "effective_ptc_usd_per_mwh": round(effective_rate, 2),
            "effective_ptc_usd_per_kwh": round(effective_rate / 1000.0, 4),
            "annual_credit_usd": round(annual_credit, 2),
            "total_undiscounted_credit_usd": round(annual_credit * years, 2),
            "credit_years": years,
            "note": "Inflation-adjusted baseline (~$30/MWh with prevailing wage); verify latest IRS annual inflation notice and current federal phaseout law.",
        }

    if program in {"us_45v_hydrogen", "45v"}:
        kg_h2_yr = float(args.get("annual_kg_h2", 0.0))
        ghg_intensity = float(args.get("lifecycle_kg_co2e_per_kg_h2", 0.0))
        prevailing_wage = bool(args.get("prevailing_wage", True))
        if ghg_intensity < 0.45:
            tier, rate = "Tier 1 (<0.45 kg CO2e/kg H2)", 3.00
        elif ghg_intensity < 1.50:
            tier, rate = "Tier 2 (0.45-1.50 kg CO2e/kg H2)", 1.00
        elif ghg_intensity < 2.50:
            tier, rate = "Tier 3 (1.50-2.50 kg CO2e/kg H2)", 0.75
        elif ghg_intensity <= 4.00:
            tier, rate = "Tier 4 (2.50-4.00 kg CO2e/kg H2)", 0.60
        else:
            tier, rate = "Ineligible (>4.00 kg CO2e/kg H2)", 0.00
        if not prevailing_wage:
            rate *= 0.20
        years = 10
        return {
            "ok": True,
            "program": "US Section 45V Clean Hydrogen PTC",
            "tier": tier,
            "credit_usd_per_kg_h2": round(rate, 2),
            "credit_usd_per_mwh_lhv": round(rate / 0.03333, 2),
            "annual_credit_usd": round(kg_h2_yr * rate, 2),
            "total_10yr_credit_usd": round(kg_h2_yr * rate * years, 2),
            "lifecycle_kg_co2e_per_kg_h2": ghg_intensity,
            "note": "Verify current 45V construction deadline and Treasury three-pillars rules via web_search.",
        }

    if program in {"us_45q_ccs", "45q"}:
        annual_tco2 = float(args.get("annual_tco2_captured", 0.0))
        pathway = str(args.get("pathway") or "point_source_storage").strip().lower()
        rates = {
            "point_source_storage": 85.0,
            "point_source_utilization": 60.0,
            "dac_storage": 180.0,
            "dac_utilization": 130.0,
        }
        if pathway not in rates:
            return {
                "ok": False,
                "error": f"Unknown 45Q pathway '{pathway}'. Use: {', '.join(rates)}.",
            }
        rate = rates[pathway]
        years = 12
        return {
            "ok": True,
            "program": "US Section 45Q Carbon Oxide Sequestration",
            "pathway": pathway,
            "credit_usd_per_tco2": rate,
            "annual_credit_usd": round(annual_tco2 * rate, 2),
            "total_12yr_credit_usd": round(annual_tco2 * rate * years, 2),
            "credit_years": years,
        }

    if program in {"eu_cbam", "cbam"}:
        tonnes = float(args.get("import_tonnes", 0.0))
        product = str(args.get("product") or "steel_bf_bof").strip().lower()
        year = int(args.get("year", 2034))
        bench = CBAM_DEFAULT_BENCHMARKS.get(
            product, {"default_embedded": 1.0, "eu_free_alloc_benchmark": 0.0}
        )
        embedded = float(args.get("embedded_tco2e_per_tonne", bench["default_embedded"]))
        eu_free_bench = float(
            args.get("eu_free_alloc_benchmark_tco2e_per_tonne", bench["eu_free_alloc_benchmark"])
        )
        eu_ets_eur = float(args.get("eu_ets_eur_per_tco2", 70.0))
        origin_price_eur = float(args.get("origin_carbon_price_eur_per_tco2", 0.0))

        phase_in = CBAM_PHASEIN_SHARE.get(year, 1.0 if year >= 2034 else 0.0)
        free_alloc_remaining = eu_free_bench * (1.0 - phase_in)
        chargeable_per_t = max(0.0, embedded - free_alloc_remaining)
        net_price_eur = max(0.0, eu_ets_eur - origin_price_eur)
        levy_eur_per_t = chargeable_per_t * net_price_eur
        total_levy_eur = levy_eur_per_t * tonnes
        return {
            "ok": True,
            "program": "EU Carbon Border Adjustment Mechanism (CBAM)",
            "product": product,
            "year": year,
            "cbam_phasein_share": phase_in,
            "embedded_tco2e_per_tonne": round(embedded, 3),
            "free_allocation_deduction_tco2e_per_tonne": round(free_alloc_remaining, 3),
            "chargeable_tco2e_per_tonne": round(chargeable_per_t, 3),
            "net_carbon_price_eur_per_tco2": round(net_price_eur, 2),
            "cbam_levy_eur_per_tonne": round(levy_eur_per_t, 2),
            "cbam_levy_usd_per_tonne": round(levy_eur_per_t * fx_eur_to_usd, 2),
            "total_cbam_levy_eur": round(total_levy_eur, 2),
            "total_cbam_levy_usd": round(total_levy_eur * fx_eur_to_usd, 2),
            "import_tonnes": tonnes,
        }

    if program in {
        "carbon_compliance",
        "nyc_ll97",
        "boston_berdo",
        "eu_ets",
        "uk_ets",
        "ca_cap_and_trade",
        "rggi",
    }:
        regime = str(args.get("regime") or program).strip().lower()
        preset = COMPLIANCE_PRESETS.get(regime, {})
        annual_tco2 = float(args.get("annual_emissions_tco2e", 0.0))
        cap_tco2 = float(args.get("emissions_limit_or_free_alloc_tco2e", 0.0))
        excess = max(0.0, annual_tco2 - cap_tco2)
        default_rate = (
            preset.get("penalty_usd_per_tco2e")
            or preset.get("default_price_usd_per_tco2")
            or (preset.get("default_price_eur_per_tco2", 50.0) * fx_eur_to_usd)
        )
        rate_usd = float(args.get("carbon_price_or_penalty_usd_per_tco2e", default_rate))
        return {
            "ok": True,
            "program": preset.get("name", f"Carbon compliance ({regime})"),
            "annual_emissions_tco2e": round(annual_tco2, 2),
            "emissions_limit_tco2e": round(cap_tco2, 2),
            "excess_emissions_tco2e": round(excess, 2),
            "rate_usd_per_tco2e": round(rate_usd, 2),
            "annual_compliance_cost_usd": round(excess * rate_usd, 2),
            "source_url": preset.get("source_url"),
        }

    return {
        "ok": False,
        "error": (
            f"Unknown program '{program}'. Supported: us_48e_itc, us_45y_ptc, "
            "us_45v_hydrogen, us_45q_ccs, eu_cbam, nyc_ll97, boston_berdo, eu_ets, uk_ets, ca_cap_and_trade, rggi, carbon_compliance."
        ),
    }


def policy_lookup_framework(args: dict[str, Any]) -> dict[str, Any]:
    """Return structured statutory reference summary and official links for a jurisdiction."""
    jurisdiction = str(args.get("jurisdiction") or "us_federal").strip().lower()
    if jurisdiction == "all":
        return {"ok": True, "frameworks": POLICY_FRAMEWORKS}
    entry = POLICY_FRAMEWORKS.get(jurisdiction)
    if not entry:
        return {
            "ok": False,
            "error": f"Unknown jurisdiction '{jurisdiction}'. Supported: all, {', '.join(sorted(POLICY_FRAMEWORKS))}.",
        }
    return {"ok": True, **entry}
