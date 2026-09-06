// Copyright (c) 2026, Dokos SAS and contributors
// For license information, please see license.txt

frappe.ui.form.on("Tax Obligation", {
	refresh(frm) {
		if (frm.is_new()) {
			return;
		}

		frm.add_custom_button(__("Refresh Tax Payments"), () => {
			frm.call({
				doc: frm.doc,
				method: "refresh_tax_payments",
				freeze: true,
				freeze_message: __("Refreshing the tax calendar..."),
			});
		});

		frm.add_custom_button(
			__("Tax Payments"),
			() => {
				frappe.set_route("List", "Tax Payment", { tax_obligation: frm.doc.name });
			},
			__("View")
		);
	},
	gl_account(frm) {
		if (!frm.doc.gl_account) {
			return;
		}
		frappe.db.get_value("Account", frm.doc.gl_account, "company").then((r) => {
			if (r.message && r.message.company && r.message.company !== frm.doc.company) {
				frappe.msgprint(
					__("Account {0} does not belong to company {1}", [frm.doc.gl_account, frm.doc.company])
				);
				frm.set_value("gl_account", null);
			}
		});
	},
});
