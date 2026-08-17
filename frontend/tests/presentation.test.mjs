import test from "node:test";
import assert from "node:assert/strict";

import {
  STATUS,
  decisionViewModel,
  escapeHtml,
  feasibleAlternatives,
  scenarioPresentation,
} from "../js/presentation.js";

const request = {
  quantity: 500,
  requested_due_date: "2026-08-21",
  workcenter: "M1",
};

function response(status, overrides = {}) {
  return {
    status,
    requested_scenario: {
      feasible: status === STATUS.SAFE,
      existing_commitments_safe: true,
      affected_jobs: ["ORDER-1"],
      duration_predictions: [],
      ...overrides.requested_scenario,
    },
    recommended_scenario: overrides.recommended_scenario ?? null,
    evaluated_scenarios: overrides.evaluated_scenarios ?? [],
  };
}

test("safe decision is presented as the original customer promise", () => {
  const view = decisionViewModel(
    response(STATUS.SAFE, {
      requested_scenario: { completion_time: "2026-08-20T16:00:00" },
    }),
    request,
  );

  assert.equal(view.theme, "decision-safe");
  assert.equal(view.headline, "This order is safe to promise.");
  assert.equal(view.presentation.title, "Promise as requested");
  assert.equal(view.canUseRecommendation, true);
});

test("promise-with-changes uses the recommended partial delivery", () => {
  const recommended = {
    scenario_id: "partial-delivery-0.7",
    scenario_type: "PARTIAL_DELIVERY",
    first_delivery_quantity: 350,
    first_delivery_time: "2026-08-21T16:00:00",
    remaining_quantity: 150,
    remaining_completion_time: "2026-08-24T12:00:00",
  };
  const view = decisionViewModel(
    response(STATUS.CHANGES, { recommended_scenario: recommended }),
    request,
  );

  assert.equal(view.theme, "decision-changes");
  assert.equal(view.presentation.title, "Split the delivery");
  assert.equal(view.presentation.metrics[0].value, "350");
  assert.equal(view.presentation.metrics[1].value, "150");
});

test("do-not-promise and low-confidence states never expose an approval action", () => {
  const blocked = decisionViewModel(response(STATUS.DONT), request);
  const low = decisionViewModel(
    response(STATUS.LOW, {
      requested_scenario: {
        feasible: true,
        duration_predictions: [{ confidence_label: "LOW" }],
      },
    }),
    request,
  );

  assert.equal(blocked.canUseRecommendation, false);
  assert.equal(blocked.headline, "Don't promise this date.");
  assert.equal(low.canUseRecommendation, false);
  assert.equal(low.presentation.metrics[1].value, "Low confidence");
});

test("alternatives exclude the recommendation and remain rank ordered", () => {
  const scenarios = [
    {
      scenario_id: "later",
      rank: 3,
      feasible: true,
      existing_commitments_safe: true,
    },
    {
      scenario_id: "recommended",
      rank: 1,
      feasible: true,
      existing_commitments_safe: true,
    },
    {
      scenario_id: "overtime",
      rank: 2,
      feasible: true,
      existing_commitments_safe: true,
    },
    {
      scenario_id: "failed",
      rank: null,
      feasible: false,
      existing_commitments_safe: true,
    },
  ];
  const result = feasibleAlternatives({
    recommended_scenario: { scenario_id: "recommended" },
    evaluated_scenarios: scenarios,
  });

  assert.deepEqual(
    result.map((scenario) => scenario.scenario_id),
    ["overtime", "later"],
  );
});

test("scenario metrics and API-controlled text are safe for HTML rendering", () => {
  const scenario = scenarioPresentation(
    {
      scenario_type: "RESOURCE_REASSIGNMENT",
      assigned_workcenter: "M2",
      completion_time: "2026-08-21T16:00:00",
    },
    request,
  );

  assert.equal(scenario.title, "Move to another approved workcenter");
  assert.equal(escapeHtml('<script>alert("x")</script>'), "&lt;script&gt;alert(&quot;x&quot;)&lt;/script&gt;");
});
