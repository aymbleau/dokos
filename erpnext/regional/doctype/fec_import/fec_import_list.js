// Copyright (c) 2026, Dokos SAS and contributors
// For license information, please see license.txt

const FEC_IMPORT_INDICATORS = {
	Draft: "gray",
	Queued: "gray",
	"In Progress": "blue",
	Completed: "green",
	"Partially Completed": "orange",
	Failed: "red",
};

frappe.listview_settings["FEC Import"] = {
	add_fields: ["status"],
	get_indicator(doc) {
		const status = doc.status || "Draft";
		return [__(status), FEC_IMPORT_INDICATORS[status], `status,=,${status}`];
	},
};
