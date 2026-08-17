# Phase 5 alternative promise scenarios

## Trigger and safety boundary

Alternative generation runs only when the originally requested production scenario is not
capacity-feasible. Existing jobs keep hard release, setup, resource-capacity, and due-date
constraints in every candidate. A candidate without a protected existing-job schedule is never
ranked.

If the requested schedule is capacity-feasible but its ML evidence is simulated or `LOW`
confidence, the response is `LOW_CONFIDENCE`; operational changes are not searched because changing
the schedule cannot repair weak prediction evidence.

Every candidate changes one lever at a time. Phase 5 does not search combinations such as overtime
plus a later deadline.

## Evaluated scenario families

### Later deadline

The generator advances the full-order due date one calendar day at a time and returns the earliest
protected feasible deadline. The default search window is 30 days and is configurable up to 90.

### Overtime

The generator tests integer weekday overtime levels above the requested level, stopping at the
smallest feasible level. The default alternative cap is two hours per weekday. Overtime follows the
Phase 4 extended-shift and non-preemption assumptions.

### Partial delivery

Configured fractions are tested in descending order; defaults are 75%, 50%, and 25%. Search stops
at the highest feasible fraction because every smaller fraction is dominated by the higher on-time
quantity under the ranking policy. The first portion becomes a hard commitment on the requested
date. The remainder is then scheduled at its earliest protected completion. Both delivery
quantities and timestamps are returned.

For a supplied processing duration, each part receives its proportional duration rounded upward.
For an ML duration, each part is predicted separately and scheduled using its own interval upper
bound. This avoids assuming linear duration scaling from the full order.

### Resource reassignment

Reassignment is evaluated only when `eligible_workcenters` is explicitly present in the request
and each candidate workcenter also appears in the uploaded production data. The request supplies
the product/resource capability assertion; the dataset proves the resource is real. No machine
capability is inferred from names, historical coincidence, or the product family. Each supplied
alternative workcenter receives its own ML duration when prediction is used.

## Ranking policy

Only feasible candidates with protected existing commitments receive a rank. Ranking is
lexicographic and deterministic:

1. protect every existing commitment;
2. maximize quantity completed by the original requested date;
3. minimize customer-relative tardiness for full completion;
4. minimize scheduled overtime;
5. minimize configured extra cost;
6. break exact ties by scenario type and stable scenario ID.

This makes an evidence-backed resource change with full on-time delivery rank above an overtime
scenario, and an on-time partial delivery rank above a completely late full delivery. The API
returns the same rules in `ranking_policy`.

Costs are never invented. They default to zero and can be supplied through:

- `overtime_cost_per_hour`;
- `partial_delivery_fixed_cost`;
- `resource_reassignment_fixed_cost`;
- `resource_reassignment_cost_by_workcenter` for evidence-backed resource-specific overrides.

The values share a caller-defined currency or cost unit.

## Decision states

- `SAFE_TO_PROMISE`: the original scenario is feasible and authorized.
- `PROMISE_WITH_CHANGES`: the original scenario is unsafe, but the top-ranked alternative is
  feasible and authorized.
- `DONT_PROMISE_THIS_DATE`: neither the original request nor any bounded alternative is feasible.
- `LOW_CONFIDENCE`: a capacity-feasible requested or recommended scenario relies on evidence that
  is not authorized for automatic commitment.

Each requested and alternative scenario contains its own plain-language reason. The response also
contains the selected recommendation, all evaluated candidates, skip reasons, affected jobs, and
scenario-generation runtime.

## Policy example

```json
{
  "scenario_policy": {
    "max_deadline_extension_days": 30,
    "max_overtime_hours_per_day": 2,
    "partial_delivery_fractions": [0.75, 0.5, 0.25],
    "overtime_cost_per_hour": 50,
    "partial_delivery_fixed_cost": 75,
    "resource_reassignment_fixed_cost": 25,
    "resource_reassignment_cost_by_workcenter": {"M2": 20, "M3": 35}
  }
}
```

## Limitations

- Scenario combinations are not evaluated.
- Partial delivery assumes the order can be split without minimum-lot or packaging constraints.
- A workcenter's presence in uploaded order history proves its identity, not a resource-specific
  calendar or capacity; the current engine still applies the configured uniform weekday capacity.
- Cost parameters are caller-supplied proxies; no ERP costing data exists in the repository.
- Search budgets are bounded and do not prove that no feasible scenario exists outside them.
- The simulated ML artifact cannot authorize a promise even when its scenario is capacity-feasible.
