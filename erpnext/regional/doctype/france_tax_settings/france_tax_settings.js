// Copyright (c) 2026, Dokos SAS and contributors
// For license information, please see license.txt

frappe.ui.form.on("France Tax Settings", {
	setup(frm) {
		frm.set_query("company", () => ({
			filters: {
				country: "France",
			},
		}));

		frm.set_query("account", "vat_accounts", (doc) => ({
			filters: {
				company: doc.company,
				is_group: 0,
			},
		}));
	},

	refresh(frm) {
		if (!frm.is_new() && frappe.user.has_role("Accounts Manager")) {
			frm.add_custom_button(__("Set up VAT accounts"), function () {
				frappe.call({
					method: "erpnext.regional.france.vat_accounts.setup_vat_accounts",
					args: { company: frm.doc.company },
					freeze: true,
					freeze_message: __("Mapping the VAT accounts..."),
					callback: function () {
						frm.reload_doc();
					},
				});
			});
		}
	},
});
