import { describe, expect, it } from "vitest";
import { isApprovalPending, runStage } from "./runs";

const base = { docstatus: 1 as const, status: "Submitted", approval_status: null };
const pre = (stage: string, needs = false, approval: string | null = null) =>
  ({ stage, needs_approval: needs, approval_status: approval }) as never;

describe("runStage", () => {
  it("maps the preflight stage onto the four steps", () => {
    expect(runStage({ ...base, docstatus: 0, preflight: pre("draft") })).toBe(0);
    expect(runStage({ ...base, preflight: pre("submitted") })).toBe(2);
    expect(runStage({ ...base, preflight: pre("file_generated") })).toBe(2);
    expect(runStage({ ...base, preflight: pre("released") })).toBe(3);
    expect(runStage({ ...base, preflight: pre("executed") })).toBe(4);
  });

  it("stops on Approve while an approval is pending", () => {
    expect(runStage({ ...base, preflight: pre("submitted", true, "Pending") })).toBe(1);
    expect(runStage({ ...base, approval_status: "Approved", preflight: pre("submitted", true) })).toBe(2);
  });
});

describe("isApprovalPending", () => {
  it("is false for a draft", () => {
    expect(isApprovalPending({ docstatus: 0, approval_status: null, preflight: pre("draft", true) })).toBe(false);
  });
});
