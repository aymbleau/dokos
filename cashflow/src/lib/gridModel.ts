import type { Cell, Period, Row } from "../types";

/**
 * Pure helpers turning the engine payload into what a cell displays. Kept free of
 * Vue so the display rules can be unit-tested.
 */

export type CellKind = "actual" | "forecast" | "split" | "empty";

export interface DisplayCell {
  kind: CellKind;
  /** value shown in full ink (actual) */
  actual: number | null;
  /** value shown in muted ink (forecast) */
  forecast: number | null;
  /** achievement ratio of the current period, actual / forecast */
  ratio: number | null;
  count: number;
  negative: boolean;
  breach: boolean;
}

export function displayCell(row: Row, period: Period): DisplayCell {
  const cell: Cell = row.cells[period.key] || {
    actual: 0,
    forecast: 0,
    count: 0,
  };
  const breach = Boolean(row.threshold_breaches?.includes(period.key));
  const isBalance = row.type === "opening" || row.type === "closing";

  if (period.band === "past") {
    const value = cell.actual;
    return {
      kind: value || isBalance ? "actual" : "empty",
      actual: value || isBalance ? value : null,
      forecast: null,
      ratio: null,
      count: cell.count,
      negative: value < 0,
      breach,
    };
  }

  if (period.band === "future") {
    const value = cell.forecast;
    return {
      kind: value || isBalance ? "forecast" : "empty",
      actual: null,
      forecast: value || isBalance ? value : null,
      ratio: null,
      count: cell.count,
      negative: value < 0,
      breach,
    };
  }

  // the opening balance of the current period is one known figure
  if (row.type === "opening") {
    return {
      kind: "actual",
      actual: cell.actual,
      forecast: null,
      ratio: null,
      count: 0,
      negative: cell.actual < 0,
      breach,
    };
  }

  // current period: what is cashed so far / what the whole period should reach
  if (!cell.actual && !cell.forecast && !isBalance) {
    return {
      kind: "empty",
      actual: null,
      forecast: null,
      ratio: null,
      count: cell.count,
      negative: false,
      breach,
    };
  }
  const ratio = cell.forecast ? cell.actual / cell.forecast : null;
  return {
    kind: "split",
    actual: cell.actual,
    forecast: cell.forecast,
    ratio: isBalance ? null : ratio,
    count: cell.count,
    negative: cell.forecast < 0 || (cell.actual < 0 && !cell.forecast),
    breach,
  };
}

/** Rows are hidden when an ancestor group is collapsed. */
export function visibleRows(rows: Row[], collapsed: Set<string>): Row[] {
  const out: Row[] = [];
  let hiddenBelow: number | null = null;
  let hiddenFlow: string | null = null;
  for (const row of rows) {
    if (row.type === "category" && hiddenBelow !== null) {
      if (row.indent > hiddenBelow && row.flow === hiddenFlow) continue;
      hiddenBelow = null;
      hiddenFlow = null;
    }
    if (row.type !== "category") {
      hiddenBelow = null;
      hiddenFlow = null;
    }
    out.push(row);
    if (row.type === "category" && row.is_group && collapsed.has(row.id)) {
      hiddenBelow = row.indent;
      hiddenFlow = row.flow;
    }
  }
  return out;
}

/** Can the cell be edited by hand? Only leaf categories in the present or future. */
export function isEditable(row: Row, period: Period): boolean {
  return row.type === "category" && !row.is_group && period.band !== "past";
}

export function toCsv(
  rows: Row[],
  periods: Period[],
  labels: { category: string; realised: string; forecast: string },
): string {
  const header = [
    labels.category,
    ...periods.map(
      (p) =>
        `${p.label} (${p.band === "past" ? labels.realised : labels.forecast})`,
    ),
  ];
  const lines = [header];
  for (const row of rows) {
    if (row.type === "section") continue;
    const indent = "  ".repeat(row.indent);
    lines.push([
      indent + row.label,
      ...periods.map((period) => {
        const cell = displayCell(row, period);
        const value = period.band === "past" ? cell.actual : cell.forecast;
        return value === null ? "" : String(Math.round(value * 100) / 100);
      }),
    ]);
  }
  return lines
    .map((line) =>
      line.map((cell) => `"${String(cell).replace(/"/g, '""')}"`).join(";"),
    )
    .join("\n");
}
