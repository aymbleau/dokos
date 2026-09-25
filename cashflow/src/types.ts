export type Band = "past" | "current" | "future";
export type Flow = "Inflow" | "Outflow" | "Transfer";
export type RowType =
  | "opening"
  | "section"
  | "category"
  | "uncategorised"
  | "total"
  | "net"
  | "closing";
export type Granularity = "Daily" | "Weekly" | "Monthly" | "Quarterly";
export type Mode = "committed" | "order_book";

export interface Cell {
  actual: number;
  forecast: number;
  count: number;
}

export interface Period {
  key: string;
  label: string;
  band: Band;
  from_date: string;
  to_date: string;
}

export interface Row {
  id: string;
  type: RowType;
  label: string;
  flow: Flow | null;
  category: string | null;
  indent: number;
  is_group: boolean;
  color: string | null;
  cells: Record<string, Cell>;
  threshold_breaches?: string[];
}

export interface ChartPoint {
  key: string;
  label: string;
  band: Band;
  inflow_actual: number;
  inflow_forecast: number;
  outflow_actual: number;
  outflow_forecast: number;
  balance: number;
}

export interface Kpis {
  opening_balance: number;
  closing_balance: number;
  lowest_balance: number;
  lowest_balance_period: string;
  lowest_balance_key: string;
  average_net_flow: number;
  runway_months: number | null;
  customer_delay_days: number;
  supplier_delay_days: number;
  uncategorised_count: number;
  alert_count: number;
}

export type BalanceSource = "feed" | "synced_balance" | "ledger" | "mixed";

export interface OpeningAccount {
  bank_account: string;
  account: string | null;
  balance: number;
  /** null when several bank accounts share this GL account: only the aggregate means anything */
  ledger_balance: number | null;
  ledger_delta: number | null;
  shares_account: boolean;
  balance_source: BalanceSource;
  balance_date: string | null;
}

/** Cash position today: the bank side, the ledger side and the drift between them. */
export interface Opening {
  total: number;
  by_account: Record<string, number>;
  ledger_balance: number;
  ledger_delta: number;
  /** the drift is rounding noise (server-side tolerance) */
  ledger_matches: boolean;
  balance_source: BalanceSource;
  accounts: OpeningAccount[];
}

export interface Alert {
  period: string;
  key: string;
  balance: number;
  threshold: number;
}

export interface BankAccount {
  name: string;
  account_name: string;
  bank: string;
  account: string;
  bank_account_no?: string;
  iban?: string;
  balance: number;
  has_feed: boolean;
}

export interface Category {
  name: string;
  parent: string;
  flow: Flow;
  is_group: 0 | 1;
  color: string | null;
  sort_order: number;
  indent: number;
  forecast_source: string;
}

export interface Settings {
  default_horizon_months: number;
  default_history_months: number;
  default_granularity: Granularity;
  default_mode: "Committed" | "Order Book";
  alert_role: string;
}

export interface DiagnosticDetail {
  label: string;
  amount: number | null;
  route?: string;
  /** the record behind `route`, which the widget previews instead of leaving the page */
  doctype?: string;
  name?: string;
}

export interface DiagnosticAction {
  label: string;
  route?: string;
  /** a list of this doctype, previewed in the widget, filtered on the company */
  doctype?: string;
  method?: string;
  args?: Record<string, unknown>;
}

/** Why a figure on the page should not be trusted, and what fixes it. */
export interface Diagnostic {
  code: string;
  severity: "critical" | "warning" | "info";
  title: string;
  message: string;
  amount: number | null;
  count: number;
  action: DiagnosticAction | null;
  details: DiagnosticDetail[];
  more: number;
}

export interface Forecast {
  rows: Row[];
  periods: Period[];
  chart: { points: ChartPoint[]; threshold: number; today_balance: number };
  kpis: Kpis;
  alerts: Alert[];
  currency: string;
  opening: Opening;
  opening_at_start: number;
  closing_balances: Record<string, number>;
  threshold: number;
  threshold_breaches: string[];
  mode: Mode;
  granularity: Granularity;
  today: string;
  categories: Category[];
  settings: Settings;
  accounts: BankAccount[];
  diagnostics: Diagnostic[];
  compare?: {
    scenario: string;
    chart: Forecast["chart"];
    closing_balances: Record<string, number>;
    kpis: Kpis;
    alerts: Alert[];
  };
}

export interface Filters {
  company: string;
  bank_accounts: string[] | null;
  granularity: Granularity;
  history_months: number;
  horizon_months: number;
  mode: Mode;
  scenario: string | null;
  compare_scenario: string | null;
}

export interface ForecastItem {
  date: string;
  amount: number;
  party: string | null;
  voucher_type: string | null;
  voucher_no: string | null;
  confidence: number;
  category: string | null;
  account: string | null;
  floor: boolean;
  source: string | null;
  meta: Record<string, any>;
}

export interface ActualTransaction {
  name: string;
  date: string;
  description: string | null;
  bank_account: string;
  party_type: string | null;
  party: string | null;
  status: string;
  bank_category: string | null;
  cash_flow_category: string | null;
  cash_flow_provenance: string | null;
  amount: number;
  provenance: string | null;
  account: string | null;
  voucher_type: string | null;
  voucher_no: string | null;
}

export interface CellDetails {
  period: { key: string; label: string; band: Band };
  items: ForecastItem[];
  transactions: ActualTransaction[];
  reconciliation_link: string;
}
