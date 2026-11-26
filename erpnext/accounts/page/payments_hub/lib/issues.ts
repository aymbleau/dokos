import type { CustomerIssue, FollowUpState, IssueKind, IssueReason } from "../types";
import type { CollectView } from "./route";

/** The kinds each view of the collect inbox lists. `waiting` is information: never "needs action". */
const VIEW_KINDS: Record<Exclude<CollectView, "open" | "risk">, IssueKind[]> = {
  action: ["failed", "returned", "at_risk", "no_follow_up", "stale"],
  failed: ["failed", "returned"],
  pending: ["stale", "waiting"],
};

/** The risk score from which an invoice is at high risk (risk.py `HIGH`). */
export const HIGH_RISK = 70;

/** Out of "Needs action" until a date: snoozed, or a retry scheduled. */
export function isParked(followUp: FollowUpState | null | undefined): boolean {
  return Boolean(followUp?.snoozed_until || followUp?.retry_on);
}

export function issuesForView(items: CustomerIssue[], view: CollectView): CustomerIssue[] {
  if (view === "open") return items;
  // "At risk": every item with a high score, a failed payment included, and the late invoices
  // nobody followed up
  if (view === "risk")
    return items.filter(
      (item) => (item.risk?.score ?? 0) >= HIGH_RISK || item.kind === "no_follow_up"
    );
  const kinds = VIEW_KINDS[view];
  // a parked item is still failed or pending, but it does not need a person until its date
  return items.filter(
    (item) => kinds.includes(item.kind) && (view !== "action" || !isParked(item.follow_up))
  );
}

export type IssueGroupKey = "failed" | "at_risk" | "stale" | "waiting";

export interface IssueGroup {
  key: IssueGroupKey;
  items: CustomerIssue[];
  total: number;
}

const GROUP_OF: Record<IssueKind, IssueGroupKey> = {
  failed: "failed",
  returned: "failed",
  at_risk: "at_risk",
  no_follow_up: "at_risk",
  stale: "stale",
  waiting: "waiting",
};

/** Grouped by what to do: retry or change method, act before it fails, check before chasing,
 * chase. Empty groups dropped. */
export function groupIssues(items: CustomerIssue[]): IssueGroup[] {
  const groups: IssueGroup[] = (["failed", "at_risk", "stale", "waiting"] as IssueGroupKey[]).map(
    (key) => ({
      key,
      items: [],
      total: 0,
    })
  );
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
  return reason.code && !reason.label.includes(reason.code)
    ? `${reason.code} · ${reason.label}`
    : reason.label;
}

/** Whole days between an ISO date or datetime and today (0 for today, positive in the past). */
export function daysSince(value: string | null | undefined, now: Date = new Date()): number {
  if (!value) return 0;
  const then = new Date(value.replace(" ", "T"));
  const start = (date: Date) => Date.UTC(date.getFullYear(), date.getMonth(), date.getDate());
  return Math.max(0, Math.round((start(now) - start(then)) / 86_400_000));
}
