import type { OpenInvoice, PaymentType, ReadinessKey, Remainder, SupplierItem } from "../types";

/** The one action a "To pay" row offers, from why it can be paid or not. */
export type RowAction = "pay" | "record" | "approve" | "open_file" | "release_hold" | "fix_bank";

const ROW_ACTIONS: Record<ReadinessKey, RowAction> = {
  ready: "pay",
  discount: "pay",
  returned: "pay",
  other_method: "record",
  needs_approval: "approve",
  in_file: "open_file",
  sent: "open_file",
  on_hold: "release_hold",
  hold_expired: "release_hold",
  no_bank_account: "fix_bank",
  no_iban: "fix_bank",
};

export function rowAction(item: Pick<SupplierItem, "readiness">): RowAction {
  return ROW_ACTIONS[item.readiness.key];
}

/**
 * Rows the Pay dialog can settle: not on hold, in no file, not sent to the bank. Missing bank
 * details keep an invoice out of a SEPA file only: a payment made another way can be recorded.
 */
export function canPay(item: Pick<SupplierItem, "readiness">): boolean {
  return ["pay", "record", "fix_bank"].includes(rowAction(item));
}

/** Rows that can go in a SEPA transfer file: payable, and paid by transfer. */
export function canAddToFile(item: Pick<SupplierItem, "readiness" | "pay_by">): boolean {
  return rowAction(item) === "pay" && item.pay_by.transfer;
}

export type DueBucket = "overdue" | "week" | "next_week" | "later" | "blocked";

/** The due group of a "To pay" row, from the days until it is due; blocked rows go last, together. */
export function dueBucket(days: number, blocked = false): DueBucket {
  if (blocked) return "blocked";
  if (days < 0) return "overdue";
  if (days <= 7) return "week";
  if (days <= 14) return "next_week";
  return "later";
}

// ---- the Pay dialog ------------------------------------------------------------

export interface PayLine {
  invoice: OpenInvoice;
  amount: number;
  /** what the rest is when less than the outstanding is paid (the discount is never chosen) */
  remainder: Exclude<Remainder, "discount">;
}

export const round2 = (value: number) => Math.round(value * 100) / 100;

/** The outstanding, less the early payment discount still valid on the payment date. */
export function defaultLine(invoice: OpenInvoice): PayLine {
  return { invoice, amount: round2(invoice.outstanding_amount - invoice.discount), remainder: "still_to_pay" };
}

export function lineRest(line: PayLine): number {
  return round2(line.invoice.outstanding_amount - line.amount);
}

/** The discount is taken when exactly the outstanding less the discount is paid. */
export function takesDiscount(line: PayLine): boolean {
  return line.invoice.discount > 0 && round2(line.amount) === round2(line.invoice.outstanding_amount - line.invoice.discount);
}

/** Whether the user must say what the rest is. */
export function needsRemainder(line: PayLine): boolean {
  return lineRest(line) > 0 && !takesDiscount(line);
}

/** What the server books the rest as. */
export function remainderOf(line: PayLine): Remainder {
  if (takesDiscount(line)) return "discount";
  return lineRest(line) > 0 ? line.remainder : "still_to_pay";
}

/** Bank charges only reduce money received: on a payment made, the rest is left to pay or written off. */
export function remainderChoices(paymentType: PaymentType): PayLine["remainder"][] {
  return paymentType === "Receive" ? ["still_to_pay", "bank_charges", "write_off"] : ["still_to_pay", "write_off"];
}

export type LineError = "not_positive" | "too_much" | null;

export function lineError(line: PayLine): LineError {
  if (!(line.amount > 0)) return "not_positive";
  if (round2(line.amount) > round2(line.invoice.outstanding_amount)) return "too_much";
  return null;
}

export function lineCurrencies(lines: PayLine[]): string[] {
  return [...new Set(lines.map((line) => line.invoice.currency))];
}

export function partyCount(lines: PayLine[]): number {
  return new Set(lines.map((line) => line.invoice.party)).size;
}
