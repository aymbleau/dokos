import { describe, expect, it } from "vitest";
import { displayCell, isEditable, toCsv, visibleRows } from "./gridModel";
import type { Period, Row } from "../types";

const periods: Period[] = [
  {
    key: "jul",
    label: "Jul",
    band: "past",
    from_date: "2026-07-01",
    to_date: "2026-07-31",
  },
  {
    key: "sep",
    label: "Sep",
    band: "current",
    from_date: "2026-09-01",
    to_date: "2026-09-30",
  },
  {
    key: "oct",
    label: "Oct",
    band: "future",
    from_date: "2026-10-01",
    to_date: "2026-10-31",
  },
];

function row(partial: Partial<Row>): Row {
  return {
    id: "r",
    type: "category",
    label: "Sales",
    flow: "Inflow",
    category: "Sales",
    indent: 1,
    is_group: false,
    color: null,
    cells: {
      jul: { actual: 1000, forecast: 0, count: 2 },
      sep: { actual: 300, forecast: 900, count: 3 },
      oct: { actual: 0, forecast: 1200, count: 1 },
    },
    ...partial,
  };
}

describe("displayCell", () => {
  it("shows the realised value in past periods", () => {
    const cell = displayCell(row({}), periods[0]);
    expect(cell.kind).toBe("actual");
    expect(cell.actual).toBe(1000);
    expect(cell.forecast).toBeNull();
  });

  it("shows realised / expected with the achievement in the current period", () => {
    const cell = displayCell(row({}), periods[1]);
    expect(cell.kind).toBe("split");
    expect(cell.actual).toBe(300);
    expect(cell.forecast).toBe(900);
    expect(cell.ratio).toBeCloseTo(1 / 3);
  });

  it("shows only the forecast in future periods", () => {
    const cell = displayCell(row({}), periods[2]);
    expect(cell.kind).toBe("forecast");
    expect(cell.forecast).toBe(1200);
    expect(cell.negative).toBe(false);
  });

  it("keeps zero balances visible and flags breaches", () => {
    const closing = row({
      type: "closing",
      cells: {
        jul: { actual: 0, forecast: 0, count: 0 },
        sep: { actual: 5, forecast: -20, count: 0 },
        oct: { actual: -50, forecast: -50, count: 0 },
      },
      threshold_breaches: ["oct"],
    });
    expect(displayCell(closing, periods[0]).kind).toBe("actual");
    expect(displayCell(closing, periods[2]).breach).toBe(true);
    expect(displayCell(closing, periods[2]).negative).toBe(true);
    expect(displayCell(closing, periods[1]).ratio).toBeNull();
  });

  it("marks empty cells", () => {
    const empty = row({
      cells: {
        jul: { actual: 0, forecast: 0, count: 0 },
        sep: { actual: 0, forecast: 0, count: 0 },
        oct: { actual: 0, forecast: 0, count: 0 },
      },
    });
    expect(displayCell(empty, periods[0]).kind).toBe("empty");
    expect(displayCell(empty, periods[1]).kind).toBe("empty");
  });
});

describe("visibleRows", () => {
  const rows: Row[] = [
    row({ id: "g", label: "Inflows", is_group: true, indent: 1 }),
    row({ id: "a", indent: 2 }),
    row({ id: "b", indent: 2 }),
    row({ id: "t", type: "total", indent: 0 }),
  ];
  it("hides the children of a collapsed group but not the totals", () => {
    expect(visibleRows(rows, new Set(["g"])).map((r) => r.id)).toEqual([
      "g",
      "t",
    ]);
    expect(visibleRows(rows, new Set()).map((r) => r.id)).toEqual([
      "g",
      "a",
      "b",
      "t",
    ]);
  });
});

describe("isEditable", () => {
  it("allows leaf categories in the present and future only", () => {
    expect(isEditable(row({}), periods[0])).toBe(false);
    expect(isEditable(row({}), periods[1])).toBe(true);
    expect(isEditable(row({ is_group: true }), periods[2])).toBe(false);
    expect(isEditable(row({ type: "total" }), periods[2])).toBe(false);
  });
});

describe("toCsv", () => {
  it("writes one value per period with the band in the header", () => {
    const csv = toCsv([row({})], periods, {
      category: "Cat",
      realised: "R",
      forecast: "F",
    });
    const [header, line] = csv.split("\n");
    expect(header).toContain("Jul (R)");
    expect(header).toContain("Oct (F)");
    expect(line).toBe('"  Sales";"1000";"900";"1200"');
  });
});
