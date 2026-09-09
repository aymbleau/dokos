let locale = "fr-FR";

export function setLocale(value: string | undefined) {
  if (!value) return;
  // frappe boot languages are "fr", "en", "de"... Intl wants a BCP 47 tag
  locale =
    value.length === 2
      ? `${value}-${value === "en" ? "GB" : value.toUpperCase()}`
      : value.replace("_", "-");
}

export function formatMoney(
  value: number | null | undefined,
  currency: string,
  compact = false,
): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  const options: Intl.NumberFormatOptions = {
    style: "currency",
    currency: currency || "EUR",
    maximumFractionDigits: 0,
    minimumFractionDigits: 0,
  };
  if (compact) {
    options.notation = "compact";
    options.maximumFractionDigits = 1;
  }
  try {
    return new Intl.NumberFormat(locale, options).format(value);
  } catch {
    return `${Math.round(value)} ${currency}`;
  }
}

export function formatSigned(value: number, currency: string): string {
  const text = formatMoney(Math.abs(value), currency);
  return value < 0 ? `−${text}` : value > 0 ? `+${text}` : text;
}

export function formatPercent(ratio: number | null): string {
  if (ratio === null || !Number.isFinite(ratio)) return "";
  return `${Math.round(ratio * 100)} %`;
}

export function formatDate(value: string): string {
  try {
    return new Intl.DateTimeFormat(locale, {
      day: "numeric",
      month: "short",
    }).format(new Date(value));
  } catch {
    return value;
  }
}

export function formatMonths(months: number | null): string {
  if (months === null || !Number.isFinite(months)) return "—";
  if (months > 60) return "> 5 ans";
  return new Intl.NumberFormat(locale, { maximumFractionDigits: 1 }).format(
    months,
  );
}

/** Feed-vs-ledger differences under one currency unit are rounding noise, not a backlog. */
export const LEDGER_DELTA_TOLERANCE = 1;

/** Does the bank-side cash position meaningfully differ from the ledger? */
export function isLedgerDrift(delta: number | null | undefined): boolean {
  return (
    typeof delta === "number" &&
    Number.isFinite(delta) &&
    Math.abs(delta) > LEDGER_DELTA_TOLERANCE
  );
}
