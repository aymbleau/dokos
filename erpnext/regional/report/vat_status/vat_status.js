// Copyright (c) 2026, Dokos SAS and contributors
// For license information, please see license.txt

// @dokos
frappe.query_reports["VAT status"] = {
	filters: [
		{
			fieldname: "company",
			label: __("Company"),
			fieldtype: "Link",
			options: "Company",
			default: frappe.defaults.get_user_default("Company"),
			reqd: 1,
		},
		{
			fieldname: "view",
			label: __("View"),
			fieldtype: "Select",
			options: [
				{ value: "Returns", label: __("Returns") },
				{ value: "Turnover reconciliation", label: __("Turnover reconciliation") },
			],
			default: "Returns",
		},
		{
			fieldname: "from_date",
			label: __("From Date"),
			fieldtype: "Date",
			default: frappe.datetime.add_months(frappe.datetime.year_start(), 0),
		},
		{
			fieldname: "to_date",
			label: __("To Date"),
			fieldtype: "Date",
			default: frappe.datetime.get_today(),
		},
	],
	formatter(value, row, column, data, default_formatter) {
		value = default_formatter(value, row, column, data);
		const prefix = { des_status: "des", ertva_status: "ertva" }[column.fieldname];
		if (!prefix || !data) {
			return value;
		}
		const name = data[`${prefix}_declaration`];
		if (name) {
			return frappe.utils.get_form_link("France Intra-EU Declaration", name, true, value);
		}
		if ((data[`${prefix}_missing`] || []).length) {
			return `<span class="text-danger">${value}</span>`;
		}
		return value;
	},
};
