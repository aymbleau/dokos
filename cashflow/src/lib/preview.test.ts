import { describe, expect, it } from "vitest";
import { formatField, previewSections, type MetaField } from "./preview";
import { setLocale } from "./format";

setLocale("en");

const fields: MetaField[] = [
  { fieldname: "customer", fieldtype: "Link", label: "Customer" },
  { fieldname: "is_return", fieldtype: "Check", label: "Is Return" },
  { fieldname: "discount", fieldtype: "Currency", label: "Discount" },
  { fieldname: "make_payment", fieldtype: "Button", label: "Pay" },
  { fieldname: "secret", fieldtype: "Data", label: "Secret", hidden: 1 },
  { fieldname: "totals", fieldtype: "Section Break", label: "Totals" },
  { fieldname: "grand_total", fieldtype: "Currency", label: "Grand Total", options: "currency" },
  { fieldname: "items", fieldtype: "Table", label: "Items", options: "Sales Invoice Item" },
  { fieldname: "empty", fieldtype: "Section Break", label: "Empty" },
  { fieldname: "remarks", fieldtype: "Small Text", label: "Remarks" },
];

const items: MetaField[] = [
  { fieldname: "item_code", fieldtype: "Link", label: "Item", in_list_view: 1 },
  { fieldname: "qty", fieldtype: "Float", label: "Quantity", in_list_view: 1 },
  { fieldname: "description", fieldtype: "Text Editor", label: "Description" },
];

const doc = {
  customer: "Dokos SAS",
  is_return: 0,
  discount: 0,
  make_payment: null,
  secret: "hidden value",
  grand_total: 1234.5,
  currency: "EUR",
  items: [{ item_code: "HOSTING", qty: 2 }],
  remarks: "",
};

describe("previewSections", () => {
  const sections = previewSections(fields, doc, { "Sales Invoice Item": items });

  it("keeps what the record holds and leaves out blanks, zeros, buttons and hidden fields", () => {
    expect(sections[0].fields.map((f) => f.fieldname)).toEqual(["customer"]);
  });

  it("groups fields under their section and drops sections left empty", () => {
    expect(sections.map((s) => s.label)).toEqual(["", "Totals"]);
    expect(sections[1].fields).toEqual([
      { fieldname: "grand_total", label: "Grand Total", value: "€1,234.50" },
    ]);
  });

  it("shows a child table through its list-view columns", () => {
    expect(sections[1].tables[0]).toMatchObject({
      label: "Items",
      columns: [
        { fieldname: "item_code", label: "Item" },
        { fieldname: "qty", label: "Quantity" },
      ],
      rows: [["HOSTING", "2"]],
    });
  });
});

describe("formatField", () => {
  it("reduces rich text to its words", () => {
    const field = { fieldname: "d", fieldtype: "Text Editor" };
    expect(formatField(field, "<p>Hello <img src=x onerror=alert(1)>world</p>", {})).toBe(
      "Hello world",
    );
  });

  it("reads ticks as yes", () => {
    expect(formatField({ fieldname: "c", fieldtype: "Check" }, 1, {})).toBe("Yes");
  });
});
