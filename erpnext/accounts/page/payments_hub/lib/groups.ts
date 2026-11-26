import { __ } from "../translation";
import { daysFrom } from "./format";
import { dueBucket, type DueBucket } from "./payables";

export interface DueGroup<T> {
  key: string;
  label: string;
  rows: T[];
}

/**
 * Overdue, this week, next week, later, then what cannot be paid as it is: the order a payables
 * clerk works in. `blocked` rows go to their own group, whatever their due date.
 */
export function groupByDue<T>(
  rows: T[],
  due: (row: T) => string | null | undefined,
  blocked: (row: T) => boolean = () => false,
): DueGroup<T>[] {
  const buckets: Record<DueBucket, DueGroup<T>> = {
    overdue: { key: "overdue", label: __("Overdue"), rows: [] },
    week: { key: "week", label: __("Due this week"), rows: [] },
    next_week: { key: "next_week", label: __("Next week"), rows: [] },
    later: { key: "later", label: __("Later"), rows: [] },
    blocked: { key: "blocked", label: __("Blocked · cannot be paid as is"), rows: [] },
  };
  const sorted = [...rows].sort((a, b) => (due(a) || "9999").localeCompare(due(b) || "9999"));
  for (const row of sorted) {
    const date = due(row);
    buckets[dueBucket(date ? daysFrom(date) : Infinity, blocked(row))].rows.push(row);
  }
  return Object.values(buckets).filter((bucket) => bucket.rows.length);
}
