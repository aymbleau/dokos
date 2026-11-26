let locale = "en-GB";

export function setLocale(value: string | undefined) {
  if (!value) return;
  // frappe boot languages are "fr", "en", "de"... Intl wants a BCP 47 tag
  locale =
    value.length === 2
      ? `${value}-${value === "en" ? "GB" : value.toUpperCase()}`
      : value.replace("_", "-");
}

export function getLocale(): string {
  return locale;
}

type DeskFormatter = (value: number, currency?: string, decimals?: number) => string;

interface DeskNumberFormat {
  frappe?: { boot?: { sysdefaults?: { currency_precision?: string | number } } };
  get_number_format?: (currency?: string) => string;
  get_number_format_info?: (format: string) => { precision: number };
}

/**
 * The decimals of a currency amount, as desk's Currency fields use them: the "Currency Precision"
 * of System Settings, else the precision of the currency's number format. desk's bare
 * `format_currency` would otherwise fall back on the *float* precision (3 on some sites).
 */
function currencyPrecision(currency: string | undefined): number | undefined {
  const desk = window as unknown as DeskNumberFormat;
  const system = Number(desk.frappe?.boot?.sysdefaults?.currency_precision) || 0;
  if (system) return system;
  try {
    if (desk.get_number_format && desk.get_number_format_info) {
      return desk.get_number_format_info(desk.get_number_format(currency)).precision;
    }
  } catch {
    /* outside the desk */
  }
  return undefined;
}

/**
 * Amounts as the desk shows them: its own `format_currency` (number format and symbol
 * position from System Settings / Currency) when the widget runs inside the desk.
 */
export function formatMoney(
  value: number | null | undefined,
  currency: string | null | undefined,
  options: { compact?: boolean } = {}
): string {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return "—";
  const amount = Number(value);
  const desk = (window as unknown as { format_currency?: DeskFormatter }).format_currency;
  if (!options.compact && typeof desk === "function") {
    try {
      return desk(amount, currency || undefined, currencyPrecision(currency || undefined));
    } catch {
      /* fall through to Intl */
    }
  }
  const intl: Intl.NumberFormatOptions = {
    style: "currency",
    currency: currency || "EUR",
  };
  if (options.compact) {
    intl.notation = "compact";
    intl.maximumFractionDigits = 1;
  }
  try {
    return new Intl.NumberFormat(locale, intl).format(amount);
  } catch {
    return `${amount.toFixed(2)} ${currency || ""}`.trim();
  }
}

export function formatNumber(value: number, digits = 0): string {
  try {
    return new Intl.NumberFormat(locale, { maximumFractionDigits: digits }).format(value);
  } catch {
    return String(value);
  }
}

function parseDate(value: string): Date {
  // "YYYY-MM-DD" is parsed as UTC by Date(); build a local date so the day never shifts
  const match = /^(\d{4})-(\d{2})-(\d{2})/.exec(value);
  if (match) return new Date(Number(match[1]), Number(match[2]) - 1, Number(match[3]));
  return new Date(value);
}

export function formatDate(value: string | null | undefined, withYear = false): string {
  if (!value) return "—";
  const date = parseDate(value);
  if (Number.isNaN(date.getTime())) return value;
  const sameYear = date.getFullYear() === new Date().getFullYear();
  try {
    return new Intl.DateTimeFormat(locale, {
      day: "numeric",
      month: "short",
      ...(withYear || !sameYear ? { year: "numeric" } : {}),
    }).format(date);
  } catch {
    return value;
  }
}

export function formatDateTime(value: string | null | undefined): string {
  if (!value) return "—";
  const date = new Date(value.replace(" ", "T"));
  if (Number.isNaN(date.getTime())) return value;
  try {
    return new Intl.DateTimeFormat(locale, {
      day: "numeric",
      month: "short",
      hour: "2-digit",
      minute: "2-digit",
    }).format(date);
  } catch {
    return value;
  }
}

/** Whole days from today to `value` (negative when past). */
export function daysFrom(value: string | null | undefined): number {
  if (!value) return 0;
  const today = new Date();
  today.setHours(0, 0, 0, 0);
  return Math.round((parseDate(value).getTime() - today.getTime()) / 86_400_000);
}

export function todayISO(offsetDays = 0): string {
  const date = new Date();
  date.setDate(date.getDate() + offsetDays);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
}

export function sum<T>(rows: T[], pick: (row: T) => number): number {
  return rows.reduce((total, row) => total + (Number(pick(row)) || 0), 0);
}
