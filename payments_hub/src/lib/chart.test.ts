import { describe, expect, it } from "vitest";
import { labelIndexes, niceTicks } from "./chart";

describe("niceTicks", () => {
  it("includes zero and covers the range", () => {
    const ticks = niceTicks(12_000, 58_400);
    expect(ticks[0]).toBe(0);
    expect(ticks[ticks.length - 1]).toBeGreaterThanOrEqual(58_400);
  });

  it("spans negative balances", () => {
    const ticks = niceTicks(-3_000, 8_000);
    expect(ticks[0]).toBeLessThanOrEqual(-3_000);
    expect(ticks).toContain(0);
  });
});

describe("labelIndexes", () => {
  it("keeps the first and the last point", () => {
    const indexes = labelIndexes(30);
    expect(indexes[0]).toBe(0);
    expect(indexes[indexes.length - 1]).toBe(29);
    expect(indexes.length).toBe(6);
  });
});
