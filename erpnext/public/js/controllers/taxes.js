/**
 * @typedef {object} TaxesAndCharges
 * @property {string} charge_type
 * @property {string} row_id
 * @property {string} account_head
 * @property {string} description
 * @property {string} included_in_print_rate
 * @property {string} included_in_paid_amount
 * @property {string} accounting_dimensions_section
 * @property {string} cost_center
 * @property {string} rate
 * @property {string} account_currency
 * @property {string} tax_amount
 * @property {string} total
 * @property {string} tax_amount_after_discount_amount
 * @property {string} base_tax_amount
 * @property {string} base_total
 * @property {string} base_tax_amount_after_discount_amount
 * @property {string} item_wise_tax_detail
 * @property {string} dont_recompute_tax
 */

export const TaxesTableUI = erpnext.TaxesTableUI = class TaxesTableUI {
  constructor({ frm }) {
    // setup(frm) {
    //   frm._taxes_table_ui = new TaxesTableUI(frm);
    // }
    this.frm = frm;
    setTimeout(() => frm.fields_dict.taxes_section.wrapper[0].scrollIntoView(), 1000);
  }

  trigger() {
    // Call this function when the `taxes` table changes and in `refresh`
    console.log("Trigger");
    this.renderTable();
  }

  /** @type {HTMLDivElement} */
  get wrapper() {
    return this.frm?.fields_dict.taxes_html?.$wrapper.get(0);
  }

  getTaxesAndCharges() {
    return this.frm.doc.taxes;
  }

  async renderTable() {
    if (!this.wrapper) return;
    const div = document.createElement("div");
    this.wrapper.innerHTML = "";
    this.wrapper.append(div);

    /** @type {TaxesAndCharges[]} */
    const taxes = this.getTaxesAndCharges();

    const rows = [];
    const allAccounts = new Set(taxes.map(x => x.account_head));
    for (const tax of taxes) {
      rows.push(new TaxesTableUiRow(tax));
    }

    for (const row of rows) {
      div.append(row.render());
    }

    const availableTemplates = await this.allTaxesAndChargesTemplates();
    const templateSelector = document.createElement("div");
    div.append(templateSelector);
    templateSelector.classList.add("row", "mt-2", "p-2", "rounded");
    templateSelector.style.gap = "0.5em";
    templateSelector.append("Ajouter un modèle de taxes et frais :");

    for (const template of availableTemplates) {
      const btn = document.createElement("button");
      btn.classList.add("btn", "btn-default", "rounded-pill");
      btn.style.fontSize = "0.9em";
      btn.style.padding = "0.25em 0.5em";
      btn.style.lineHeight = "1";
      btn.textContent = template.name;
      btn.addEventListener("click", async () => {
        const templateDoc = await frappe.db.get_doc("Sales Taxes and Charges Template", template.name);
        for (const tax of templateDoc.taxes) {
          const row = this.frm.add_child("taxes");
          // Object.assign(row, pick(tax, TAX_TEMPLATE_KEYS));
          frappe.model.set_value(row.doctype, row.name, pick(tax, TAX_TEMPLATE_KEYS));
          // this.frm.set_value("taxes_and_charges", template.name);
        }
        this.frm.refresh_field("taxes");
      });
      templateSelector.append(btn);
    }

    const pre = document.createElement("pre");
    pre.append(JSON.stringify(availableTemplates));
    pre.append(JSON.stringify(taxes));
    div.append(pre);
  }

  async allTaxesAndChargesTemplates() {
    // TODO: be careful with caching
    return await frappe.db.get_list(
      "Sales Taxes and Charges Template",
      {
        filters: {
          company: this.frm.doc.company,
          is_default: 0,
          disabled: 0,
        },
      },
    );
  }
}

class TaxesTableUiRow {
  constructor(/** @type {TaxesAndCharges} */ taxRow) {
    this.tax = taxRow;
  }

  render() {
    const div = document.createElement("div");
    div.classList.add("flex", "border", "p-2");
    div.style.gap = "0.5em";

    const isAmountWrite = this.tax.charge_type == "Actual";
    const isAmountReadOnly = this.tax.charge_type != "Actual";
    const isRateWrite = false; // this.tax.charge_type != "Actual";
    const isReadOnly = false;
    const isItemVAT = this.tax.rate == 0;
    const isVAT = this.tax.account_head.startsWith("445");

    if (isRateWrite) {
      const controlWrapper = document.createElement("div");
      controlWrapper.style.width = "150px";
      div.append(controlWrapper);
      const control = frappe.ui.form.make_control({
        parent: controlWrapper,
        render_input: 1,
        only_input: 1,
        df: {
          fieldtype: "Percent",
          fieldname: "rate",
          placeholder: "Taux", // TODO
          default: this.tax.rate,
          input_class: "input-xs",
          reqd: 1,
          change: () => {
            const value = control.get_value();
            if (value !== this.tax.rate) {
              frappe.model.set_value(this.tax.doctype, this.tax.name, "rate", value);
            }
          },
        },
      });
      control.set_value(this.tax.rate);
    }

    if (isAmountReadOnly) {
      const controlWrapper = document.createElement("div");
      controlWrapper.style.width = "150px";
      div.append(controlWrapper);
      const control = frappe.ui.form.make_control({
        parent: controlWrapper,
        render_input: 1,
        only_input: 1,
        df: {
          fieldtype: "Currency",
          fieldname: "tax_amount",
          placeholder: __("Tax Amount"),
          default: this.tax.tax_amount,
          input_class: "input-xs",
          read_only: 1,
        },
      });
      control.set_value(this.tax.tax_amount);
    } else if (isAmountWrite) {
      const controlWrapper = document.createElement("div");
      controlWrapper.style.width = "150px";
      div.append(controlWrapper);
      const control = frappe.ui.form.make_control({
        parent: controlWrapper,
        render_input: 1,
        only_input: 1,
        df: {
          fieldtype: "Currency",
          fieldname: "tax_amount",
          placeholder: __("Tax Amount"),
          default: this.tax.tax_amount,
          input_class: "input-xs",
          reqd: 1,
          change: () => {
            const value = control.get_value();
            if (value !== this.tax.tax_amount) {
              frappe.model.set_value(this.tax.doctype, this.tax.name, "tax_amount", value);
            }
          },
        },
      });
      control.set_value(this.tax.tax_amount);
    }

    const desc = document.createElement("div");
    div.append(desc);
    desc.textContent = this.tax.description;

    if (isVAT) {
      if (isItemVAT) {
        const badge = document.createElement("div");
        div.append(badge);
        badge.classList.add("indicator-pill", "no-indicator-dot", "whitespace-nowrap", "green");
        badge.textContent = "TVA par article";
      } else {
        const badge = document.createElement("div");
        div.append(badge);
        badge.classList.add("indicator-pill", "no-indicator-dot", "whitespace-nowrap", "yellow");
        badge.textContent = "TVA";
      }
    }

    return div;
  }
}

/*
  frappe.ui.form.make_control({
    df: {
      fieldtype: "DateRange",
      fieldname: "selected_date_range",
      placeholder: __("Date Range"),
      default: [frappe.datetime.month_start(), frappe.datetime.now_date()],
      input_class: "input-xs",
      reqd: 1,
      change: () => {
        this.selected_date_range = date_field.get_value();
        if (this.selected_date_range) this.make_request();
      },
    },
    parent: $(this.parent).find(".from-date-field"),
    render_input: 1,
  });
*/

function pick(obj, keys) {
  const result = {};
  for (const key of keys) {
    if (key in obj) {
      result[key] = obj[key];
    }
  }
  return result;
}

const TAX_TEMPLATE_KEYS = [
  "account_currency",
  "account_head",
  "base_tax_amount_after_discount_amount",
  "base_tax_amount",
  "base_total",
  "charge_type",
  "cost_center",
  "description",
  "dont_recompute_tax",
  "included_in_paid_amount",
  "included_in_print_rate",
  "item_wise_tax_detail",
  "rate",
  "row_id",
  "tax_amount_after_discount_amount",
  "tax_amount",
  "total",
];
