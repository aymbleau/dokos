// Copyright (c) 2019, Dokos SAS and Contributors
// License: See license.txt

frappe.listview_settings["Payment Entry"] = {
	get_indicator: function (doc) {
		// @dokos
		if (doc.docstatus == 1) {
			return [
				__(doc.status, null, "Payment Entry"),
				doc.status === "Reconciled" ? "green" : "orange",
				`status,==,${doc.status}`,
			];
		} else if (doc.docstatus == 0) {
			return [
				__(doc.status, null, "Payment Entry"),
				doc.status === "Draft" ? "blue" : "red",
				`status,==,${doc.status}`,
			];
		}
	},
	has_indicator_for_draft: true,
	onload: function (listview) {
		if (listview.page.fields_dict.party_type) {
			listview.page.fields_dict.party_type.get_query = function () {
				return {
					filters: {
						name: ["in", Object.keys(frappe.boot.party_account_types)],
					},
				};
			};
		}
	},
};
