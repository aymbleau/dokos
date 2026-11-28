import type {
  ActionItems,
  CollectOverview,
  CustomerIssues,
  CustomerItem,
  DirectDebitRun,
  FollowUpDoctype,
  FollowUpState,
  HistoryPage,
  HubContext,
  HubException,
  IbanChange,
  ExpenseClaim,
  PayrollPayment,
  RecordedPayroll,
  OpenInvoice,
  Payable,
  PaymentType,
  RecordedPayments,
  Remainder,
  SupplierItem,
  PayOverview,
  Receivable,
  Run,
  RunSummary,
} from "./types";
import type { PayView, RunLane } from "./lib/route";

const BASE = "erpnext.accounts.payments_hub.api";

/** A failed call: `messages` holds the server's `_server_messages`, as `errorMessage` reads them. */
export class RequestError extends Error {
  messages: string[];
  excType: string | null;

  constructor(message: string, messages: string[], excType: string | null) {
    super(message);
    this.messages = messages;
    this.excType = excType;
  }
}

function serverMessages(raw: unknown): string[] {
  if (typeof raw !== "string") return [];
  try {
    return (JSON.parse(raw) as string[])
      .map((entry) => {
        try {
          const parsed = JSON.parse(entry);
          return typeof parsed === "string" ? parsed : parsed.message || "";
        } catch {
          return entry;
        }
      })
      .filter(Boolean);
  } catch {
    return [];
  }
}

// @dokos: a plain fetch rather than frappe-ui's frappeRequest. Every page island on the bench shares
// one frappe-ui chunk, so configuring its resource fetcher here would change it for all of them.
async function request<T>(url: string, params: Record<string, unknown>): Promise<T> {
  // drop the unset optional arguments: the server's defaults apply
  const clean = Object.fromEntries(
    Object.entries(params).filter(
      ([, value]) => value !== undefined && value !== null && value !== ""
    )
  );
  const csrfToken = (window as unknown as { frappe?: { csrf_token?: string } }).frappe?.csrf_token;
  const response = await fetch(url, {
    method: "POST",
    headers: {
      Accept: "application/json",
      "Content-Type": "application/json; charset=utf-8",
      ...(csrfToken ? { "X-Frappe-CSRF-Token": csrfToken } : {}),
    },
    body: JSON.stringify(clean),
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok || data.exc) {
    const messages = serverMessages(data._server_messages);
    throw new RequestError(
      messages[0] || data.exception || response.statusText,
      messages,
      data.exc_type || null
    );
  }
  return data.message as T;
}

function call<T>(method: string, params: Record<string, unknown> = {}): Promise<T> {
  return request<T>(`/api/method/${BASE}.${method}`, params);
}

export const api = {
  getContext: (company?: string) => call<HubContext>("get_context", { company }),

  // ---- needs action, follow up, history
  getActionItems: (company: string) => call<ActionItems>("get_action_items", { company }),
  snooze: (doctype: FollowUpDoctype, name: string, until: string, reason: string) =>
    call<FollowUpState>("snooze", {
      reference_doctype: doctype,
      reference_name: name,
      until,
      reason,
    }),
  wake: (doctype: FollowUpDoctype, name: string) =>
    call<FollowUpState>("wake", {
      reference_doctype: doctype,
      reference_name: name,
    }),
  assign: (doctype: FollowUpDoctype, name: string, user: string, note?: string) =>
    call<FollowUpState>("assign", {
      reference_doctype: doctype,
      reference_name: name,
      user,
      note,
    }),
  searchOwners: (txt: string) => call<{ value: string; label: string }[]>("search_owners", { txt }),
  addNote: (doctype: FollowUpDoctype, name: string, text: string) =>
    call<{ comment: string }>("add_note", {
      reference_doctype: doctype,
      reference_name: name,
      text,
    }),
  getHistory: (
    company: string,
    filters: {
      start?: number;
      limit?: number;
      user?: string;
      search?: string;
    } = {}
  ) => call<HistoryPage>("get_history", { company, ...filters }),
  setDigest: (enabled: boolean) =>
    call<{ digest: boolean }>("set_digest", { enabled: enabled ? 1 : 0 }),
  scheduleRetry: (paymentRequest: string, on: string) =>
    call<{
      retry_on?: string;
      retried?: { payment_request: string; status: string };
    }>("schedule_retry", {
      payment_request: paymentRequest,
      on,
    }),
  cancelRetry: (doctype: FollowUpDoctype, name: string) =>
    call<Record<string, never>>("cancel_retry", {
      reference_doctype: doctype,
      reference_name: name,
    }),

  // ---- pay
  getPayOverview: (company: string, bankAccount?: string | null) =>
    call<PayOverview>("get_pay_overview", {
      company,
      bank_account: bankAccount,
    }),
  getPayables: (company: string, filters: { dueBefore?: string; supplier?: string } = {}) =>
    call<Payable[]>("get_payables", {
      company,
      due_before: filters.dueBefore,
      supplier: filters.supplier,
    }),
  getSupplierItems: (
    company: string,
    view: PayView,
    filters: { dueBefore?: string; supplier?: string } = {}
  ) =>
    call<SupplierItem[]>("get_supplier_items", {
      company,
      view,
      due_before: filters.dueBefore,
      supplier: filters.supplier,
    }),
  releaseHold: (purchaseInvoice: string) =>
    call<{ name: string }>("release_hold", {
      purchase_invoice: purchaseInvoice,
    }),

  // ---- pay / record payment dialog
  getOpenInvoices: (args: {
    company: string;
    paymentType: PaymentType;
    invoices?: string[];
    party?: string;
    postingDate?: string;
  }) =>
    call<OpenInvoice[]>("get_open_invoices", {
      company: args.company,
      payment_type: args.paymentType,
      invoices: args.invoices?.length ? args.invoices : undefined,
      party: args.party,
      posting_date: args.postingDate,
    }),
  recordPayments: (args: {
    company: string;
    paymentType: PaymentType;
    bankAccount: string;
    postingDate: string;
    modeOfPayment?: string;
    referenceNo?: string;
    referenceDate?: string;
    submit: boolean;
    invoices: { name: string; amount: number; remainder: Remainder }[];
  }) =>
    call<RecordedPayments>("record_payments", {
      company: args.company,
      payment_type: args.paymentType,
      bank_account: args.bankAccount,
      posting_date: args.postingDate,
      mode_of_payment: args.modeOfPayment,
      reference_no: args.referenceNo,
      reference_date: args.referenceDate,
      submit: args.submit ? 1 : 0,
      invoices: args.invoices,
    }),
  /** The desk's own link search, as a Link field uses it: it applies the user's permissions. */
  searchParties: (doctype: "Supplier" | "Customer", txt: string) =>
    request<{ value: string; description?: string; label?: string }[]>(
      "/api/method/frappe.desk.search.search_link",
      { doctype, txt, page_length: 10 }
    ),
  listRuns: (company: string, lane: RunLane, limit?: number) =>
    call<RunSummary[]>("list_runs", { company, lane, limit }),
  createOrExtendRun: (args: {
    company: string;
    companyBankAccount: string;
    executionDate: string;
    invoices: string[];
    paymentOrder?: string | null;
  }) =>
    call<{ name: string }>("create_or_extend_run", {
      company: args.company,
      company_bank_account: args.companyBankAccount,
      execution_date: args.executionDate,
      invoices: args.invoices,
      payment_order: args.paymentOrder,
    }),
  getRun: (name: string) => call<Run>("get_run", { name }),
  removeRunLine: (name: string, row: string) => call<Run>("remove_run_line", { name, row }),
  updateRun: (name: string, values: { executionDate?: string; companyBankAccount?: string }) =>
    call<Run>("update_run", {
      name,
      execution_date: values.executionDate,
      company_bank_account: values.companyBankAccount,
    }),
  submitRun: (name: string) => call<Run>("submit_run", { name }),
  approveRun: (name: string) => call<Run>("approve_run", { name }),
  getPayrollPayment: (journalEntry: string, bankAccount: string | null) =>
    call<PayrollPayment>("get_payroll_payment", {
      journal_entry: journalEntry,
      bank_account: bankAccount,
    }),
  recordPayrollPayments: (values: {
    journalEntry: string;
    bankAccount: string;
    postingDate: string;
    employees: string[];
    modeOfPayment: string | null;
    reconcile: boolean;
  }) =>
    call<RecordedPayroll>("record_payroll_payments", {
      journal_entry: values.journalEntry,
      bank_account: values.bankAccount,
      posting_date: values.postingDate,
      employees: JSON.stringify(values.employees),
      mode_of_payment: values.modeOfPayment,
      reconcile: values.reconcile ? 1 : 0,
    }),
  createSalaryRun: (values: {
    journalEntry: string;
    companyBankAccount: string;
    executionDate: string;
    employees: string[];
  }) =>
    call<{ name: string }>("create_salary_run", {
      journal_entry: values.journalEntry,
      company_bank_account: values.companyBankAccount,
      execution_date: values.executionDate,
      employees: JSON.stringify(values.employees),
    }),
  getExpenseClaims: (company: string) => call<ExpenseClaim[]>("get_expense_claims", { company }),
  createExpenseClaimRun: (values: {
    company: string;
    claims: string[];
    companyBankAccount: string;
    executionDate: string;
  }) =>
    call<{ name: string }>("create_expense_claim_run", {
      company: values.company,
      claims: JSON.stringify(values.claims),
      company_bank_account: values.companyBankAccount,
      execution_date: values.executionDate,
    }),
  getIbanChange: (bankAccount: string) =>
    call<IbanChange | null>("get_iban_change", { bank_account: bankAccount }),
  confirmIban: (bankAccount: string, iban: string) =>
    call<{ bank_account: string; confirmed: boolean }>("confirm_iban", {
      bank_account: bankAccount,
      iban,
    }),
  generateRunFile: (name: string) => call<Run>("generate_run_file", { name }),
  releaseRun: (name: string) => call<Run>("release_run", { name }),
  cancelRunRelease: (name: string) => call<Run>("cancel_run_release", { name }),
  recordRunReturn: (name: string, row: string, reasonCode?: string, bankTransaction?: string) =>
    call<Run>("record_run_return", {
      name,
      row,
      reason_code: reasonCode,
      bank_transaction: bankTransaction,
    }),
  getExceptions: (company: string, lane: RunLane) =>
    call<HubException[]>("get_exceptions", { company, lane }),

  // ---- collect
  getCollectOverview: (company: string) =>
    call<CollectOverview>("get_collect_overview", { company }),
  getReceivables: (company: string) => call<Receivable[]>("get_receivables", { company }),
  createDirectDebitRun: (company: string, invoices: string[], collectionDate: string) =>
    call<{ name: string }>("create_direct_debit_run", {
      company,
      invoices,
      collection_date: collectionDate,
    }),
  getDirectDebitRun: (name: string) => call<DirectDebitRun>("get_direct_debit_run", { name }),
  releaseDirectDebitRun: (name: string) =>
    call<DirectDebitRun>("release_direct_debit_run", { name }),
  recordDirectDebitRunReturn: (
    name: string,
    row: string,
    values: {
      reasonCode?: string;
      bankTransaction?: string;
      feeAmount?: number;
    }
  ) =>
    call<DirectDebitRun>("record_direct_debit_run_return", {
      name,
      row,
      reason_code: values.reasonCode,
      bank_transaction: values.bankTransaction,
      fee_amount: values.feeAmount,
    }),
  getCustomerIssues: (company: string) => call<CustomerIssues>("get_customer_issues", { company }),
  getCustomerItem: (doctype: string, name: string) =>
    call<CustomerItem>("get_customer_item", {
      reference_doctype: doctype,
      reference_name: name,
    }),
  sendNewPaymentLink: (doctype: string, name: string) =>
    call<{ payment_request: string }>("send_new_payment_link", {
      reference_doctype: doctype,
      reference_name: name,
    }),
  retryPayment: (paymentRequest: string) =>
    call<{ payment_request: string; status: string }>("retry_payment", {
      payment_request: paymentRequest,
    }),
  rePresentDebit: (salesInvoice: string, collectionDate: string) =>
    call<{ name: string }>("re_present_debit", {
      sales_invoice: salesInvoice,
      collection_date: collectionDate,
    }),
  refreshPaymentStatus: (paymentRequest: string) =>
    call<{ status: string }>("refresh_payment_status", {
      payment_request: paymentRequest,
    }),
  sendPaymentLink: (salesInvoice: string) =>
    call<{ payment_request: string }>("send_payment_link", {
      sales_invoice: salesInvoice,
    }),
  createReminder: (salesInvoice: string) =>
    call<{ dunning: string }>("create_reminder", {
      sales_invoice: salesInvoice,
    }),

  // ---- existing endpoints
  setReferenceBankDetails: (args: {
    paymentOrder: string;
    referenceRow: string;
    iban: string;
    bic?: string;
    bank?: string;
  }) =>
    request<string>(
      "/api/method/erpnext.accounts.doctype.payment_order.payment_order.set_reference_bank_details",
      {
        payment_order: args.paymentOrder,
        reference_row: args.referenceRow,
        iban: args.iban,
        bic: args.bic,
        bank: args.bank,
      }
    ),
  /** The rows of a Payment Order, to turn a check's row idx into the row name. */
  getOrderReferences: (name: string) =>
    request<{
      references: {
        name: string;
        idx: number;
        supplier: string | null;
        bank_account: string | null;
      }[];
    }>("/api/method/frappe.client.get", { doctype: "Payment Order", name }),
};
