import type { ChartPoint } from "../types";

/**
 * One chart row per period, in the wide shape frappe-ui's axis charts read.
 *
 * A value that has no meaning for the period (nothing is "expected" in a closed month,
 * nothing is "cashed" in a future one) is `undefined`, not 0: the chart leaves no mark
 * and the tooltip drops the line, where a 0 would print "0 €" next to every past month.
 */
export interface ChartRow {
  label: string;
  cashed_in?: number;
  expected_in?: number;
  paid_out?: number;
  expected_out?: number;
  balance?: number;
  projected_balance?: number;
  compare_balance?: number;
}

export const SERIES = [
  "cashed_in",
  "expected_in",
  "paid_out",
  "expected_out",
  "balance",
  "projected_balance",
] as const;

export function chartRows(
  points: ChartPoint[],
  compare?: ChartPoint[],
): ChartRow[] {
  const current = points.findIndex((p) => p.band === "current");
  const lastPast = points.map((p) => p.band).lastIndexOf("past");
  // the two balance lines share the period where realised turns into projected
  const lastRealised = Math.max(current, lastPast);
  const firstProjected = current >= 0 ? current : lastPast;

  return points.map((p, i) => {
    const row: ChartRow = { label: p.label };
    if (p.band !== "future") {
      row.cashed_in = Math.max(p.inflow_actual, 0);
      row.paid_out = Math.abs(Math.min(p.outflow_actual, 0));
    }
    if (p.band !== "past") {
      // the realised part of the current period is already drawn solid
      const inflow =
        p.inflow_forecast - (p.band === "current" ? p.inflow_actual : 0);
      const outflow =
        p.outflow_forecast - (p.band === "current" ? p.outflow_actual : 0);
      row.expected_in = Math.max(inflow, 0);
      row.expected_out = Math.abs(Math.min(outflow, 0));
    }
    if (i <= lastRealised) row.balance = p.balance;
    if (i >= firstProjected) row.projected_balance = p.balance;
    if (compare?.[i]) row.compare_balance = compare[i].balance;
    return row;
  });
}

/** Index of the current period, for the highlighted column; -1 when the range has none. */
export function currentIndex(points: ChartPoint[]): number {
  return points.findIndex((p) => p.band === "current");
}
