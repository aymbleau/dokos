import { describe, expect, it } from "vitest";
import { chartRows } from "./chartModel";
import type { ChartPoint } from "../types";

function point(
  band: ChartPoint["band"],
  values: Partial<ChartPoint> = {},
): ChartPoint {
  return {
    key: band,
    label: band,
    band,
    inflow_actual: 0,
    inflow_forecast: 0,
    outflow_actual: 0,
    outflow_forecast: 0,
    balance: 0,
    ...values,
  };
}

describe("chartRows", () => {
  const points = [
    point("past", { inflow_actual: 100, outflow_actual: -40, balance: 1000 }),
    point("current", {
      inflow_actual: 30,
      inflow_forecast: 80,
      outflow_actual: -10,
      outflow_forecast: -50,
      balance: 1060,
    }),
    point("future", {
      inflow_forecast: 70,
      outflow_forecast: -90,
      balance: 1040,
    }),
  ];
  const [past, current, future] = chartRows(points);

  it("draws only realised flows in a closed period", () => {
    expect(past).toMatchObject({ cashed_in: 100, paid_out: 40 });
    expect(past.expected_in).toBeUndefined();
    expect(past.expected_out).toBeUndefined();
  });

  it("splits the current period into realised and the remaining expected part", () => {
    expect(current).toMatchObject({
      cashed_in: 30,
      expected_in: 50,
      paid_out: 10,
      expected_out: 40,
    });
  });

  it("draws only expected flows in a future period", () => {
    expect(future).toMatchObject({ expected_in: 70, expected_out: 90 });
    expect(future.cashed_in).toBeUndefined();
  });

  it("joins the realised and projected balance lines on the current period", () => {
    expect([past.balance, current.balance, future.balance]).toEqual([
      1000,
      1060,
      undefined,
    ]);
    expect([
      past.projected_balance,
      current.projected_balance,
      future.projected_balance,
    ]).toEqual([undefined, 1060, 1040]);
  });

  it("joins them on the last closed period when the range has no current one", () => {
    const rows = chartRows([
      point("past", { balance: 5 }),
      point("future", { balance: 7 }),
    ]);
    expect(rows.map((r) => [r.balance, r.projected_balance])).toEqual([
      [5, 5],
      [undefined, 7],
    ]);
  });

  it("adds the compared scenario's balance", () => {
    const rows = chartRows(points, [
      point("past", { balance: 1 }),
      point("current", { balance: 2 }),
    ]);
    expect(rows.map((r) => r.compare_balance)).toEqual([1, 2, undefined]);
  });
});
