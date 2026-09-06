// Copyright (c) 2026, Dokos SAS and contributors
// For license information, please see license.txt

// @dokos: the VAT declaration list reads by status, not by docstatus — a submitted
// declaration is either Declared (filed, waiting for the debit) or Paid.
frappe.listview_settings["France Tax Declaration Preparation"] = {
	add_fields: ["status", "period_start", "period_end", "amount_to_pay"],
	get_indicator(doc) {
		const colors = {
			Draft: "red",
			Prepared: "orange",
			Declared: "blue",
			Paid: "green",
		};
		return [__(doc.status || "Draft"), colors[doc.status] || "gray", "status,=," + doc.status];
	},
};
