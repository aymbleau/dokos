// Copyright (c) 2026, Dokos SAS and contributors
// For license information, please see license.txt

// @dokos: the VAT declaration list reads by status, not by docstatus — a submitted
// declaration is either Declared (filed, waiting for the debit) or Paid.
frappe.listview_settings["France Tax Declaration Preparation"] = {
	add_fields: ["status", "period_start", "period_end", "amount_to_pay"],
	// @dokos: colours from the shared status map — Draft gray (it was red), Prepared / Declared
	// blue, Paid green
	get_indicator(doc) {
		const status = doc.status || "Draft";
		return [__(status), erpnext.dokos.ui.indicator_color(status), "status,=," + doc.status];
	},
};
