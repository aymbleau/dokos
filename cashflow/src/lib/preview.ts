import { getLocale } from "./format";

/**
 * What a document preview shows: its meta's sections, each with the fields that hold
 * something, as plain text. Kept free of Vue so the rules can be unit-tested.
 *
 * Plain text on purpose: rich-text fields are reduced to their words, so nothing a
 * record holds is ever injected into the page as html.
 */

export interface MetaField {
  fieldname: string;
  fieldtype: string;
  label?: string;
  options?: string;
  hidden?: 0 | 1 | boolean;
  in_list_view?: 0 | 1 | boolean;
}

export interface PreviewField {
  fieldname: string;
  label: string;
  value: string;
}

export interface PreviewTable {
  fieldname: string;
  label: string;
  columns: { fieldname: string; label: string }[];
  rows: string[][];
}

export interface PreviewSection {
  label: string;
  fields: PreviewField[];
  tables: PreviewTable[];
}

const LAYOUT = new Set(["Section Break", "Column Break", "Tab Break", "Fold"]);
/** Actions, desk-rendered html and secrets: nothing a preview can show. */
const SKIPPED = new Set(["Button", "HTML", "Password", "Image", "Heading", "Geolocation"]);
const TABLES = new Set(["Table", "Table MultiSelect"]);
const RICH_TEXT = new Set(["Text Editor", "HTML Editor", "Markdown Editor"]);

const NUMBERS = new Set(["Currency", "Float", "Int", "Percent", "Check"]);

/** Empty, or an unticked box or a zero: a preview lists what a record holds, not its defaults. */
function isBlank(value: unknown, fieldtype = ""): boolean {
  if (NUMBERS.has(fieldtype) && !Number(value)) return true;
  return (
    value === null ||
    value === undefined ||
    value === "" ||
    (Array.isArray(value) && value.length === 0)
  );
}

/** Rich text as its words: parsed into an inert document, never rendered. */
function toText(html: string): string {
  if (typeof DOMParser === "undefined") return html.replace(/<[^>]*>/g, " ").replace(/\s+/g, " ").trim();
  const text = new DOMParser().parseFromString(html, "text/html").body.textContent || "";
  return text.replace(/\s+/g, " ").trim();
}

export function formatField(
  field: MetaField,
  value: unknown,
  doc: Record<string, unknown>,
  translate: (text: string) => string = (text) => text,
): string {
  const locale = getLocale();
  switch (field.fieldtype) {
    case "Check":
      return value ? translate("Yes") : translate("No");
    case "Currency": {
      // `options` names the field holding the currency, or is the currency itself
      const currency =
        (field.options && (doc[field.options] as string)) ||
        (field.options && /^[A-Z]{3}$/.test(field.options) ? field.options : "") ||
        (doc.currency as string) ||
        "";
      try {
        return new Intl.NumberFormat(locale, {
          ...(currency ? { style: "currency", currency } : {}),
          minimumFractionDigits: 2,
          maximumFractionDigits: 2,
        }).format(Number(value));
      } catch {
        return String(value);
      }
    }
    case "Float":
    case "Int":
      return new Intl.NumberFormat(locale).format(Number(value));
    case "Percent":
      return `${new Intl.NumberFormat(locale).format(Number(value))} %`;
    case "Date":
    case "Datetime": {
      const date = new Date(String(value).replace(" ", "T"));
      if (Number.isNaN(date.getTime())) return String(value);
      return new Intl.DateTimeFormat(locale, {
        dateStyle: "medium",
        ...(field.fieldtype === "Datetime" ? { timeStyle: "short" } : {}),
      }).format(date);
    }
    default:
      return RICH_TEXT.has(field.fieldtype) ? toText(String(value)) : String(value);
  }
}

export function previewSections(
  fields: MetaField[],
  doc: Record<string, unknown>,
  childFields: Record<string, MetaField[]> = {},
  translate: (text: string) => string = (text) => text,
): PreviewSection[] {
  const sections: PreviewSection[] = [{ label: "", fields: [], tables: [] }];
  const label = (field: MetaField) => translate(field.label || field.fieldname);

  for (const field of fields) {
    if (field.fieldtype === "Section Break" || field.fieldtype === "Tab Break") {
      sections.push({ label: field.label ? translate(field.label) : "", fields: [], tables: [] });
      continue;
    }
    if (LAYOUT.has(field.fieldtype) || SKIPPED.has(field.fieldtype) || field.hidden) continue;
    const value = doc[field.fieldname];
    if (isBlank(value, field.fieldtype)) continue;
    const section = sections[sections.length - 1];

    if (TABLES.has(field.fieldtype)) {
      const child = (childFields[field.options || ""] || []).filter(
        (column) => !LAYOUT.has(column.fieldtype) && !SKIPPED.has(column.fieldtype) && !column.hidden,
      );
      const listed = child.filter((column) => column.in_list_view);
      const columns = (listed.length ? listed : child).slice(0, 5);
      section.tables.push({
        fieldname: field.fieldname,
        label: label(field),
        columns: columns.map((column) => ({ fieldname: column.fieldname, label: label(column) })),
        rows: (value as Record<string, unknown>[]).map((row) =>
          columns.map((column) =>
            isBlank(row[column.fieldname], column.fieldtype)
              ? ""
              : formatField(column, row[column.fieldname], { ...doc, ...row }, translate),
          ),
        ),
      });
      continue;
    }
    section.fields.push({
      fieldname: field.fieldname,
      label: label(field),
      value: formatField(field, value, doc, translate),
    });
  }
  return sections.filter((section) => section.fields.length || section.tables.length);
}
