import { analyzeOrder, uploadProductionData, UserFacingError } from "./api.js";
import {
  STATUS,
  alternativeView,
  confidenceText,
  decisionViewModel,
  escapeHtml,
  feasibleAlternatives,
  formatDate,
  formatDateTime,
  formatElapsed,
  formatNumber,
} from "./presentation.js";

const STORAGE_KEY = "before-you-promise.production-summary.v1";
const ACCEPTED_EXTENSIONS = new Set(["csv", "xlsx"]);
const app = document.querySelector("#app");
const liveRegion = document.querySelector("#live-region");

const state = {
  screen: "overview",
  dataset: loadDatasetSummary(),
  uploadPending: false,
  uploadError: null,
  analysisPending: false,
  formErrors: {},
  formMessage: "",
  formDraft: null,
  analysis: null,
  lastRequest: null,
};

render();

function render() {
  if (state.screen === "request") {
    renderRequest();
  } else if (state.screen === "result") {
    renderResult();
  } else {
    renderOverview();
  }
}

function renderHeader({ showSearch = false } = {}) {
  return `
    <header class="topbar">
      <button class="brand" type="button" data-action="go-home" aria-label="BeforeYouPromise home">
        BeforeYouPromise
      </button>
      <div class="header-actions">
        ${
          showSearch
            ? `<label class="header-search">
                <span class="material-symbols-outlined" aria-hidden="true">search</span>
                <span class="sr-only">Search</span>
                <input type="search" placeholder="Search..." disabled title="Search will be available in a future release" />
              </label>`
            : ""
        }
        <button class="icon-button" type="button" aria-label="Notifications" disabled>
          <span class="material-symbols-outlined" aria-hidden="true">notifications</span>
        </button>
        <button class="icon-button" type="button" aria-label="Help" data-action="show-help">
          <span class="material-symbols-outlined" aria-hidden="true">help_outline</span>
        </button>
        <span class="avatar" role="img" aria-label="Planner profile">
          <span class="material-symbols-outlined" aria-hidden="true">person</span>
        </span>
      </div>
    </header>
  `;
}

function renderOverview() {
  const hasDataset = Boolean(state.dataset);
  const greeting = greetingForNow();
  const primaryLabel = hasDataset ? "Check New Order" : "Upload Production Spreadsheet";
  const primaryIcon = hasDataset ? "add_circle" : "upload_file";

  app.innerHTML = `
    <div class="app-shell">
      ${renderHeader({ showSearch: true })}
      <main class="overview-main" id="main-content" tabindex="-1">
        <div class="overview-content">
          <h1 class="overview-title">${greeting}. Ready to check a new commitment?</h1>
          <button class="primary-pill" type="button" data-action="primary-overview" ${state.uploadPending ? "disabled" : ""}>
            ${
              state.uploadPending
                ? `<span class="spinner" aria-hidden="true"></span><span>Reviewing spreadsheet...</span>`
                : `<span class="material-symbols-outlined" aria-hidden="true">${primaryIcon}</span><span>${primaryLabel}</span>`
            }
          </button>
          <section class="production-card" aria-labelledby="production-card-title">
            <div class="production-card__header">
              <span class="material-symbols-outlined" aria-hidden="true">analytics</span>
              <h2 id="production-card-title">Current Production Data</h2>
            </div>
            ${renderProductionCardBody()}
            <div class="production-card__footer">
              <button class="text-button" type="button" data-action="choose-file" ${state.uploadPending ? "disabled" : ""}>
                <span>${hasDataset ? "Update Source File" : "Upload Source File"}</span>
                <span class="material-symbols-outlined" aria-hidden="true">arrow_forward</span>
              </button>
            </div>
          </section>
          ${renderUploadError()}
          <input class="sr-only" id="production-file" type="file" accept=".csv,.xlsx" />
        </div>
        <p class="page-note">
          <span class="material-symbols-outlined" aria-hidden="true">info</span>
          <span>Your existing workflow stays the same. BeforeYouPromise adds a decision layer on top of your operational data.</span>
        </p>
      </main>
      ${renderToast()}
    </div>
  `;

  bindCommonActions();
  document.querySelector('[data-action="primary-overview"]')?.addEventListener("click", () => {
    if (state.dataset) {
      state.screen = "request";
      state.formErrors = {};
      state.formMessage = "";
      render();
      focusMainHeading();
    } else {
      document.querySelector("#production-file")?.click();
    }
  });
  document.querySelector('[data-action="choose-file"]')?.addEventListener("click", () => {
    document.querySelector("#production-file")?.click();
  });
  document.querySelector("#production-file")?.addEventListener("change", handleFileSelection);
}

function renderProductionCardBody() {
  if (state.uploadPending) {
    return `
      <div class="upload-state" role="status">
        <span class="spinner" aria-hidden="true"></span>
        <span>Checking columns and production records...</span>
      </div>
    `;
  }
  if (!state.dataset) {
    return `
      <div class="upload-state">
        <span class="material-symbols-outlined" aria-hidden="true">table_view</span>
        <span>Upload a CSV or XLSX file to review current production.</span>
      </div>
    `;
  }
  const summary = state.dataset;
  const workcenterCount = summary.workcenters?.length ?? 0;
  return `
    <div class="production-card__body">
      <div class="production-stat">
        <span class="production-stat__label">Last Updated</span>
        <span class="production-stat__value" title="${escapeHtml(summary.filename)}">${formatUploadTime(summary.uploadedAt)}</span>
      </div>
      <span class="production-divider" aria-hidden="true"></span>
      <div class="production-stat">
        <span class="production-stat__label">Active Orders</span>
        <span class="production-stat__value">${formatNumber(summary.active_order_count)}</span>
      </div>
    </div>
    <p class="production-card__summary">
      ${escapeHtml(summary.filename)} · ${formatNumber(summary.row_count)} rows · ${formatNumber(workcenterCount)} ${workcenterCount === 1 ? "workcenter" : "workcenters"}
    </p>
  `;
}

function renderUploadError() {
  if (!state.uploadError) return "";
  const details = state.uploadError.details ?? [];
  return `
    <div class="upload-error" role="alert">
      <p><strong>${escapeHtml(state.uploadError.message)}</strong></p>
      ${details.length ? `<ul>${details.map((detail) => `<li>${escapeHtml(detail)}</li>`).join("")}</ul>` : ""}
    </div>
  `;
}

async function handleFileSelection(event) {
  const file = event.target.files?.[0];
  if (!file) return;
  const extension = file.name.split(".").at(-1)?.toLowerCase();
  if (!ACCEPTED_EXTENSIONS.has(extension)) {
    state.uploadError = {
      message: "Choose a CSV or XLSX production spreadsheet.",
      details: [],
    };
    render();
    announce("Choose a CSV or XLSX production spreadsheet.");
    return;
  }

  state.uploadPending = true;
  state.uploadError = null;
  render();
  announce("Uploading and checking the production spreadsheet.");

  try {
    const result = await uploadProductionData(file);
    state.dataset = { ...result, uploadedAt: new Date().toISOString() };
    state.formDraft = null;
    state.analysis = null;
    state.lastRequest = null;
    saveDatasetSummary(state.dataset);
    state.uploadPending = false;
    render();
    announce(`${result.active_order_count} active production orders are ready to review.`);
  } catch (error) {
    state.uploadPending = false;
    state.uploadError = userErrorView(error);
    render();
    announce(state.uploadError.message);
  }
}

function renderRequest() {
  if (!state.dataset) {
    state.screen = "overview";
    render();
    return;
  }
  const draft = ensureFormDraft();
  const productOptions = optionsHtml(state.dataset.product_families, draft.product_family);
  const workcenterOptions = optionsHtml(state.dataset.workcenters, draft.workcenter);
  const hasAdvancedError = [
    "order_id",
    "priority",
    "workcenter",
    "eligible_workcenters",
  ].some((field) => state.formErrors[field]);

  app.innerHTML = `
    <div class="app-shell">
      ${renderHeader()}
      <main class="request-main" id="main-content" tabindex="-1">
        <div class="request-container">
          <header class="page-heading">
            <h1>Can you safely promise this order?</h1>
            <p>Enter the customer request. We'll check it against your current production commitments.</p>
          </header>
          <section class="request-card" aria-label="Incoming customer order">
            <form id="order-form" class="form-stack" novalidate>
              ${renderFormMessage()}
              <div class="form-grid">
                ${renderSelectField({
                  name: "product_family",
                  label: "Product / Job Type",
                  options: productOptions,
                  required: true,
                  disabled: state.analysisPending,
                })}
                ${renderInputField({
                  name: "quantity",
                  label: "Quantity",
                  type: "number",
                  value: draft.quantity,
                  min: "0.01",
                  step: "any",
                  inputmode: "decimal",
                  required: true,
                  disabled: state.analysisPending,
                })}
                ${renderInputField({
                  name: "requested_due_date",
                  label: "Customer Requested Date",
                  type: "date",
                  value: draft.requested_due_date,
                  min: localDateString(new Date()),
                  required: true,
                  disabled: state.analysisPending,
                  full: true,
                })}
              </div>
              <details class="advanced-details" id="advanced-details" ${hasAdvancedError || draft.advancedOpen ? "open" : ""}>
                <summary>
                  <span>More details</span>
                  <span class="material-symbols-outlined details-chevron" aria-hidden="true">expand_more</span>
                </summary>
                <div class="advanced-content">
                  ${renderSelectField({
                    name: "priority",
                    label: "Priority Level",
                    options: `
                      <option value="1" ${String(draft.priority) === "1" ? "selected" : ""}>Standard</option>
                      <option value="2" ${String(draft.priority) === "2" ? "selected" : ""}>High</option>
                      <option value="3" ${String(draft.priority) === "3" ? "selected" : ""}>Critical</option>
                    `,
                    disabled: state.analysisPending,
                  })}
                  ${renderSelectField({
                    name: "workcenter",
                    label: "Preferred Workcenter",
                    options: workcenterOptions,
                    required: true,
                    disabled: state.analysisPending,
                    full: true,
                  })}
                  <fieldset class="form-field form-field--full" id="eligible-fieldset">
                    <legend class="field-label">Other Approved Workcenters</legend>
                    <p class="field-hint">Select only workcenters that are genuinely approved for this product.</p>
                    <div class="eligible-list" id="eligible-options">
                      ${eligibleOptionsHtml(draft.workcenter, draft.eligible_workcenters)}
                    </div>
                    ${fieldErrorHtml("eligible_workcenters")}
                  </fieldset>
                  ${renderInputField({
                    name: "order_id",
                    label: "Customer Order Reference",
                    type: "text",
                    value: draft.order_id,
                    disabled: state.analysisPending,
                    hint: "Optional internal or customer reference.",
                    full: true,
                  })}
                </div>
              </details>
              <div class="form-actions">
                <button class="check-button" type="submit" ${state.analysisPending ? "disabled" : ""}>
                  ${
                    state.analysisPending
                      ? `<span class="spinner" aria-hidden="true"></span><span>Checking production...</span>`
                      : `<span class="material-symbols-outlined" aria-hidden="true">bolt</span><span>CHECK BEFORE PROMISING</span>`
                  }
                </button>
                <p class="check-helper">We'll evaluate production time, available capacity, existing commitments, and feasible alternatives.</p>
              </div>
            </form>
          </section>
        </div>
      </main>
      ${renderToast()}
    </div>
  `;

  bindCommonActions();
  const form = document.querySelector("#order-form");
  form?.addEventListener("submit", handleOrderSubmit);
  document.querySelector("#workcenter")?.addEventListener("change", (event) => {
    const checked = new Set(
      [...document.querySelectorAll('input[name="eligible_workcenters"]:checked')].map(
        (input) => input.value,
      ),
    );
    document.querySelector("#eligible-options").innerHTML = eligibleOptionsHtml(
      event.target.value,
      [...checked].filter((value) => value !== event.target.value),
    );
  });
}

function renderInputField({
  name,
  label,
  type,
  value = "",
  min,
  step,
  inputmode,
  required = false,
  disabled = false,
  hint = "",
  full = false,
}) {
  const error = state.formErrors[name];
  const describedBy = [hint ? `${name}-hint` : "", error ? `${name}-error` : ""]
    .filter(Boolean)
    .join(" ");
  return `
    <div class="form-field ${full ? "form-field--full" : ""}">
      <label class="field-label" for="${name}">${label}${required ? "" : ""}</label>
      <input
        class="field-control"
        id="${name}"
        name="${name}"
        type="${type}"
        value="${escapeHtml(value)}"
        ${min ? `min="${min}"` : ""}
        ${step ? `step="${step}"` : ""}
        ${inputmode ? `inputmode="${inputmode}"` : ""}
        ${required ? "required" : ""}
        ${disabled ? "disabled" : ""}
        ${error ? 'aria-invalid="true"' : ""}
        ${describedBy ? `aria-describedby="${describedBy}"` : ""}
      />
      ${hint ? `<p class="field-hint" id="${name}-hint">${escapeHtml(hint)}</p>` : ""}
      ${fieldErrorHtml(name)}
    </div>
  `;
}

function renderSelectField({ name, label, options, required = false, disabled = false, full = false }) {
  const error = state.formErrors[name];
  return `
    <div class="form-field ${full ? "form-field--full" : ""}">
      <label class="field-label" for="${name}">${label}</label>
      <select
        class="field-control"
        id="${name}"
        name="${name}"
        ${required ? "required" : ""}
        ${disabled ? "disabled" : ""}
        ${error ? 'aria-invalid="true" aria-describedby="' + name + '-error"' : ""}
      >${options}</select>
      ${fieldErrorHtml(name)}
    </div>
  `;
}

function renderFormMessage() {
  if (!state.formMessage && !Object.keys(state.formErrors).length) return "";
  const message = state.formMessage || "Check the highlighted order details.";
  return `
    <div class="form-error-summary" role="alert">
      <p><strong>${escapeHtml(message)}</strong></p>
    </div>
  `;
}

function fieldErrorHtml(name) {
  const message = state.formErrors[name];
  return `<p class="field-error" id="${name}-error">${message ? escapeHtml(message) : ""}</p>`;
}

function optionsHtml(values, selected) {
  return (values ?? [])
    .map(
      (value) =>
        `<option value="${escapeHtml(value)}" ${value === selected ? "selected" : ""}>${escapeHtml(value)}</option>`,
    )
    .join("");
}

function eligibleOptionsHtml(primary, selected = []) {
  const selectedSet = new Set(selected ?? []);
  const alternatives = (state.dataset?.workcenters ?? []).filter(
    (workcenter) => workcenter !== primary,
  );
  if (!alternatives.length) {
    return `<span class="field-hint">No other workcenters appear in the uploaded production data.</span>`;
  }
  return alternatives
    .map(
      (workcenter) => `
        <label class="checkbox-label">
          <input
            type="checkbox"
            name="eligible_workcenters"
            value="${escapeHtml(workcenter)}"
            ${selectedSet.has(workcenter) ? "checked" : ""}
            ${state.analysisPending ? "disabled" : ""}
          />
          <span>${escapeHtml(workcenter)}</span>
        </label>
      `,
    )
    .join("");
}

async function handleOrderSubmit(event) {
  event.preventDefault();
  const form = event.currentTarget;
  const draft = readOrderForm(form);
  const errors = validateOrderDraft(draft);
  state.formDraft = draft;
  state.formErrors = errors;
  state.formMessage = Object.keys(errors).length ? "Check the highlighted order details." : "";
  if (Object.keys(errors).length) {
    render();
    focusFirstInvalid();
    announce(state.formMessage);
    return;
  }

  state.analysisPending = true;
  state.formErrors = {};
  state.formMessage = "";
  render();
  announce("Checking the order against current production commitments.");

  const payload = orderPayload(draft);
  try {
    const response = await analyzeOrder(payload);
    state.analysisPending = false;
    state.analysis = response;
    state.lastRequest = payload;
    state.screen = "result";
    render();
    focusMainHeading();
    announce(decisionViewModel(response, payload).headline);
  } catch (error) {
    state.analysisPending = false;
    if (error instanceof UserFacingError && error.code === "DATASET_NOT_LOADED") {
      clearDatasetSummary();
      state.dataset = null;
      state.uploadError = userErrorView(error);
      state.screen = "overview";
      render();
      announce(error.message);
      return;
    }
    const view = userErrorView(error);
    state.formErrors = error instanceof UserFacingError ? error.fieldErrors : {};
    state.formMessage = view.message;
    render();
    if (Object.keys(state.formErrors).length) focusFirstInvalid();
    announce(view.message);
  }
}

function readOrderForm(form) {
  const data = new FormData(form);
  return {
    product_family: String(data.get("product_family") ?? "").trim(),
    quantity: String(data.get("quantity") ?? "").trim(),
    requested_due_date: String(data.get("requested_due_date") ?? "").trim(),
    priority: String(data.get("priority") ?? "1"),
    workcenter: String(data.get("workcenter") ?? "").trim(),
    eligible_workcenters: data.getAll("eligible_workcenters").map(String),
    order_id: String(data.get("order_id") ?? "").trim(),
    advancedOpen: Boolean(document.querySelector("#advanced-details")?.open),
  };
}

function validateOrderDraft(draft) {
  const errors = {};
  if (!draft.product_family) errors.product_family = "Choose a product or job type.";
  if (!Number.isFinite(Number(draft.quantity)) || Number(draft.quantity) <= 0) {
    errors.quantity = "Enter a quantity greater than zero.";
  }
  if (!draft.requested_due_date) {
    errors.requested_due_date = "Choose the customer's requested date.";
  } else if (draft.requested_due_date < localDateString(new Date())) {
    errors.requested_due_date = "Choose today or a future date.";
  }
  if (!draft.workcenter) errors.workcenter = "Choose the preferred workcenter.";
  return errors;
}

function orderPayload(draft) {
  const payload = {
    dataset_id: state.dataset.dataset_id,
    product_family: draft.product_family,
    quantity: Number(draft.quantity),
    requested_due_date: draft.requested_due_date,
    workcenter: draft.workcenter,
    eligible_workcenters: draft.eligible_workcenters,
    priority: Number(draft.priority),
  };
  if (draft.order_id) payload.order_id = draft.order_id;
  return payload;
}

function renderResult() {
  if (!state.analysis || !state.lastRequest) {
    state.screen = state.dataset ? "request" : "overview";
    render();
    return;
  }
  const response = state.analysis;
  const request = state.lastRequest;
  const view = decisionViewModel(response, request);
  const alternatives = feasibleAlternatives(response).map((scenario) =>
    alternativeView(scenario, request),
  );
  const metrics = view.presentation.metrics ?? [];

  app.innerHTML = `
    <div class="app-shell ${view.theme}">
      ${renderHeader()}
      <main class="result-main" id="main-content" tabindex="-1">
        <div class="result-container">
          <header class="decision-heading">
            <div class="decision-title-row">
              <span class="material-symbols-outlined" aria-hidden="true">${view.icon}</span>
              <h1>${escapeHtml(view.headline)}</h1>
            </div>
            <p>${escapeHtml(view.subtitle)}</p>
          </header>
          <section class="recommendation-card" aria-labelledby="recommendation-title">
            <div class="recommendation-card__main">
              <div class="recommended-tag">
                <span class="material-symbols-outlined" aria-hidden="true">${view.status === STATUS.SAFE ? "verified" : "star"}</span>
                <span>${escapeHtml(view.tag)}</span>
              </div>
              <h2 class="recommendation-title" id="recommendation-title">${escapeHtml(view.presentation.title)}</h2>
              <p class="recommendation-reason">${escapeHtml(view.presentation.reason)}</p>
              ${renderConfidenceCallout(view.status)}
              <div class="metric-grid ${metrics.length === 1 ? "metric-grid--single" : ""}">
                ${metrics.map(renderMetric).join("")}
                ${view.presentation.connector ? `<span class="material-symbols-outlined metric-connector" aria-hidden="true">${view.presentation.connector}</span>` : ""}
              </div>
            </div>
            <div class="recommendation-card__actions">
              <div class="result-actions">
                ${renderPrimaryResultAction(view)}
                ${
                  alternatives.length
                    ? `<button class="secondary-button" type="button" data-action="toggle-alternatives" aria-expanded="false" aria-controls="alternatives-panel">Compare Other Options</button>`
                    : ""
                }
                ${
                  view.status === STATUS.DONT || view.status === STATUS.LOW
                    ? `<button class="secondary-button" type="button" data-action="edit-order">Review Order Details</button>`
                    : ""
                }
              </div>
              <div class="selection-note" id="selection-note" role="status" hidden>
                <span class="material-symbols-outlined" aria-hidden="true">check_circle</span>
                <p>This option is noted in this browser. Confirm it in your production system before contacting the customer.</p>
              </div>
              ${renderTechnicalDetails(response, request)}
            </div>
          </section>
          ${renderAlternatives(alternatives)}
          <div class="result-footer-actions">
            <button class="text-button" type="button" data-action="new-check">
              <span class="material-symbols-outlined" aria-hidden="true">add_circle</span>
              <span>Check another order</span>
            </button>
          </div>
        </div>
      </main>
      ${renderToast()}
    </div>
  `;

  bindCommonActions();
  bindResultActions();
}

function renderMetric(metric) {
  return `
    <div class="metric-card">
      <div class="metric-label">${escapeHtml(metric.label)}</div>
      <div class="metric-value">${escapeHtml(metric.value)}${metric.suffix ? ` <span>${escapeHtml(metric.suffix)}</span>` : ""}</div>
      <div class="metric-caption">${escapeHtml(metric.caption)}</div>
    </div>
  `;
}

function renderConfidenceCallout(status) {
  if (status !== STATUS.LOW) return "";
  return `
    <div class="confidence-callout" role="note">
      <span class="material-symbols-outlined" aria-hidden="true">person_alert</span>
      <p><strong>Do not confirm this order automatically.</strong> A planner needs to verify the production-time estimate and schedule first.</p>
    </div>
  `;
}

function renderPrimaryResultAction(view) {
  if (!view.canUseRecommendation) return "";
  const label = view.status === STATUS.SAFE ? "Use This Promise" : "Use This Recommendation";
  return `<button class="primary-button" type="button" data-action="accept-result">${label}</button>`;
}

function renderAlternatives(alternatives) {
  if (!alternatives.length) return "";
  return `
    <section class="alternatives-panel" id="alternatives-panel" aria-labelledby="alternatives-title" hidden>
      <div class="alternatives-panel__heading">
        <div>
          <h2 id="alternatives-title" tabindex="-1">Other workable options</h2>
          <p>Options stay ordered by customer fit, delay, overtime, and supplied extra cost.</p>
        </div>
        <button class="text-button" type="button" data-action="close-alternatives">
          <span>Close options</span>
          <span class="material-symbols-outlined" aria-hidden="true">close</span>
        </button>
      </div>
      <div class="alternative-grid">
        ${alternatives.map(renderAlternativeCard).join("")}
      </div>
    </section>
  `;
}

function renderAlternativeCard(alternative) {
  return `
    <article class="alternative-card">
      <div class="alternative-card__top">
        <div>
          <div class="alternative-type">Alternative</div>
          <h3>${escapeHtml(alternative.title)}</h3>
        </div>
        <span class="alternative-rank">Rank ${formatNumber(alternative.rank)}</span>
      </div>
      <p>${escapeHtml(alternative.reason)}</p>
      <div class="alternative-stats">
        ${alternative.chips.map((chip) => `<span class="alternative-chip">${escapeHtml(chip)}</span>`).join("")}
      </div>
    </article>
  `;
}

function renderTechnicalDetails(response, request) {
  const requested = response.requested_scenario ?? {};
  const recommendation = response.recommended_scenario;
  const prediction = requested.duration_predictions?.[0];
  const confidence = recommendation?.confidence_label ?? prediction?.confidence_label;
  const affected = recommendation?.affected_jobs ?? requested.affected_jobs ?? [];
  const scheduleStatus = friendlyScheduleStatus(
    recommendation?.solver_status ?? response.technical?.solver_status,
  );
  const source = "Conservative prediction";
  const confidenceWindow = prediction
    ? `${formatNumber(prediction.lower_bound)}–${formatNumber(prediction.upper_bound)} hours`
    : "Not applicable";
  const advisory = response.technical?.ai_advisory;
  const advisoryUnit = friendlyCapacityUnit(advisory?.target_unit);
  const capacityEstimate = advisory?.available
    ? `${formatNumber(advisory.predicted_plan_makespan)} ${advisoryUnit}`
    : advisory?.message ?? "Unavailable for this production environment";
  const capacityUpper = advisory?.available
    ? `${formatNumber(advisory.upper_plan_makespan_bound)} ${advisoryUnit}`
    : "No estimate was fabricated";
  return `
    <details class="technical-details">
      <summary>
        <span class="material-symbols-outlined" aria-hidden="true">analytics</span>
        <span>View technical analysis</span>
        <span class="material-symbols-outlined details-chevron" aria-hidden="true">expand_more</span>
      </summary>
      <div class="technical-panel">
        <h3>How this decision was checked</h3>
        <dl class="technical-grid">
          ${technicalItem("Requested plan", requested.feasible ? "Fits the requested date" : "Does not fit the requested date")}
          ${technicalItem("Current commitments", requested.existing_commitments_safe ? "Protected" : "Need attention")}
          ${technicalItem("Production time used", requested.processing_time_hours ? `${formatNumber(requested.processing_time_hours)} hours` : "Not available")}
          ${technicalItem("Time source", source)}
          ${technicalItem("Estimate confidence", confidenceText(confidence))}
          ${technicalItem("Likely time range", confidenceWindow)}
          ${technicalItem("Schedule check", scheduleStatus)}
          ${technicalItem("Capacity intelligence", capacityEstimate)}
          ${technicalItem("Conservative plan estimate", capacityUpper)}
          ${technicalItem("AI / schedule agreement", friendlyAiAgreement(advisory))}
          ${technicalItem("Advisory use", friendlyAdvisoryAuthorization(advisory))}
          ${technicalItem("AI advisory time", formatElapsed(advisory?.latency_ms))}
          ${technicalItem("Solver time", formatElapsed(response.technical?.solver_runtime_ms))}
          ${technicalItem("Full decision time", formatElapsed(response.technical?.full_decision_runtime_ms))}
          ${technicalItem("Options evaluated", formatNumber(response.technical?.evaluated_scenarios ?? 0))}
          ${technicalItem("Orders whose sequence changes", affected.length ? affected.join(", ") : "None")}
          ${technicalItem("Requested customer date", formatDate(request.requested_due_date))}
          ${technicalItem("Requested completion", formatDateTime(requested.completion_time))}
        </dl>
        <p class="technical-reason"><strong>Why the original request received this result:</strong> ${escapeHtml(friendlyTechnicalReason(response, request))}</p>
      </div>
    </details>
  `;
}

function friendlyCapacityUnit(unit) {
  if (unit === "native_fjsp_time_unit") return "native plan units (not production hours)";
  return unit ? "plan units" : "";
}

function friendlyAdvisoryAuthorization(advisory) {
  if (advisory?.authorization_status === "OFFLINE_BENCHMARK_ONLY") {
    return "Offline benchmark evidence only; it cannot approve a promise";
  }
  return advisory?.available ? "Advisory only; the verified schedule remains authoritative" : "Not applicable";
}

function friendlyAiAgreement(advisory) {
  const agreement = String(advisory?.agreement_class ?? "AI_UNAVAILABLE");
  if (agreement === "AI_BOUND_CONTAINS_SOLVER_RESULT") return "Advisory bound contains the verified result";
  if (agreement === "AI_UNDER_ESTIMATES") return "Advisory estimate was lower than the verified result";
  if (agreement === "AI_OVER_ESTIMATES") return "Advisory estimate was higher than the verified result";
  if (agreement === "NOT_COMPARABLE") return "Not comparable without an authoritative unit mapping";
  return "AI advisory unavailable; schedule check continued";
}

function technicalItem(label, value) {
  return `<div class="technical-item"><dt>${escapeHtml(label)}</dt><dd>${escapeHtml(value)}</dd></div>`;
}

function friendlyScheduleStatus(status) {
  const normalized = String(status ?? "").toUpperCase();
  if (normalized === "OPTIMAL" || normalized === "FEASIBLE") return "Protected schedule found";
  if (normalized === "INFEASIBLE" || normalized === "PRECHECK_INFEASIBLE") return "No protected schedule found";
  if (normalized === "PREDICTION_UNAVAILABLE") return "Time estimate needs review";
  if (normalized === "INVALID_PRODUCTION_STATE") return "Production data needs attention";
  return "Check completed";
}

function friendlyTechnicalReason(response, request) {
  const requested = response.requested_scenario ?? {};
  const affectedCount = requested.affected_jobs?.length ?? 0;
  if (response.status === STATUS.LOW) {
    return "The production-time evidence is not approved for an automatic customer commitment. A planner must verify the estimate and schedule.";
  }
  if (requested.feasible) {
    return `The ${formatNumber(requested.processing_time_hours)}-hour order fits on ${request.workcenter} by the customer date while current commitments remain protected.`;
  }
  const completion = requested.completion_time
    ? ` The earliest protected completion found was ${formatDateTime(requested.completion_time)}.`
    : " No protected completion was found within the checked schedule.";
  const impact = affectedCount
    ? ` ${affectedCount} current ${affectedCount === 1 ? "order affects" : "orders affect"} the available capacity before that date.`
    : "";
  return `The requested quantity and production time do not fit the available ${request.workcenter} capacity by ${formatDate(request.requested_due_date)}.${impact}${completion}`;
}

function bindResultActions() {
  document.querySelector('[data-action="accept-result"]')?.addEventListener("click", () => {
    const note = document.querySelector("#selection-note");
    if (note) note.hidden = false;
    announce("Recommendation noted. Confirm it in your production system before contacting the customer.");
  });
  document.querySelector('[data-action="toggle-alternatives"]')?.addEventListener("click", (event) => {
    const panel = document.querySelector("#alternatives-panel");
    if (!panel) return;
    panel.hidden = false;
    event.currentTarget.setAttribute("aria-expanded", "true");
    panel.scrollIntoView({ behavior: "smooth", block: "start" });
    document.querySelector("#alternatives-title")?.focus?.();
    announce("Other workable options are now visible.");
  });
  document.querySelector('[data-action="close-alternatives"]')?.addEventListener("click", () => {
    const panel = document.querySelector("#alternatives-panel");
    if (panel) panel.hidden = true;
    const button = document.querySelector('[data-action="toggle-alternatives"]');
    button?.setAttribute("aria-expanded", "false");
    button?.focus();
  });
  document.querySelector('[data-action="edit-order"]')?.addEventListener("click", () => {
    state.screen = "request";
    state.formErrors = {};
    state.formMessage = "";
    render();
    focusMainHeading();
  });
  document.querySelector('[data-action="new-check"]')?.addEventListener("click", () => {
    state.formDraft = freshFormDraft();
    state.formErrors = {};
    state.formMessage = "";
    state.analysis = null;
    state.lastRequest = null;
    state.screen = "request";
    render();
    focusMainHeading();
  });
}

function bindCommonActions() {
  document.querySelector('[data-action="go-home"]')?.addEventListener("click", () => {
    state.screen = "overview";
    state.formErrors = {};
    state.formMessage = "";
    render();
    focusMainHeading();
  });
  document.querySelector('[data-action="show-help"]')?.addEventListener("click", () => {
    showToast("Upload current production, enter the customer request, then check before making a promise.");
  });
}

function freshFormDraft() {
  return {
    product_family: state.dataset?.product_families?.[0] ?? "",
    quantity: "",
    requested_due_date: "",
    priority: "1",
    workcenter: state.dataset?.workcenters?.[0] ?? "",
    eligible_workcenters: [],
    order_id: "",
    advancedOpen: false,
  };
}

function ensureFormDraft() {
  if (!state.formDraft) state.formDraft = freshFormDraft();
  return state.formDraft;
}

function focusFirstInvalid() {
  window.requestAnimationFrame(() => {
    const first = document.querySelector('[aria-invalid="true"]');
    first?.focus();
  });
}

function focusMainHeading() {
  window.requestAnimationFrame(() => document.querySelector("#main-content")?.focus());
}

function announce(message) {
  if (!liveRegion) return;
  liveRegion.textContent = "";
  window.setTimeout(() => {
    liveRegion.textContent = message;
  }, 20);
}

let toastTimer;
function showToast(message) {
  window.clearTimeout(toastTimer);
  let toast = document.querySelector("#toast");
  if (!toast) {
    toast = document.createElement("div");
    toast.id = "toast";
    toast.className = "toast";
    toast.setAttribute("role", "status");
    document.body.append(toast);
  }
  toast.textContent = message;
  toast.hidden = false;
  toastTimer = window.setTimeout(() => {
    toast.hidden = true;
  }, 5000);
}

function renderToast() {
  return `<div class="toast" id="toast" role="status" hidden></div>`;
}

function greetingForNow() {
  const hour = new Date().getHours();
  if (hour < 12) return "Good morning";
  if (hour < 18) return "Good afternoon";
  return "Good evening";
}

function formatUploadTime(value) {
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return "Recently";
  const today = new Date();
  const sameDay = localDateString(parsed) === localDateString(today);
  const time = new Intl.DateTimeFormat("en-US", {
    hour: "numeric",
    minute: "2-digit",
  }).format(parsed);
  return sameDay ? `Today, ${time}` : formatDate(parsed.toISOString(), false);
}

function localDateString(date) {
  const year = date.getFullYear();
  const month = String(date.getMonth() + 1).padStart(2, "0");
  const day = String(date.getDate()).padStart(2, "0");
  return `${year}-${month}-${day}`;
}

function userErrorView(error) {
  if (error instanceof UserFacingError) {
    return {
      message: error.message,
      details: error.details,
    };
  }
  return {
    message: "We couldn't complete that step. No customer promise has been made.",
    details: [],
  };
}

function saveDatasetSummary(summary) {
  try {
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify(summary));
  } catch {
    // The active browser session still works when storage is unavailable.
  }
}

function loadDatasetSummary() {
  try {
    const value = JSON.parse(window.localStorage.getItem(STORAGE_KEY));
    if (
      value &&
      typeof value.dataset_id === "string" &&
      Array.isArray(value.workcenters) &&
      Array.isArray(value.product_families)
    ) {
      return value;
    }
  } catch {
    // Ignore stale or unavailable browser storage.
  }
  return null;
}

function clearDatasetSummary() {
  try {
    window.localStorage.removeItem(STORAGE_KEY);
  } catch {
    // There is nothing else to clear when browser storage is unavailable.
  }
}
