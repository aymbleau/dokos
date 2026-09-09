import { describe, expect, it } from "vitest";
import { isLedgerDrift, LEDGER_DELTA_TOLERANCE } from "./format";

describe("isLedgerDrift", () => {
  it("ignores rounding noise", () => {
    expect(isLedgerDrift(0)).toBe(false);
    expect(isLedgerDrift(LEDGER_DELTA_TOLERANCE)).toBe(false);
    expect(isLedgerDrift(-LEDGER_DELTA_TOLERANCE)).toBe(false);
  });

  it("flags a real gap in both directions", () => {
    expect(isLedgerDrift(9693.49)).toBe(true);
    expect(isLedgerDrift(-9693.49)).toBe(true);
  });

  it("stays false when the payload carries no delta", () => {
    expect(isLedgerDrift(undefined)).toBe(false);
    expect(isLedgerDrift(null)).toBe(false);
    expect(isLedgerDrift(Number.NaN)).toBe(false);
  });
});
