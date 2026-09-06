// Copyright (c) 2026, Dokos SAS and contributors
// For license information, please see license.txt

frappe.ui.form.on("Cash Flow Category", {
	setup(frm) {
		frm.set_query("parent_cash_flow_category", () => ({
			filters: { is_group: 1, name: ["!=", frm.doc.name] },
		}));
		frm.set_query("account", "account_mappings", () => ({ filters: { is_group: 0 } }));
	},
	refresh(frm) {
		if (!frm.is_new()) {
			frm.add_custom_button(__("Cash Flow Forecast"), () => {
				frappe.set_route("cash-flow-forecast");
			});
		}
	},
});
