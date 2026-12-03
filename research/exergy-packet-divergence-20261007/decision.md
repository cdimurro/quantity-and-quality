# Smallest decision definition after the divergence pass

**Definition only; not an experiment or a second architecture.** The four pinned intervals passed the authorized divergence/sign check. The single existing packet spec remains the accounting kernel. No meter/controller rescoring is repeated.

## Question and objective

**For one fixed heat-service interval, should an available heat stream be recovered into that service or rejected, when both actions must deliver the same heat and end in the same stored state?**

Rank feasible actions by **measured named electricity input at the common system boundary**, including backup electric heat, recovery pumps, fans and controls. Do not rank by destruction, recovered heat's exergy, or a hypothetical electricity credit. Fix non-electric inputs and co-products, or explicitly mark the actions incomparable for a broader total-resource claim.

The minimum comparison has exactly two actions and one interval:

| Action | Required behavior | Electricity counted |
|---|---|---|
| Reject | Reject the available stream; use the specified existing electric backup to deliver the fixed heat service | Backup input plus rejection/circulation/control input |
| Recover | Recover the feasible portion of the same stream; use the same backup for the unmet portion | Backup input plus recovery pumping/fans/control input |

This is conditional on a site actually having those two supported actions and that backup. The XAI4HEAT fixture does not establish such a plant configuration; no equipment is assumed to exist or be installed.

## Fix the service before evaluating actions

The comparison contract must fix the consumer-side delivered heat quantity/profile, supply/return requirements or permitted delivery-temperature profile, interval/deadline, initial thermal state, terminal energy and exergy storage, tolerances, and useful co-products. A smaller delivered quantity, colder service, missed deadline or depleted store is infeasible. Missing terminal-state evidence is unresolved and cannot enter the ranking.

For anchoring the thermodynamic source description, the existing L12 record supplies 76.4 kWh of primary-side thermal energy over a processed interval, primary supply/return of 78.30/38.32 °C, and ambient 1.68 °C. Its modelled thermal availability drop is 12.975984 kWh_ex. **That is a source description, not a measured consumer heat-service contract or a recovery opportunity.** Do not copy the primary quantity onto the secondary circuit or infer building comfort from it. Consumer service and the alleged recoverable/rejected stream must each have their own evidenced boundary.

## What the packet can change

A kWh-only screen can treat thermal quantities as interchangeable without expressing whether a stream can deliver the required temperature profile. The packet retains temperature/state, reference environment and the signed supply-to-return availability calculation. Those fields can change recovery admissibility or the required backup/lift calculation when two equal-energy streams have different temperature quality.

Exergy magnitude alone is insufficient for recovery feasibility. Check transfer temperature, exchanger approach, quantity, supported performance and storage. A positive X value is not a warranty that every consumer can use the heat. Conversely, a low-X stream may be appropriate for a low-temperature task. Electricity consumed by pumps or temperature lift remains an actual input, not a subtraction from the thermal packet.

The choice changes only when the same service/storage gates admit both actions and the complete named-electricity account selects a different action than the existing energy-only decision. The winning measured electricity difference must exceed its uncertainty before a resource-gain statement is considered. A change in candidate ordering alone is not a saving.

## Evidence missing from the current four rows

- Consumer-side heat quantity/profile and acceptance requirements; secondary temperatures alone do not supply these.
- A separately identified stream that is genuinely available for recovery or rejection, with quantity and transfer-boundary delivery temperature.
- Actual supported recovery/rejection/backup configurations and their electrical inputs, including auxiliaries.
- Matched initial/terminal storage and any relevant co-products.
- Outcomes for both actions at that common service, plus instrument/model uncertainty and attribution.

Passing a factor calculation does not supply the missing matched counterfactual-action account. This decision is therefore **defined but not runnable from the fixture alone**. No action comparison, nominal saving, customer claim or product verdict is reported.

## Stop

Stop after this definition. Do not acquire or collect a thermal campaign, add sensors, actuate equipment, train a world model, issue a Phase A verdict, make savings/transfer claims or write another architecture. The computation-controller path stays closed until rejected-heat quantity, actual transfer-boundary temperature and storage endpoints exist. The packet's practical decision utility remains open despite the successful energy/exergy divergence sanity check.
