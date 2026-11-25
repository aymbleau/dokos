import type { CustomerIssue, IssueKind, IssueReason } from "../types";
import type { CollectView } from "./route";

/** The kinds each view of the collect inbox lists. `waiting` is information: never "needs action". */
const VIEW_KINDS: Record<Exclude<CollectView, "open">, IssueKind[]> = {
  action: ["failed", "returned", "stale"],
  failed: ["failed", "returned"],
  pending: ["stale", "waiting"],
};

export function issuesForView(items: CustomerIssue[], view: CollectView): CustomerIssue[] {
  if (view === "open") return items;
  const kinds = VIEW_KINDS[view];
  return items.filter((item) => kinds.includes(item.kind));
}

export type IssueGroupKey = "failed" | "stale" | "waiting";

export interface IssueGroup {
  key: IssueGroupKey;
  items: CustomerIssue[];
  total: number;
}

const GROUP_OF: Record<IssueKind, IssueGroupKey> = {
  failed: "failed",
  returned: "failed",
  stale: "stale",
  waiting: "waiting",
};

/** Grouped by what to do: retry or change method, check before chasing, chase. Empty groups dropped. */
export function groupIssues(items: CustomerIssue[]): IssueGroup[] {
  const groups: IssueGroup[] = (["failed", "stale", "waiting"] as IssueGroupKey[]).map((key) => ({
    key,
    items: [],
    total: 0,
  }));
  for (const item of items) {
    const group = groups.find((candidate) => candidate.key === GROUP_OF[item.kind]);
    if (!group) continue;
    group.items.push(item);
    group.total += item.outstanding_amount;
  }
  return groups.filter((group) => group.items.length);
}

/** `51 · Insufficient funds`, or the label alone when the gateway gave no code. */
export function reasonText(reason: IssueReason | null | undefined): string {
  if (!reason) return "";
  return reason.code && !reason.label.includes(reason.code) ? `${reason.code} · ${reason.label}` : reason.label;
}

/** Whole days between an ISO date or datetime and today (0 for today, positive in the past). */
export function daysSince(value: string | null | undefined, now: Date = new Date()): number {
  if (!value) return 0;
  const then = new Date(value.replace(" ", "T"));
  const start = (date: Date) => Date.UTC(date.getFullYear(), date.getMonth(), date.getDate());
  return Math.max(0, Math.round((start(now) - start(then)) / 86_400_000));
}
