// Unit tests for the Payments Hub page island (erpnext/accounts/page/payments_hub/lib/runs.ts).
// Node strips the TypeScript types on import; run with `node --test erpnext/tests/js`.
import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  isApprovalPending,
  runStage,
} from "../../../accounts/page/payments_hub/lib/runs.ts";

const base = { docstatus: 1, status: "Submitted", approval_status: null };
const pre = (stage, needs = false, approval = null) => ({
  stage,
  needs_approval: needs,
  approval_status: approval,
});

describe("runStage", () => {
  it("maps the preflight stage onto the four steps", () => {
    assert.equal(
      runStage({ ...base, docstatus: 0, preflight: pre("draft") }),
      0
    );
    assert.equal(runStage({ ...base, preflight: pre("submitted") }), 2);
    assert.equal(runStage({ ...base, preflight: pre("file_generated") }), 2);
    assert.equal(runStage({ ...base, preflight: pre("released") }), 3);
    assert.equal(runStage({ ...base, preflight: pre("executed") }), 4);
  });

  it("stops on Approve while an approval is pending", () => {
    assert.equal(
      runStage({ ...base, preflight: pre("submitted", true, "Pending") }),
      1
    );
    assert.equal(
      runStage({
        ...base,
        approval_status: "Approved",
        preflight: pre("submitted", true),
      }),
      2
    );
  });
});

describe("isApprovalPending", () => {
  it("is false for a draft", () => {
    assert.equal(
      isApprovalPending({
        docstatus: 0,
        approval_status: null,
        preflight: pre("draft", true),
      }),
      false
    );
  });
});
