const API_ROOT = "/api/v1";
const REQUEST_TIMEOUT_MS = 30_000;

const FIELD_LABELS = Object.freeze({
  product_family: "Product / job type",
  quantity: "Quantity",
  requested_due_date: "Customer requested date",
  workcenter: "Preferred workcenter",
  eligible_workcenters: "Approved alternate workcenters",
  processing_time: "Estimated processing hours",
  order_id: "Customer order reference",
  priority: "Priority level",
  dataset_id: "Production spreadsheet",
  file: "Production spreadsheet",
});

const ERROR_MESSAGES = Object.freeze({
  DATASET_NOT_LOADED: "Your production data is no longer available. Upload the spreadsheet again.",
  FILE_TOO_LARGE: "This spreadsheet is too large to upload. Choose a file under the stated limit.",
  INVALID_PRODUCTION_DATA: "We couldn't use this spreadsheet yet. Review the items below and try again.",
  INVALID_REQUEST: "Some order details need attention.",
  INTERNAL_ERROR: "We couldn't complete the check. No customer promise has been made. Please try again.",
});

export class UserFacingError extends Error {
  constructor(message, { code = "REQUEST_FAILED", fieldErrors = {}, details = [] } = {}) {
    super(message);
    this.name = "UserFacingError";
    this.code = code;
    this.fieldErrors = fieldErrors;
    this.details = details;
  }
}

export async function uploadProductionData(file) {
  const form = new FormData();
  form.append("file", file);
  return requestJson(`${API_ROOT}/production-data`, {
    method: "POST",
    body: form,
  });
}

export async function analyzeOrder(payload) {
  return requestJson(`${API_ROOT}/analyze-order`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

async function requestJson(url, options) {
  const controller = new AbortController();
  const timeoutId = window.setTimeout(() => controller.abort(), REQUEST_TIMEOUT_MS);
  let response;
  try {
    response = await fetch(url, {
      ...options,
      headers: {
        Accept: "application/json",
        ...(options.headers ?? {}),
      },
      signal: controller.signal,
    });
  } catch (error) {
    if (error?.name === "AbortError") {
      throw new UserFacingError(
        "The check is taking longer than expected. Try again; no customer promise has been made.",
        { code: "REQUEST_TIMEOUT" },
      );
    }
    throw new UserFacingError(
      "We couldn't reach the production service. Check your connection and try again.",
      { code: "NETWORK_ERROR" },
    );
  } finally {
    window.clearTimeout(timeoutId);
  }

  const payload = await readPayload(response);
  if (!response.ok) {
    throw apiErrorFromPayload(payload, response.status);
  }
  return payload;
}

async function readPayload(response) {
  const contentType = response.headers.get("content-type") ?? "";
  if (!contentType.includes("application/json")) {
    return {};
  }
  try {
    return await response.json();
  } catch {
    return {};
  }
}

export function apiErrorFromPayload(payload, status) {
  const code = typeof payload?.code === "string" ? payload.code : `HTTP_${status}`;
  const fieldErrors = {};
  const details = [];

  for (const detail of Array.isArray(payload?.details) ? payload.details : []) {
    const rawColumn = typeof detail?.column === "string" ? detail.column : "";
    const field = rawColumn.split(".").at(-1);
    const label = FIELD_LABELS[field] ?? "This value";
    const safeMessage = safeDetailMessage(detail, label, code);
    if (field && FIELD_LABELS[field] && !fieldErrors[field]) {
      fieldErrors[field] = safeMessage;
    } else if (safeMessage) {
      details.push(safeMessage);
    }
  }

  const message =
    ERROR_MESSAGES[code] ??
    (status >= 500
      ? ERROR_MESSAGES.INTERNAL_ERROR
      : "We couldn't complete that step. Check the information and try again.");
  return new UserFacingError(message, { code, fieldErrors, details });
}

function safeDetailMessage(detail, label, parentCode) {
  if (parentCode === "INVALID_REQUEST") {
    const message = String(detail?.message ?? "").toLowerCase();
    if (message.includes("greater than 0") || message.includes("greater than zero")) {
      return `${label} must be greater than zero.`;
    }
    if (message.includes("field required")) {
      return `${label} is required.`;
    }
    if (message.includes("valid date")) {
      return `Choose a valid date for ${label.toLowerCase()}.`;
    }
    return `Check ${label.toLowerCase()} and try again.`;
  }

  const suggestion = cleanSentence(detail?.suggestion);
  if (suggestion) return `${label}: ${suggestion}`;
  const detailCode = String(detail?.code ?? "");
  if (detailCode === "MISSING_COLUMN") {
    return `${label} is missing from the spreadsheet.`;
  }
  if (detailCode === "DUPLICATE_ORDER_ID") {
    return "Each order needs a unique order reference.";
  }
  if (detailCode === "MISSING_ACTIVE_PROCESSING_TIME") {
    return "Every current production order needs its remaining processing hours.";
  }
  return `${label} needs attention in the spreadsheet.`;
}

function cleanSentence(value) {
  if (typeof value !== "string") return "";
  const cleaned = value.replace(/[\r\n\t]+/g, " ").trim();
  if (!cleaned || cleaned.length > 220) return "";
  return cleaned;
}
