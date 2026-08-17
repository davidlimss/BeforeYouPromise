const STATUS = Object.freeze({
  SAFE: "SAFE_TO_PROMISE",
  CHANGES: "PROMISE_WITH_CHANGES",
  DONT: "DONT_PROMISE_THIS_DATE",
  LOW: "LOW_CONFIDENCE",
});

const STATUS_PRESENTATION = Object.freeze({
  [STATUS.SAFE]: {
    theme: "decision-safe",
    icon: "check_circle",
    headline: "This order is safe to promise.",
    tag: "SAFE TO PROMISE",
  },
  [STATUS.CHANGES]: {
    theme: "decision-changes",
    icon: "warning",
    headline: "You can take this order — but not exactly as requested.",
    tag: "RECOMMENDED",
  },
  [STATUS.DONT]: {
    theme: "decision-danger",
    icon: "cancel",
    headline: "Don't promise this date.",
    tag: "HOLD THIS PROMISE",
  },
  [STATUS.LOW]: {
    theme: "decision-confidence",
    icon: "person_alert",
    headline: "Review this result before making a promise.",
    tag: "MANUAL REVIEW NEEDED",
  },
});

const SCENARIO_TITLES = Object.freeze({
  PARTIAL_DELIVERY: "Split the delivery",
  OVERTIME: "Use planned overtime",
  LATER_DEADLINE: "Offer a later delivery date",
  RESOURCE_REASSIGNMENT: "Move to another approved workcenter",
});

export { STATUS };

export function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

export function formatNumber(value) {
  const number = Number(value);
  if (!Number.isFinite(number)) return "—";
  return new Intl.NumberFormat("en-US", { maximumFractionDigits: 2 }).format(number);
}

export function formatDate(value, includeWeekday = true) {
  if (!value) return "Not available";
  const dateOnly = String(value).slice(0, 10);
  const parsed = new Date(`${dateOnly}T00:00:00`);
  if (Number.isNaN(parsed.getTime())) return "Not available";
  return new Intl.DateTimeFormat("en-US", {
    ...(includeWeekday ? { weekday: "long" } : {}),
    month: "short",
    day: "numeric",
    year: "numeric",
  }).format(parsed);
}

export function formatDateTime(value) {
  if (!value) return "Not available";
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return "Not available";
  return new Intl.DateTimeFormat("en-US", {
    month: "short",
    day: "numeric",
    year: "numeric",
    hour: "numeric",
    minute: "2-digit",
  }).format(parsed);
}

export function formatElapsed(milliseconds) {
  const number = Number(milliseconds);
  if (!Number.isFinite(number)) return "Not available";
  if (number < 1000) return `${Math.round(number)} ms`;
  return `${(number / 1000).toFixed(2)} seconds`;
}

export function confidenceText(label) {
  const normalized = String(label ?? "").toUpperCase();
  if (normalized === "HIGH") return "High confidence";
  if (normalized === "MEDIUM") return "Moderate confidence";
  if (normalized === "LOW") return "Low confidence";
  return "Supplied production time";
}

export function scenarioTitle(type) {
  return SCENARIO_TITLES[type] ?? "Alternative production plan";
}

export function scenarioReason(scenario, request) {
  if (!scenario) return "No production change is recommended.";
  switch (scenario.scenario_type) {
    case "PARTIAL_DELIVERY":
      return `Deliver ${formatNumber(scenario.first_delivery_quantity)} units first, then complete the remaining ${formatNumber(scenario.remaining_quantity)} units.`;
    case "OVERTIME":
      return `Add ${formatNumber(scenario.overtime_hours)} hours of planned overtime across the protected production schedule.`;
    case "LATER_DEADLINE":
      return `Offer ${formatDate(scenario.due_date)} as the full-delivery date.`;
    case "RESOURCE_REASSIGNMENT":
      return `Produce the order on ${scenario.assigned_workcenter || "another approved workcenter"} while keeping current commitments protected.`;
    default:
      return `Use the highest-ranked protected option for ${formatNumber(request?.quantity)} units.`;
  }
}

export function decisionViewModel(response, request) {
  const status = STATUS_PRESENTATION[response?.status]
    ? response.status
    : STATUS.DONT;
  const base = STATUS_PRESENTATION[status];
  const affectedCount = response?.requested_scenario?.affected_jobs?.length ?? 0;
  const requestedDate = formatDate(request?.requested_due_date);
  let subtitle;

  if (status === STATUS.SAFE) {
    subtitle = `All ${formatNumber(request?.quantity)} units can be completed by ${requestedDate} without moving an existing due date.`;
  } else if (status === STATUS.CHANGES) {
    subtitle = affectedCount
      ? `The requested date conflicts with ${affectedCount} current ${affectedCount === 1 ? "commitment" : "commitments"}. The recommended change protects them.`
      : "The requested date is not safe. The recommended change protects current commitments.";
  } else if (status === STATUS.LOW) {
    subtitle = "The production plan is available, but its time estimate needs a person to review it before you commit to the customer.";
  } else {
    subtitle = `The ${requestedDate} request and the bounded alternatives could not be scheduled without risking current commitments.`;
  }

  return {
    ...base,
    status,
    subtitle,
    presentation: primaryScenarioView(response, request),
    canUseRecommendation:
      status === STATUS.SAFE || status === STATUS.CHANGES,
  };
}

export function primaryScenarioView(response, request) {
  const status = response?.status;
  const recommended = response?.recommended_scenario;
  const requested = response?.requested_scenario ?? {};

  if (recommended) {
    return scenarioPresentation(recommended, request);
  }

  if (status === STATUS.SAFE) {
    return {
      title: "Promise as requested",
      reason: "The order fits without changing a current customer commitment.",
      metrics: [
        {
          label: "Order quantity",
          value: formatNumber(request?.quantity),
          suffix: "units",
          caption: `Customer date: ${formatDate(request?.requested_due_date)}`,
        },
        {
          label: "Expected completion",
          value: formatDate(requested.completion_time, false),
          suffix: "",
          caption: "Current due dates stay protected",
        },
      ],
    };
  }

  if (status === STATUS.LOW) {
    const prediction = requested.duration_predictions?.[0];
    return {
      title: "Confirm the production-time estimate",
      reason: "A planner should review the estimate and current schedule before anyone confirms the order.",
      metrics: [
        {
          label: "Requested quantity",
          value: formatNumber(request?.quantity),
          suffix: "units",
          caption: `Requested for ${formatDate(request?.requested_due_date)}`,
        },
        {
          label: "Estimate confidence",
          value: confidenceText(prediction?.confidence_label),
          suffix: "",
          caption: requested.feasible
            ? "The schedule fits, subject to review"
            : "Do not promise until reviewed",
        },
      ],
    };
  }

  return {
    title: "Hold this customer promise",
    reason: "Ask the customer for different terms or update the production plan before checking again.",
    metrics: [
      {
        label: "Requested quantity",
        value: formatNumber(request?.quantity),
        suffix: "units",
        caption: `Requested for ${formatDate(request?.requested_due_date)}`,
      },
      {
        label: "Earliest protected completion",
        value: formatDate(requested.completion_time, false),
        suffix: "",
        caption: requested.tardiness_hours
          ? `${formatNumber(requested.tardiness_hours)} production hours after the requested window`
          : "No protected completion was found",
      },
    ],
  };
}

export function scenarioPresentation(scenario, request) {
  const common = {
    title: scenarioTitle(scenario.scenario_type),
    reason: scenarioReason(scenario, request),
  };

  if (scenario.scenario_type === "PARTIAL_DELIVERY") {
    return {
      ...common,
      connector: "add",
      metrics: [
        {
          label: "Part 1",
          value: formatNumber(scenario.first_delivery_quantity),
          suffix: "units",
          caption: formatDate(scenario.first_delivery_time),
        },
        {
          label: "Part 2",
          value: formatNumber(scenario.remaining_quantity),
          suffix: "units",
          caption: formatDate(scenario.remaining_completion_time),
        },
      ],
    };
  }

  if (scenario.scenario_type === "OVERTIME") {
    return {
      ...common,
      metrics: [
        {
          label: "Full order",
          value: formatNumber(scenario.total_quantity),
          suffix: "units",
          caption: `Complete by ${formatDate(scenario.completion_time)}`,
        },
        {
          label: "Planned overtime",
          value: formatNumber(scenario.overtime_hours),
          suffix: "hours",
          caption: scenario.extra_cost
            ? `Added cost: ${formatNumber(scenario.extra_cost)} cost units`
            : "No overtime cost was supplied",
        },
      ],
    };
  }

  if (scenario.scenario_type === "LATER_DEADLINE") {
    return {
      ...common,
      connector: "arrow_forward",
      metrics: [
        {
          label: "Requested date",
          value: formatDate(request?.requested_due_date, false),
          suffix: "",
          caption: "Not safe for the full order",
        },
        {
          label: "Recommended date",
          value: formatDate(scenario.due_date, false),
          suffix: "",
          caption: "Full order with commitments protected",
        },
      ],
    };
  }

  if (scenario.scenario_type === "RESOURCE_REASSIGNMENT") {
    return {
      ...common,
      connector: "arrow_forward",
      metrics: [
        {
          label: "Requested workcenter",
          value: request?.workcenter || "Not selected",
          suffix: "",
          caption: "Original production request",
        },
        {
          label: "Approved workcenter",
          value: scenario.assigned_workcenter || "Alternative resource",
          suffix: "",
          caption: `Complete by ${formatDate(scenario.completion_time)}`,
        },
      ],
    };
  }

  return {
    ...common,
    metrics: [
      {
        label: "Full order",
        value: formatNumber(scenario.total_quantity),
        suffix: "units",
        caption: formatDate(scenario.completion_time),
      },
    ],
  };
}

export function feasibleAlternatives(response) {
  const recommendedId = response?.recommended_scenario?.scenario_id;
  return (response?.evaluated_scenarios ?? [])
    .filter(
      (scenario) =>
        scenario.feasible &&
        scenario.existing_commitments_safe &&
        scenario.rank &&
        scenario.scenario_id !== recommendedId,
    )
    .sort((left, right) => left.rank - right.rank);
}

export function alternativeView(scenario, request) {
  return {
    id: scenario.scenario_id,
    rank: scenario.rank,
    type: scenario.scenario_type,
    title: scenarioTitle(scenario.scenario_type),
    reason: scenarioReason(scenario, request),
    chips: [
      `${Math.round((scenario.on_time_quantity_ratio ?? 0) * 100)}% by requested date`,
      `${formatNumber(scenario.customer_tardiness_hours)} tardy hours`,
      `${formatNumber(scenario.overtime_hours)} overtime hours`,
      `${formatNumber(scenario.extra_cost)} added cost`,
    ],
  };
}
