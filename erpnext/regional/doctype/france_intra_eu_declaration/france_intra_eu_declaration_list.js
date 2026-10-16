// Copyright (c) 2026, Dokos SAS and contributors
// For license information, please see license.txt

// @dokos: the intra-EU declarations read by status: a submitted declaration is Declared (the
// file is frozen) or Filed (uploaded to customs).
frappe.listview_settings["France Intra-EU Declaration"] = {
	add_fields: ["status", "declaration_kind", "period_start", "due_date"],
	get_indicator(doc) {
		const status = doc.status || "Draft";
		const theme = { Draft: "gray", Prepared: "blue", Declared: "blue", Filed: "green" }[status] || "gray";
		// a declaration is feminine in French: the context gives "Préparée", not "Préparé"
		const label = __(status, null, "Status of an intra-EU declaration");
		return [label, erpnext.dokos.ui.indicator_color(theme), "status,=," + status];
	},
};
