import { __ } from "../translation";
import { daysFrom } from "./format";

export interface DueGroup<T> {
  key: string;
  label: string;
  rows: T[];
}

/** Overdue, this week, next three weeks, later: the order a payables clerk works in. */
export function groupByDue<T>(rows: T[], due: (row: T) => string | null | undefined): DueGroup<T>[] {
  const buckets: DueGroup<T>[] = [
    { key: "overdue", label: __("Overdue"), rows: [] },
    { key: "week", label: __("Due this week"), rows: [] },
    { key: "three_weeks", label: __("Due in the next 3 weeks"), rows: [] },
    { key: "later", label: __("Later"), rows: [] },
  ];
  const sorted = [...rows].sort((a, b) => (due(a) || "9999").localeCompare(due(b) || "9999"));
  for (const row of sorted) {
    const date = due(row);
    const days = date ? daysFrom(date) : Infinity;
    const bucket = days < 0 ? 0 : days <= 7 ? 1 : days <= 21 ? 2 : 3;
    buckets[bucket].rows.push(row);
  }
  return buckets.filter((bucket) => bucket.rows.length);
}
