---
name: quantity-and-quality
description: Compute deterministic thermodynamic stream quantity, Exergy Factor (fx), accessible exergy (MWh_ex), Gouy-Stodola exergy destruction (MJ/K), thermal cascades, minimum separation work, and circularity exergy advantage via the 14 quantity-and-quality MCP tools.
---

# Quantity & Quality Agent Skill (Layer 2 — 14 MCP Tools)

Use this skill whenever an energy question requires exact second-law
thermodynamics rather than coarse first-law energy sums.

## Tool Selection (14 Read-Only MCP Tools)

- **Core stream & energy accounting**: `calculate_stream`, `account_energy`,
  `report_energy`, `thermal_exergy`, `cooling_exergy`
- **Exergy matching & cascades**: `assess_exergy_match`, `thermal_cascade_match`
- **Materials & circularity physics**: `minimum_separation_work`,
  `circularity_exergy_advantage`
- **Reference & schema discovery**: `capabilities`, `registry`, `tiers`,
  `reference_examples`, `reference_example`

## Core Rules

1. Always report energy quantity (`MWh`) alongside Exergy Factor (`fx`),
   accessible exergy (`MWh_ex`), reference environment (`T0 = 20.0 C` /
   `293.15 K` default), and fidelity tier (`F0`–`F3`).
2. Never present screening calculations as certified equipment design.
3. Hand off uncertain `F0` physical states and candidate interventions to
   `information-physics` (`evaluate_decision_policy`) before recommending capital.
