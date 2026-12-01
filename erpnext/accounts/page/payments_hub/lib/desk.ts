import { __ } from "../translation";
import { PAGE_NAME } from "./route";

/** The few desk globals the widget leans on, typed loosely: they are absent in dev mode. */
interface Desk {
  set_route?: (...args: unknown[]) => Promise<void> | void;
  get_route?: () => string[];
  new_doc?: (doctype: string, values?: Record<string, unknown>) => void;
  show_alert?: (message: { message: string; indicator?: string }, seconds?: number) => void;
  app?: {
    sidebar?: {
      item_counts?: { set: (linkType: string, linkTo: string, count: number) => void };
    };
  };
  router?: { on: (event: string, handler: () => void) => void };
  realtime?: {
    on: (event: string, handler: (message: never) => void) => void;
    off: (event: string, handler: (message: never) => void) => void;
  };
  defaults?: { get_user_default?: (key: string) => string | undefined };
  route_options?: Record<string, unknown> | null;
}

export function desk(): Desk | undefined {
  return (window as unknown as { frappe?: Desk }).frappe;
}

export { PAGE_NAME as PAGE };

/** The count beside the hub's link in the desk sidebar. */
export function setSidebarCount(count: number): void {
  desk()?.app?.sidebar?.item_counts?.set("Page", PAGE_NAME, count);
}

export function setRoute(...segments: string[]): void {
  const frappe = desk();
  if (frappe?.set_route) frappe.set_route(...segments);
}

export function getRoute(): string[] {
  return desk()?.get_route?.() || [];
}

export function openForm(doctype: string, name: string): void {
  const frappe = desk();
  if (frappe?.set_route) frappe.set_route("Form", doctype, name);
  else
    window.open(
      `/app/${doctype.toLowerCase().replace(/ /g, "-")}/${encodeURIComponent(name)}`,
      "_blank"
    );
}

export function openList(doctype: string, filters: Record<string, unknown> = {}): void {
  const frappe = desk();
  if (!frappe?.set_route) return;
  frappe.route_options = filters;
  frappe.set_route("List", doctype);
}

export function newDoc(doctype: string, values: Record<string, unknown>): void {
  desk()?.new_doc?.(doctype, values);
}

export type ToastKind = "success" | "error" | "info" | "warning";

const INDICATORS: Record<ToastKind, string> = {
  success: "green",
  error: "red",
  info: "blue",
  warning: "orange",
};

/** The desk's own alert: it lives in a live region the desk already announces. */
export function toast(message: string, kind: ToastKind = "success"): void {
  const frappe = desk();
  if (frappe?.show_alert) frappe.show_alert({ message, indicator: INDICATORS[kind] }, 5);
  // eslint-disable-next-line no-console
  else console.info(`[payments-hub] ${message}`);
}

/** The message of a failed call: `api.ts` rejects with the server's `_server_messages`. */
export function errorMessage(error: unknown, fallback = __("Something went wrong")): string {
  const e = error as { messages?: string[]; message?: string } | null;
  const raw = e?.messages?.length ? e.messages.join(" ") : e?.message || fallback;
  return stripHtml(raw);
}

/** The text of a server message. DOMParser documents are inert: no handler of the markup runs. */
export function stripHtml(html: string): string {
  return new DOMParser().parseFromString(html, "text/html").body.textContent || "";
}

/**
 * Outside a run, a supplier's bank details are fixed on its Bank Account in the desk: the
 * run-row fix (`set_reference_bank_details`) needs a Payment Order row to attach them to.
 */
export function openBankDetails(supplier: string, bankAccount: string | null | undefined): void {
  if (bankAccount) openForm("Bank Account", bankAccount);
  else
    newDoc("Bank Account", {
      party_type: "Supplier",
      party: supplier,
      is_company_account: 0,
    });
}
