# One pinned district-heat divergence check

Recorded before calculation, 2026-10-07. Follow-up to the frozen Exergy Meter negative control. This is one four-interval sanity check, not a policy replay, a new architecture or a savings experiment.

## Inputs and qualification

Use exactly the four rows at `tests/fixtures/real_world_benchmarks.json -> sources.xai4heat.rows`, pinned to upstream commit `fc7ee9ada9e2be658914c5b41e572c00e624ad1e`. Do not use the separate `invalid_state` row, generated seasonal summaries or any newly acquired trace. Freeze the local fixture hash recorded in `unit_provenance.json`.

The upstream preprocessing notebook's documentation and code establish `qizm` as calorimeter-derived **kWh per processed 15-minute interval**, not instantaneous kW. Its construction includes resampling, thresholds and interpolation. The fixture is therefore a pinned excerpt of processed real data, not raw meter bytes. Source qualification downloads documentation/code only; no measurement trace is downloaded. Source URL, commit, notebook hash and relevant cells are saved in `unit_provenance.json`.

Required finite inputs per row: `qizm`, `t_sup_prim`, `t_ret_prim`, `t_amb`. Require positive heat quantity, positive kelvin temperatures and primary supply greater than return. All four rows must be present with unique station/time keys. Missing quantity, unit provenance or temperature aborts the whole check; do not infer flow or substitute another row. A separate mass-flow reading is unnecessary for this calculation because the reported interval heat quantity is already given. Secondary temperatures have no separately metered secondary heat quantity in this fixture and are not assigned the primary quantity.

## Environment, model and sign

Boundary: the thermal availability decrease of primary water cooling from recorded supply to return. Use a constant-heat-capacity sensible-water approximation, ignoring pressure, kinetic and chemical exergy changes. This is not the exergy of heat transferred through an unmeasured exchanger surface, total material-flow exergy, inferred exchanger destruction, or end-use service.

Declare one reference per interval: `T0 = recorded ambient + 273.15 K`; `P0 = 101325 Pa` as an explicit reference default; pure H2O liquid as reference composition for this restricted thermal model. Pressure and composition do not enter the calculation and are not inferred site observations. Each interval carries its own environment identity; their exergy values must not be combined into one common-reference settlement total.

Positive Q denotes thermal energy released by primary water along the supply-to-return path. Compute:

```text
E_kWh = qizm
E_J = qizm * 3,600,000
f_signed = 1 - T0 * ln(T_supply/T_return)/(T_supply - T_return)
X_signed = E * f_signed
f_supply = 1 - T0/T_supply
f_return = 1 - T0/T_return
```

No `max(0, ...)`, no exclusion of a negative thermal factor, and no fake destruction residual. Pointwise transfer-factor sign follows T versus T0. The integrated factor's sign follows the logarithmic-mean temperature versus T0. All four selected observations are above ambient throughout their recorded primary temperature span, so the measured-data check can establish the positive branch only. It cannot claim an observed below-ambient case.

## Pass condition and verification

For all four real rows, E and X must differ beyond arithmetic tolerance; computed sign must match the recorded temperature ordering; the integral must match the pinned `expected_primary_integrated_fx` within 2e-15 absolute. Compare with the canonical Quantity and Quality function on these supported positive-domain observations, and independently evaluate the entropy-drop formulation using 50-digit Decimal logarithms:

```text
C_interval = E/(T_supply - T_return)
Delta_S = C_interval * ln(T_supply/T_return)
X = E - T0 * Delta_S
```

`C_interval` is an algebraic interval thermal-capacity factor, not a measured mass or mass flow. Arithmetic agreement does not certify instrumentation or eliminate the constant-heat-capacity approximation. Sensor uncertainties and row-specific processing flags are not present, so do not claim calibrated absolute accuracy. STEM general-script status remains `UNVERIFIABLE`.

Only after this check passes may one smallest admissible decision be defined in a decision note. Do not run that decision experiment. Do not collect new measurements, train a world model, rescore the electrical controller, issue a Phase A/product verdict, or claim savings, customer utility, a technological leap or transfer.
