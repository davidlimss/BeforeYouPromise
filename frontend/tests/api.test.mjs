import test from "node:test";
import assert from "node:assert/strict";

import { apiErrorFromPayload } from "../js/api.js";

test("API validation is mapped to the visible order field", () => {
  const error = apiErrorFromPayload(
    {
      code: "INVALID_REQUEST",
      details: [
        {
          code: "INVALID_REQUEST_FIELD",
          column: "quantity",
          message: "Input should be greater than 0",
        },
      ],
    },
    422,
  );

  assert.equal(error.message, "Some order details need attention.");
  assert.equal(error.fieldErrors.quantity, "Quantity must be greater than zero.");
});

test("unexpected server details and stack text are never shown", () => {
  const error = apiErrorFromPayload(
    {
      code: "INTERNAL_ERROR",
      message: "Traceback: secret internal path",
      details: [{ message: "database driver failure" }],
    },
    500,
  );

  assert.equal(
    error.message,
    "We couldn't complete the check. No customer promise has been made. Please try again.",
  );
  assert.equal(error.message.includes("Traceback"), false);
  assert.equal(error.details.includes("database driver failure"), false);
});
