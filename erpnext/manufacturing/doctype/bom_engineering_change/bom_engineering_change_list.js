// Copyright (c) 2026, Dokos SAS and contributors
// For license information, please see license.txt

const BOM_ENGINEERING_CHANGE_COLORS = {
	Open: "orange",
	Approved: "blue",
	"BOM Created": "blue",
	"Rolled Out": "green",
	Failed: "red",
	Cancelled: "gray",
};

frappe.listview_settings["BOM Engineering Change"] = {
	add_fields: ["status"],
	get_indicator(doc) {
		return [
			__(doc.status),
			BOM_ENGINEERING_CHANGE_COLORS[doc.status] || "gray",
			`status,=,${doc.status}`,
		];
	},
};
