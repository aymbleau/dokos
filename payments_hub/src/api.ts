import { frappeRequest } from "frappe-ui";
import type {
  CollectOverview,
  DirectDebitRun,
  HubContext,
  HubException,
  Payable,
  PayOverview,
  Receivable,
  Run,
  RunSummary,
} from "./types";
import type { Lane } from "./lib/route";

const BASE = "erpnext.accounts.payments_hub.api";

function request<T>(url: string, params: Record<string, unknown>): Promise<T> {
  // drop the unset optional arguments: the server's defaults apply
  const clean = Object.fromEntries(
    Object.entries(params).filter(([, value]) => value !== undefined && value !== null && value !== ""),
  );
  return frappeRequest({ url, method: "POST", params: clean }) as Promise<T>;
}

function call<T>(method: string, params: Record<string, unknown> = {}): Promise<T> {
  return request<T>(`/api/method/${BASE}.${method}`, params);
}

export const api = {
  getContext: (company?: string) => call<HubContext>("get_context", { company }),

  // ---- pay
  getPayOverview: (company: string, bankAccount?: string | null) =>
    call<PayOverview>("get_pay_overview", { company, bank_account: bankAccount }),
  getPayables: (company: string, filters: { dueBefore?: string; supplier?: string } = {}) =>
    call<Payable[]>("get_payables", {
      company,
      due_before: filters.dueBefore,
      supplier: filters.supplier,
    }),
  listRuns: (company: string, lane: Lane, limit?: number) =>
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
  getExceptions: (company: string, lane: Lane) =>
    call<HubException[]>("get_exceptions", { company, lane }),

  // ---- collect
  getCollectOverview: (company: string) => call<CollectOverview>("get_collect_overview", { company }),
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
    values: { reasonCode?: string; bankTransaction?: string; feeAmount?: number },
  ) =>
    call<DirectDebitRun>("record_direct_debit_run_return", {
      name,
      row,
      reason_code: values.reasonCode,
      bank_transaction: values.bankTransaction,
      fee_amount: values.feeAmount,
    }),
  sendPaymentLink: (salesInvoice: string) =>
    call<{ payment_request: string }>("send_payment_link", { sales_invoice: salesInvoice }),
  createReminder: (salesInvoice: string) =>
    call<{ dunning: string }>("create_reminder", { sales_invoice: salesInvoice }),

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
      },
    ),
  /** The rows of a Payment Order, to turn a check's row idx into the row name. */
  getOrderReferences: (name: string) =>
    request<{ references: { name: string; idx: number; supplier: string | null; bank_account: string | null }[] }>(
      "/api/method/frappe.client.get",
      { doctype: "Payment Order", name },
    ),
};
