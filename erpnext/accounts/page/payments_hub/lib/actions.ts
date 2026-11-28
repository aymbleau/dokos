import type { ActionItem, FollowUpDoctype, IssueAction, Severity } from "../types";
// the extension lets the node tests import it (vite resolves it either way)
import { isParked } from "./issues.ts";

/**
 * The one action a "Needs action" row offers. A customer row offers its issue's next step (the
 * detail panel decides the ones that charge, email or need a date); a supplier row, what unblocks it.
 */
export type ItemAction =
  | IssueAction
  | "pay"
  | "fix_bank"
  | "release_hold"
  | "open_file"
  | "match_bank"
  | "confirm_iban"
  | "pay_salaries"
  | "reimburse";

export function itemAction(item: ActionItem): ItemAction {
  if (item.side === "customer") return item.customer.next_step.action;
  switch (item.kind) {
    case "bank_missing":
      return "fix_bank";
    case "hold_expired":
      return "release_hold";
    case "needs_approval":
      return "open_file";
    case "not_on_statement":
      return "match_bank";
    case "iban_changed":
      return "confirm_iban";
    case "payroll_unpaid":
      return "pay_salaries";
    case "expense_claim_unpaid":
      return "reimburse";
    default:
      // overdue, due soon, discount ending, transfer returned
      return "pay";
  }
}

const FOLLOW_UP_DOCTYPES: FollowUpDoctype[] = ["Sales Invoice", "Sales Order", "Purchase Invoice"];

/** Invoices and orders can be snoozed, assigned and annotated; a payment file cannot. */
export function canFollowUp(item: Pick<ActionItem, "reference_doctype">): boolean {
  return (FOLLOW_UP_DOCTYPES as string[]).includes(item.reference_doctype);
}

export function isMine(item: Pick<ActionItem, "follow_up">, user: string): boolean {
  return item.follow_up.owners.some((owner) => owner.user === user);
}

export type ItemFilter = "all" | "mine" | "customers" | "suppliers";

export function filterItems(items: ActionItem[], filter: ItemFilter, user: string): ActionItem[] {
  return items.filter((item) => {
    if (isParked(item.follow_up)) return false;
    if (filter === "mine") return isMine(item, user);
    if (filter === "customers") return item.side === "customer";
    if (filter === "suppliers") return item.side === "supplier";
    return true;
  });
}

export const SEVERITIES: Severity[] = ["critical", "high", "watch"];

export interface SeverityGroup {
  severity: Severity;
  items: ActionItem[];
}

/** The rows under their severity, in the server's order; empty groups dropped. */
export function groupBySeverity(items: ActionItem[]): SeverityGroup[] {
  return SEVERITIES.map((severity) => ({
    severity,
    items: items.filter((item) => item.severity === severity),
  })).filter((group) => group.items.length);
}

/** `YYYY-MM-DD`, `days` after `from` (today by default), in local time. */
export function isoDaysAhead(days: number, from: Date = new Date()): string {
  const date = new Date(from.getFullYear(), from.getMonth(), from.getDate() + days);
  const pad = (value: number) => String(value).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
}

/** The snooze dates offered: tomorrow, in a week, the 1st of next month. */
export function snoozeChoices(
  from: Date = new Date()
): { key: "tomorrow" | "week" | "month"; date: string }[] {
  const nextMonth = new Date(from.getFullYear(), from.getMonth() + 1, 1);
  const days = Math.round(
    (nextMonth.getTime() -
      new Date(from.getFullYear(), from.getMonth(), from.getDate()).getTime()) /
      86_400_000
  );
  return [
    { key: "tomorrow", date: isoDaysAhead(1, from) },
    { key: "week", date: isoDaysAhead(7, from) },
    { key: "month", date: isoDaysAhead(days, from) },
  ];
}
