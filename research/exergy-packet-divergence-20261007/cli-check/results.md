# Pinned district-heat divergence check

**Pass: energy and thermal work potential differ on all four pinned real intervals.** This closes the numerical divergence sanity check that the meter could not run. It does not establish a changed operating decision, savings, customer value, a technological leap or transfer.

Each observation is timestamped `2024-11-17 06:00:00` in the fixture's undeclared local time zone. Data path: `C:\Users\Chris\Projects\quantity-and-quality\tests\fixtures\real_world_benchmarks.json` → `sources.xai4heat.rows`; SHA-256 `0a660aa0fa1ba0184baec21cdd498636ec576ca05abaa595fb58c3b774f0c786`. Source commit `fc7ee9ada9e2be658914c5b41e572c00e624ad1e`. These are publisher-processed district-heat observations excerpted into the existing regression fixture, not raw calorimeter records or the derived seasonal summary.

[Pinned source preprocessing notebook](https://github.com/xai4heat/xai4heat/blob/fc7ee9ada9e2be658914c5b41e572c00e624ad1e/notebooks/2024-25%20data%20pre-processing%20and%20initial%20EDA.ipynb) documents `qizm` as interval kWh, derived from energy-counter differences after 15-minute resampling, with thresholding and interpolation. The relevant documentation/code and source hash are in `unit_provenance.json`. No measurement trace was downloaded. Using 15 minutes to multiply `qizm` again would confuse interval energy with power.

| Station | Supply °C | Return °C | Ambient °C | E (kWh_th) | Signed X (kWh_ex) | X/E | Sign |
|---|---:|---:|---:|---:|---:|---:|---|
| L12 | 78.30 | 38.32 | 1.68 | 76.400 | 12.975984 | 0.169842726 | positive |
| L17 | 80.62 | 48.56 | 1.76 | 183.200 | 33.968695 | 0.185418639 | positive |
| L22 | 79.02 | 35.68 | 2.90 | 76.000 | 12.429826 | 0.163550348 | positive |
| L4 | 80.56 | 36.72 | 0.54 | 171.200 | 29.772960 | 0.173907478 | positive |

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

Sample size: **4 processed intervals**, from four substations at the same recorded time. Read/import/compute wall time: **0.131154 s** on the owner's machine, excluding tool startup/report serialization. Exact values, environments and source hashes are in `numbers.json`. The STEM general-script receipt remains **UNVERIFIABLE**: executed arithmetic is evidence, not a maintained scientific verifier or field validation.

Regenerate into a new directory to preserve the original receipt:

```powershell
python -X utf8 research/exergy-packet-divergence-20261007/reproduce.py --output-dir <new-directory>
```

The prior meter run is frozen as a negative control: 0/773 changed electrical-input scores is the X=E identity, not a product verdict. The exploration trace, failed paired run and stub runs remain unscored. There is no new thermal campaign, controller rescoring, world-model training or second architecture. Practical decision utility remains open; only the authorized smallest decision definition may follow this pass.
