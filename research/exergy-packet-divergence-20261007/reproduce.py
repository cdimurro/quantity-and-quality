"""One divergence check on four already pinned, processed XAI4HEAT intervals."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
from decimal import Decimal, localcontext
import hashlib
import json
import math
from pathlib import Path
import sys
import time

HERE = Path(__file__).resolve().parent
FIXTURE_REL = Path("tests/fixtures/real_world_benchmarks.json")


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def finite_number(row, field):
    value = row.get(field)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"Missing/nonfinite {field}: abort, do not impute")
    return value


def check(root: Path, output_dir: Path) -> dict:
    start = time.perf_counter()
    fixture = root / FIXTURE_REL
    provenance = json.loads((HERE / "unit_provenance.json").read_text(encoding="utf-8"))
    if digest(fixture) != provenance["fixture_sha256"]:
        raise ValueError("Pinned fixture changed; do not silently replace frozen inputs")
    if provenance["qizm_unit"] != "kWh per processed 15-minute interval":
        raise ValueError("Missing/unsupported heat-quantity unit")
    source = json.loads(fixture.read_text(encoding="utf-8"))["sources"]["xai4heat"]
    if source["commit"] != provenance["source_commit"]:
        raise ValueError("Source qualification and fixture revision do not match")
    rows = source["rows"]
    keys = {(row.get("station"), row.get("datetime")) for row in rows}
    if len(rows) != 4 or len(keys) != 4 or {row["station"] for row in rows} != {"L12", "L17", "L22", "L4"}:
        raise ValueError("Exactly four unique pinned stations/intervals required")

    sys.path.insert(0, str(root / "src"))
    import quantity_quality as qq

    results = []
    for row in rows:
        e = finite_number(row, "qizm")
        ts, tr, t0 = (finite_number(row, key) + 273.15 for key in ("t_sup_prim", "t_ret_prim", "t_amb"))
        if e <= 0 or min(ts, tr, t0) <= 0 or ts <= tr:
            raise ValueError("Unusable interval quantity or temperatures; abort")
        log_ratio = math.log(ts / tr)
        tlm = (ts - tr) / log_ratio
        f_signed = 1 - t0 * log_ratio / (ts - tr)
        f_supply, f_return = 1 - t0 / ts, 1 - t0 / tr
        x = e * f_signed
        expected = finite_number(row, "expected_primary_integrated_fx")
        canonical = qq.sensible_heat_exergy_factor_c(row["t_sup_prim"], row["t_ret_prim"], row["t_amb"])
        if abs(f_signed - expected) > 2e-15 or abs(f_signed - canonical) > 2e-15:
            raise ArithmeticError("Canonical/pinned factor check failed")
        sign = lambda value: 1 if value > 0 else (-1 if value < 0 else 0)
        if sign(f_supply) != sign(ts - t0) or sign(f_return) != sign(tr - t0) or sign(f_signed) != sign(tlm - t0):
            raise ArithmeticError("Signed thermal factor does not follow its temperature reference")
        if not f_return - 2e-15 <= f_signed <= f_supply + 2e-15:
            raise ArithmeticError("Integral does not lie between endpoint factors")

        # Separate formulation and numerical representation, using original decimal inputs.
        with localcontext() as ctx:
            ctx.prec = 50
            ed = Decimal(str(e))
            td, rd, ad = [Decimal(str(row[key])) + Decimal("273.15")
                          for key in ("t_sup_prim", "t_ret_prim", "t_amb")]
            delta_s = ed / (td - rd) * (td / rd).ln()
            xd = ed - ad * delta_s
        tolerance_kwh = max(1e-12, e * 1e-12)
        if abs(float(xd) - x) > tolerance_kwh or abs(e - x) <= tolerance_kwh:
            raise ArithmeticError("Independent entropy formulation or divergence check failed")
        results.append({"station": row["station"], "timestamp_local_as_recorded": row["datetime"],
                        "timezone": "not declared in fixture; no UTC conversion inferred",
                        "supply_c": row["t_sup_prim"], "return_c": row["t_ret_prim"], "ambient_c": row["t_amb"],
                        "environment": {"id": f"xai4heat-{row['station']}-{row['datetime']}-ambient-v1",
                                        "T0_K": t0, "P0_Pa": 101325, "P0_basis": "declared reference default",
                                        "composition": "pure liquid H2O reference; restricted thermal model"},
                        "energy_kwh": e, "energy_j": e * 3600000,
                        "signed_heat_availability_kwh_ex": x, "signed_heat_availability_j": x * 3600000,
                        "integrated_factor_signed": f_signed, "supply_factor_signed": f_supply,
                        "return_factor_signed": f_return, "logarithmic_mean_k": tlm,
                        "canonical_factor": canonical, "pinned_factor": expected,
                        "independent_entropy_formulation_kwh_ex": str(xd),
                        "independent_difference_kwh_ex": float(xd) - x,
                        "observed_sign": "positive: entire primary temperature span above recorded ambient",
                        "uncertainty": "sensor/row-specific preprocessing uncertainty not pinned; no calibrated absolute accuracy",
                        "pass": True})
    result = {"schema_version": "xai4heat-four-interval-divergence/1", "status": "PASS_DIVERGENCE_SANITY_ONLY",
              "scientific_outcome": "UNVERIFIABLE", "sample_size": 4, "passed_rows": len(results),
              "source": {"fixture_path": str(fixture), "fixture_sha256": digest(fixture),
                         "upstream_commit": source["commit"], "upstream_dataset_file_hashes": source["files"],
                         "unit_provenance_path": str(HERE / "unit_provenance.json"),
                         "unit_provenance_sha256": digest(HERE / "unit_provenance.json")},
              "boundary": "Primary water supply-to-return thermal availability drop; constant heat capacity, no pressure/kinetic/chemical terms",
              "signed_convention": "Positive Q released along water cooling path; sign is retained without clipping",
              "data_class": "Four pinned excerpts of publisher-processed calorimeter/temperature data; no new trace",
              "rows": results, "script_sha256": digest(__file__),
              "canonical_core_sha256": digest(root / "src/quantity_quality/core.py"),
              "generated_utc": datetime.now(timezone.utc).isoformat(),
              "wall_time_read_and_compute_s": time.perf_counter() - start,
              "claim_limits": ["not a policy replay", "not observed below-ambient behavior", "not a closed destruction account",
                               "not savings or customer utility", "not a technological leap or transfer"]}
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "numbers.json").write_text(json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    (output_dir / "results.md").write_text(report(result, provenance), encoding="utf-8")
    return result


def report(result, provenance):
    table = "\n".join(f"| {r['station']} | {r['supply_c']:.2f} | {r['return_c']:.2f} | {r['ambient_c']:.2f} | "
                      f"{r['energy_kwh']:.3f} | {r['signed_heat_availability_kwh_ex']:.6f} | "
                      f"{r['integrated_factor_signed']:.9f} | positive |" for r in result["rows"])
    return f"""# Pinned district-heat divergence check

**Pass: energy and thermal work potential differ on all four pinned real intervals.** This closes the numerical divergence sanity check that the meter could not run. It does not establish a changed operating decision, savings, customer value, a technological leap or transfer.

Each observation is timestamped `2024-11-17 06:00:00` in the fixture's undeclared local time zone. Data path: `{result['source']['fixture_path']}` → `sources.xai4heat.rows`; SHA-256 `{result['source']['fixture_sha256']}`. Source commit `{result['source']['upstream_commit']}`. These are publisher-processed district-heat observations excerpted into the existing regression fixture, not raw calorimeter records or the derived seasonal summary.

[Pinned source preprocessing notebook]({provenance['source_url']}) documents `qizm` as interval kWh, derived from energy-counter differences after 15-minute resampling, with thresholding and interpolation. The relevant documentation/code and source hash are in `unit_provenance.json`. No measurement trace was downloaded. Using 15 minutes to multiply `qizm` again would confuse interval energy with power.

| Station | Supply °C | Return °C | Ambient °C | E (kWh_th) | Signed X (kWh_ex) | X/E | Sign |
|---|---:|---:|---:|---:|---:|---:|---|
{table}

## Model, reference and sign

Use the primary supply-to-return sensible-water thermal availability drop, with constant heat capacity:

```text
E = qizm
X_signed = E * [1 - T0 * ln(Ts/Tr)/(Ts-Tr)]
T0 = recorded ambient + 273.15 K
Ts, Tr = recorded primary supply, return + 273.15 K
```

Each row declares its own ambient-reference environment, P0=101,325 Pa as a reference default, and pure liquid H2O reference composition. Only the thermal term is calculated; site pressure/composition, hydraulic, kinetic and chemical exergy are not inferred. The four exergy values are not summed into a common-reference settlement total.

Positive Q denotes heat released as primary water cools from supply to return. All four observed spans lie entirely above ambient, so both endpoint signed factors and the integrated factor are positive; X is smaller than E. The integrated sign follows logarithmic-mean temperature versus T0. There are no below-ambient observations among these four rows, so this result does not empirically test the negative branch. No thermal factor or balance residual is clipped.

This computed availability drop is not an exergy measurement at an unobserved heat-transfer surface, a complete material-flow account, exchanger destruction, secondary delivered heat or accepted building service. Secondary temperatures have no separately metered secondary energy in this fixture and receive no invented quantity. No mass-flow estimate is needed because the interval heat quantity is already supplied.

## Checks, timing and limits

All four rows passed divergence and sign checks, matched their pinned `expected_primary_integrated_fx` and the canonical Quantity and Quality calculation to 2e-15 absolute, and agreed with the independently evaluated 50-digit Decimal entropy-drop formulation `X = E - T0 * [E/(Ts-Tr) * ln(Ts/Tr)]` within max(1e-12 kWh, 1e-12·E). Required temperatures, positive quantity and unit provenance are validated; missing fields abort rather than impute. Sensor errors and row-specific interpolation flags are not pinned, so no calibrated uncertainty or accuracy claim follows.

Sample size: **4 processed intervals**, from four substations at the same recorded time. Read/import/compute wall time: **{result['wall_time_read_and_compute_s']:.6f} s** on the owner's machine, excluding tool startup/report serialization. Exact values, environments and source hashes are in `numbers.json`. The STEM general-script receipt remains **UNVERIFIABLE**: executed arithmetic is evidence, not a maintained scientific verifier or field validation.

Regenerate into a new directory to preserve the original receipt:

```powershell
python -X utf8 research/exergy-packet-divergence-20261007/reproduce.py --output-dir <new-directory>
```

The prior meter run is frozen as a negative control: 0/773 changed electrical-input scores is the X=E identity, not a product verdict. The exploration trace, failed paired run and stub runs remain unscored. There is no new thermal campaign, controller rescoring, world-model training or second architecture. Practical decision utility remains open; only the authorized smallest decision definition may follow this pass.
"""


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo-root", type=Path, default=HERE.parents[1])
    parser.add_argument("--output-dir", type=Path, default=HERE)
    args = parser.parse_args()
    result = check(args.repo_root.resolve(), args.output_dir.resolve())
    print(json.dumps({"status": result["status"], "passed_rows": result["passed_rows"],
                      "scientific_outcome": result["scientific_outcome"],
                      "wall_time_s": result["wall_time_read_and_compute_s"]}, indent=2))
