/** Shapes returned by `erpnext.accounts.payments_hub.api`. */

export interface AmountCount {
  amount: number;
  count: number;
}

export interface BankAccount {
  name: string;
  account_name: string;
  bank: string | null;
  iban_masked: string | null;
  gl_account: string | null;
  balance: number | null;
  balance_date: string | null;
}

export interface HubContext {
  company: string;
  companies: string[];
  /** the company the hub opens on: the sidebar counts its items */
  default_company: string | null;
  currency: string;
  bank_accounts: BankAccount[];
  default_bank_account: string | null;
  approval_threshold: number | null;
  can_approve: boolean;
  has_transit: boolean;
  modes_of_payment: { name: string; type: "Cash" | "Bank" | "Phone" }[];
  /** the current user: "Mine" in Needs action */
  user: string;
  /** whether the user gets the daily digest */
  digest: boolean;
  /** the sides the user can read: customers (Sales Invoice), suppliers (Purchase Invoice) */
  sides: { customers: boolean; suppliers: boolean };
}

export type AttentionKind = "missing_iban" | "missing_bic" | "on_hold" | "discount";

export interface AttentionItem {
  kind: AttentionKind;
  supplier: string;
  supplier_name: string;
  invoice: string | null;
  amount: number | null;
  message: string;
  bank_account: string | null;
}

export interface PayOverview {
  kpis: {
    overdue: AmountCount;
    due_7: AmountCount;
    blocked: { count: number };
    scheduled: AmountCount;
    awaiting_debit: AmountCount;
  };
  attention: AttentionItem[];
  projection: { date: string; balance: number }[];
}

export interface Payable {
  name: string;
  supplier: string;
  supplier_name: string;
  bill_no: string | null;
  posting_date: string;
  due_date: string | null;
  outstanding_amount: number;
  currency: string;
  on_hold: boolean | 0 | 1;
  hold_comment: string | null;
  release_date: string | null;
  bank_account: string | null;
  iban_ok: boolean | 0 | 1;
  bic_ok: boolean | 0 | 1;
  in_order: string | null | boolean;
  discount: { until: string; amount: number; percent: number } | null;
}

/** Why a supplier invoice can be paid or not: the first reason that applies. */
export type ReadinessKey =
  | "ready"
  | "discount"
  | "other_method"
  | "in_file"
  | "needs_approval"
  | "on_hold"
  | "hold_expired"
  | "no_bank_account"
  | "no_iban"
  | "sent"
  | "returned";

export interface SupplierItem extends Payable {
  order: {
    name: string;
    docstatus: number;
    approval_status: string | null;
    status?: string;
  } | null;
  pay_by: { mode: string | null; transfer: boolean };
  readiness: { key: ReadinessKey; blocked: boolean };
  execution_date?: string | null;
  return_reason_code?: string | null;
}

export type PaymentType = "Pay" | "Receive";
export type Remainder = "still_to_pay" | "write_off" | "bank_charges" | "discount";

/** An invoice the Pay dialog can settle. Amounts in the party account currency. */
export interface OpenInvoice {
  doctype: "Purchase Invoice" | "Sales Invoice";
  name: string;
  party_type: "Supplier" | "Customer";
  party: string;
  party_name: string;
  bill_no: string | null;
  due_date: string | null;
  outstanding_amount: number;
  currency: string;
  on_hold: boolean;
  discount: number;
}

export interface RecordedPayments {
  payment_entries: {
    name: string;
    party: string;
    party_name: string;
    amount: number;
    docstatus: number;
  }[];
}

export interface Receivable {
  name: string;
  customer: string;
  customer_name: string;
  due_date: string | null;
  outstanding_amount: number;
  currency: string;
  mandate: { name: string; status: string; sequence: string } | null;
  in_direct_debit: string | null | boolean;
  payment_request: string | null;
  dunning_count: number;
  is_public: boolean | 0 | 1;
  risk: Risk | null;
}

// ---- risk score of an open invoice (risk.py)

export type RiskBand = "high" | "medium" | "low";

export interface RiskFactor {
  key:
    | "days_late"
    | "failed_payments"
    | "usual_delay"
    | "unusual_amount"
    | "credit_limit"
    | "reminders"
    | "no_automatic_method"
    | "public";
  points: number;
  label: string;
}

export interface Risk {
  score: number;
  band: RiskBand;
  factors: RiskFactor[];
}

export interface CollectOverview {
  kpis: {
    failed: AmountCount;
    at_risk: AmountCount;
    overdue: AmountCount;
    collectable_dd: AmountCount;
    links_out: { count: number };
    dso: { days: number | null; target: number | null };
  };
}

export interface RunSummary {
  name: string;
  execution_date: string;
  count: number;
  total: number;
  status: string;
  approval_status: string | null;
  exceptions: number;
  /** pay runs: a file of supplier invoices, or of salaries and expense claims */
  kind?: RunKind;
}

export type RunKind = "suppliers" | "employees";

export interface RunLine {
  row: string;
  /** the paid document: a Purchase Invoice, a payroll Journal Entry or an Expense Claim */
  reference_doctype: string;
  invoice: string;
  bill_no: string | null;
  due_date: string | null;
  amount: number;
  execution_status: string | null;
  payment_entry: string | null;
  end_to_end_id: string | null;
}

export interface RunGroup {
  party_type: "Supplier" | "Employee";
  /** the party of the group: an employee in a salary file */
  supplier: string;
  supplier_name: string;
  bank_account: string | null;
  iban_masked: string | null;
  total: number;
  lines: RunLine[];
}

export interface PreflightIssue {
  level: "error" | "warning";
  /** server-built HTML (translated, names in bold) */
  message: string;
  code?: string;
  /** the idx of the Payment Order Reference row */
  reference_row?: number;
  /** `iban_changed`: the supplier bank account whose new IBAN must be confirmed */
  bank_account?: string;
}

export interface Preflight {
  stage: "draft" | "submitted" | "file_generated" | "released" | "executed" | "cancelled";
  next_step: string;
  issues: PreflightIssue[];
  file_url: string | null;
  can_generate_file: boolean;
  can_release: boolean;
  can_cancel_release: boolean;
  needs_approval: boolean;
  approval_status: string | null;
  can_approve: boolean;
  transit_account: string | null;
  total: number;
  number_of_transfers: number;
  execution_date: string | null;
  currency: string;
}

export interface TimelineStep {
  key: string;
  label: string;
  done: boolean;
  date: string | null;
  by: string | null;
}

export interface Run {
  name: string;
  docstatus: 0 | 1 | 2;
  status: string;
  approval_status: string | null;
  approved_by: string | null;
  company: string;
  company_bank_account: string;
  iban_masked: string | null;
  execution_date: string;
  currency: string;
  total: number;
  number_of_transfers: number;
  kind: RunKind;
  transit_account: string | null;
  file: { url: string; version: number; message_id: string } | null;
  clearing_journal_entry: string | null;
  groups: RunGroup[];
  preflight: Preflight;
  timeline: TimelineStep[];
  /** Only in the answer of a release: whether the frozen file is a new version. */
  release?: {
    file_regenerated: boolean;
    file_version: number;
    message_id: string;
  };
}

export interface DirectDebitLine {
  row: string;
  customer: string;
  customer_name: string;
  invoice: string;
  amount: number;
  mandate: string | null;
  sequence_type: string | null;
  execution_status: string | null;
  end_to_end_id: string | null;
  return_reason_code: string | null;
  return_journal_entry: string | null;
}

export interface DirectDebitRun {
  name: string;
  docstatus: 0 | 1 | 2;
  collection_date: string;
  total: number;
  bank_account: string | null;
  file: { url: string; version: number; message_id: string } | null;
  lines: DirectDebitLine[];
  checks: { level: "error" | "warning" | "ok"; message: string }[];
}

export interface HubException {
  kind: "returned";
  run: string;
  row: string;
  party: string;
  amount: number;
  reason_code: string | null;
  date: string | null;
}

/** What the return dialog answers with. */
export interface ReturnValues {
  reasonCode: string;
  bankTransaction: string;
  feeAmount: number;
}

// ---- customer payments that went wrong (collections.py)

export type IssueKind = "failed" | "returned" | "at_risk" | "no_follow_up" | "stale" | "waiting";
export type ReasonKind = "soft" | "auth" | "hard" | "dispute" | null;
export type IssueAction = "retry" | "new_link" | "re_present" | "check_status" | "remind" | "open";

export interface IssueReason {
  code: string | null;
  label: string;
  kind: ReasonKind;
  source: string | null;
}

export interface CustomerIssue {
  key: string;
  kind: IssueKind;
  severity: "critical" | "high" | "watch" | "info";
  reference_doctype: "Sales Invoice" | "Sales Order";
  reference_name: string;
  customer: string;
  customer_name: string | null;
  due_date: string | null;
  outstanding_amount: number;
  currency: string;
  occurred_on: string;
  payment_request: string | null;
  payment_request_status: string | null;
  channel: { kind: "card" | "link" | "sepa" | "invoice"; label: string };
  reason: IssueReason | null;
  attempts: number;
  sepa: { run: string; row: string; mandate: string | null } | null;
  next_step: { action: IssueAction; date?: string | null };
  /** Sales Invoices only */
  risk: Risk | null;
  /** who follows it up, and until when it is parked */
  follow_up: FollowUpState;
  /** `no_follow_up` items: when something was last done, if ever */
  last_follow_up?: string | null;
}

export interface CustomerIssues {
  items: CustomerIssue[];
  counts: { failed: number; at_risk: number; pending: number };
}

export interface IssueOption {
  action: IssueAction;
  date?: string | null;
  disabled: string | null;
  recommended: boolean;
}

export interface TimelineEvent {
  on: string;
  kind: "sent" | "failed" | "paid" | "returned" | "presented" | "reminder";
  title: string;
  detail: string | null;
  doctype: string | null;
  name: string | null;
  amount: number | null;
}

export interface CustomerItem {
  reference_doctype: "Sales Invoice" | "Sales Order";
  reference_name: string;
  customer: string;
  customer_name: string | null;
  due_date: string | null;
  outstanding_amount: number;
  currency: string;
  issue: CustomerIssue | null;
  /** open Sales Invoices only */
  risk: Risk | null;
  options: IssueOption[];
  timeline: TimelineEvent[];
  follow_up: FollowUpState;
  notes: Note[];
  hub_actions: HubAction[];
}

// ---- follow up: snooze, owner, notes, history (follow_up.py)

export interface Owner {
  user: string;
  full_name: string;
}

export interface FollowUpState {
  owners: Owner[];
  /** set while the item is snoozed: it comes back on this date */
  snoozed_until: string | null;
  snooze_reason: string | null;
  snoozed_by: string | null;
  /** a failed card payment charged again on this date */
  retry_on: string | null;
  last_action: HubActionKey | null;
  last_action_on: string | null;
}

export interface Note {
  name: string;
  on: string;
  by: string;
  /** HTML, escaped by the server when written from the hub */
  content: string;
}

export type HubActionKey =
  | "payment_recorded"
  | "link_sent"
  | "retried"
  | "retry_scheduled"
  | "retry_cancelled"
  | "retry_failed"
  | "re_presented"
  | "status_checked"
  | "reminder_drafted"
  | "hold_released"
  | "added_to_file"
  | "debit_file_created"
  | "file_approved"
  | "file_released"
  | "return_recorded"
  | "snoozed"
  | "woken"
  | "assigned"
  | "note"
  | "iban_confirmed"
  | "salaries_recorded";

export interface HubAction {
  action: HubActionKey;
  on: string;
  user: string;
  user_name: string;
  details: string | null;
  document_type: string | null;
  document_name: string | null;
}

export interface HistoryRow extends HubAction {
  name: string;
  reference_doctype: string;
  reference_name: string;
  party_type: string | null;
  party: string | null;
  party_name: string | null;
}

/** A page of the history; `next` is the `start` of the next page, null at the end. */
export interface HistoryPage {
  rows: HistoryRow[];
  next: number | null;
}

export type FollowUpDoctype = "Sales Invoice" | "Sales Order" | "Purchase Invoice";
/** what the follow-up form does: make someone the owner, snooze until a date, add a note */
export type FollowUpMode = "assign" | "snooze" | "note";

// ---- needs action (needs_action.py)

export type SupplierActionKind =
  | "transfer_returned"
  | "bank_missing"
  | "overdue"
  | "hold_expired"
  | "discount_ends"
  | "due_soon"
  | "needs_approval"
  | "not_on_statement"
  | "iban_changed"
  | "payroll_unpaid"
  | "expense_claim_unpaid";

export type Severity = "critical" | "high" | "watch";

interface ActionItemBase {
  key: string;
  severity: Severity;
  reference_doctype: string;
  reference_name: string;
  party_type: "Customer" | "Supplier" | "Employee" | null;
  party: string | null;
  party_name: string | null;
  amount: number;
  currency: string | null;
  due_date: string | null;
  days_late: number;
  follow_up: FollowUpState;
  /** `payroll_unpaid` items (the reference is the payroll Journal Entry) */
  payroll: { employees: number; title: string | null } | null;
}

export interface CustomerActionItem extends ActionItemBase {
  side: "customer";
  kind: IssueKind;
  customer: CustomerIssue;
  supplier: null;
  file: null;
  iban: null;
}

/** A supplier IBAN changed in the last 30 days that nobody confirmed (needs_action.iban_details). */
export interface IbanChange {
  bank_account: string;
  supplier: string;
  supplier_name: string;
  /** in full, read to the supplier on the phone: only from get_iban_change (Bank Account read) */
  iban: string | null;
  iban_masked: string;
  previous_iban: string;
  changed_by: string;
  changed_by_name: string;
  changed_on: string;
  /** the files not released yet that pay it */
  orders: string[];
}

export interface SupplierActionItem extends ActionItemBase {
  side: "supplier";
  kind: SupplierActionKind;
  customer: null;
  /** invoice items; null for a file */
  supplier: SupplierItem | null;
  /** file items (`needs_approval`, `not_on_statement`) */
  file: {
    name: string;
    count: number;
    status: string;
    execution_date: string | null;
  } | null;
  /** `iban_changed` items (the reference is the Bank Account) */
  iban: IbanChange | null;
}

export type ActionItem = CustomerActionItem | SupplierActionItem;

// ---- salaries paid outside Dokos (payroll.py)

export interface PayrollLine {
  employee: string;
  employee_name: string;
  /** net pay still open on the payroll entry */
  net_pay: number;
  /** employee advances deducted from it, per advance account */
  deductions: { account: string; amount: number; vouchers: string[] }[];
  deduction: number;
  to_transfer: number;
  /** the bank line of that amount, when one was found */
  bank_transaction: { name: string; date: string } | null;
  /** the salary file (Payment Order) that already pays it, if any */
  payment_order: string | null;
}

export interface PayrollPayment {
  journal_entry: string;
  company: string;
  posting_date: string;
  title: string | null;
  currency: string;
  employees: PayrollLine[];
  total: number;
  /** rows with an employee as party on other accounts: owed to an organisation, not paid here */
  excluded: { account: string; count: number; amount: number }[];
}

export interface RecordedPayroll {
  payment_entries: {
    name: string;
    employee: string;
    employee_name: string;
    amount: number;
    bank_transaction: string | null;
  }[];
  offset_entry: string | null;
}

// ---- expense claims to reimburse (HRMS, expense_claims.py)

export interface ExpenseClaim {
  name: string;
  employee: string;
  employee_name: string;
  posting_date: string;
  amount: number;
  /** the employee's bank account; null when they have none, or several and no default */
  bank_account: string | null;
  days_since: number;
}

export interface ParkedItem {
  key: string;
  reference_doctype: FollowUpDoctype;
  reference_name: string;
  party: string | null;
  party_name: string | null;
  until: string;
  reason: string | null;
  /** parked by a scheduled retry, not a snooze */
  retry: boolean;
  by: string | null;
}

export interface FileInProgress extends RunSummary {
  lane: "pay" | "collect";
}

export interface ActionItems {
  items: ActionItem[];
  tiles: {
    failed: AmountCount;
    risk: AmountCount;
    pending: AmountCount;
    due: AmountCount;
  };
  cash: {
    balance: number;
    expected_in: number;
    due_out: number;
    released: number;
    projected: number;
    until: string;
  };
  files: FileInProgress[];
  parked: ParkedItem[];
  sides: { customers: boolean; suppliers: boolean };
}
