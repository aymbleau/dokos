// Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
// For license information, please see license.txt

frappe.ui.form.on("Bank Transaction Rule", {
	refresh: function (frm) {
		// @dokos: recurring pattern learned from the matched bank lines
		if (!frm.is_new()) {
			frm.add_custom_button(
				__("Learn from history"),
				() => {
					frm.call("learn_from_history").then(() => frm.refresh_fields());
				},
				__("Cash Flow Forecast")
			);
		}
		frm.set_query("account", function () {
			return {
				filters: {
					company: frm.doc.company,
				},
			};
		});

		frm.set_intro(
			__(
				"Go to the <a href='/banking' target='_blank' style='text-decoration: underline;'>Banking module</a> to setup this rule."
			)
		);
	},
});
