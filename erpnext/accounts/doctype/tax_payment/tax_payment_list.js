// Copyright (c) 2026, Dokos SAS and contributors
// For license information, please see license.txt

frappe.listview_settings["Tax Payment"] = {
	add_fields: ["status", "due_date"],
	get_indicator: function (doc) {
		const indicators = {
			Expected: "orange",
			Frozen: "blue",
			Paid: "green",
		};
		return [__(doc.status), indicators[doc.status] || "grey", "status,=," + doc.status];
	},
};
