import { frappeRequest } from "frappe-ui";
import type { CellDetails, Filters, Forecast } from "./types";

const BASE = "erpnext.accounts.cash_flow_forecast.api";

function call<T>(method: string, params: Record<string, unknown>): Promise<T> {
  return frappeRequest({
    url: `/api/method/${BASE}.${method}`,
    method: "POST",
    params,
  }) as Promise<T>;
}

export const api = {
  getForecast: (filters: Filters) =>
    call<Forecast>("get_forecast", { filters }),
  getCellDetails: (
    filters: Filters,
    flow: string,
    periodKey: string,
    category: string | null,
  ) =>
    call<CellDetails>("get_cell_details", {
      filters,
      flow,
      period_key: periodKey,
      category,
    }),
  saveCell: (
    filters: Filters,
    category: string,
    periodKey: string,
    amount: number,
    propagate: boolean,
    precedence: string,
  ) =>
    call<string>("save_cell", {
      filters,
      category,
      period_key: periodKey,
      amount,
      propagate: propagate ? 1 : 0,
      precedence,
    }),
  applyGenerator: (
    filters: Filters,
    category: string,
    entryType: string,
    historyPeriods: number,
    growthRate: number,
    precedence: string,
  ) =>
    call<string>("apply_generator", {
      filters,
      category,
      entry_type: entryType,
      history_periods: historyPeriods,
      growth_rate: growthRate,
      precedence,
    }),
  removeGeneratedEntries: (filters: Filters, category: string) =>
    call<number>("remove_generated_entries", { filters, category }),
  setAllocation: (bankTransaction: string, category: string | null) =>
    call<unknown>("set_cash_flow_allocation", {
      bank_transaction: bankTransaction,
      category,
    }),
  setAllocationsBulk: (names: string[], category: string | null) =>
    call<number>("set_cash_flow_allocations_bulk", {
      bank_transactions: names,
      category,
    }),
  createEntry: (doc: Record<string, unknown>) =>
    frappeRequest({
      url: "/api/method/frappe.client.insert",
      method: "POST",
      params: { doc: { doctype: "Cash Flow Forecast Entry", ...doc } },
    }) as Promise<{ name: string }>,
  deleteEntry: (name: string) =>
    frappeRequest({
      url: "/api/method/frappe.client.delete",
      method: "POST",
      params: { doctype: "Cash Flow Forecast Entry", name },
    }),
  getRecurringProposals: (company: string) =>
    call<{ count: number }>("get_recurring_pattern_proposals", { company }),
  getScenarios: (company: string) =>
    frappeRequest({
      url: "/api/method/frappe.client.get_list",
      method: "POST",
      params: {
        doctype: "Cash Flow Forecast Scenario",
        fields: ["name", "company", "minimum_cash_threshold"],
        filters: [["company", "in", [company, ""]]],
        limit_page_length: 50,
      },
    }) as Promise<
      { name: string; company: string | null; minimum_cash_threshold: number }[]
    >,
};
