// Unit tests for the Payments Hub page island (erpnext/accounts/page/payments_hub/lib/chart.ts).
// Node strips the TypeScript types on import; run with `node --test erpnext/tests/js`.
import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  labelIndexes,
  niceTicks,
} from "../../../accounts/page/payments_hub/lib/chart.ts";

describe("niceTicks", () => {
  it("includes zero and covers the range", () => {
    const ticks = niceTicks(12_000, 58_400);
    assert.equal(ticks[0], 0);
    assert.ok(ticks[ticks.length - 1] >= 58_400);
  });

  it("spans negative balances", () => {
    const ticks = niceTicks(-3_000, 8_000);
    assert.ok(ticks[0] <= -3_000);
    assert.ok(ticks.includes(0));
  });
});

describe("labelIndexes", () => {
  it("keeps the first and the last point", () => {
    const indexes = labelIndexes(30);
    assert.equal(indexes[0], 0);
    assert.equal(indexes[indexes.length - 1], 29);
    assert.equal(indexes.length, 6);
  });
});
