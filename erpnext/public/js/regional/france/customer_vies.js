// Copyright (c) 2026, Dokos SAS and Contributors
// License: GNU General Public License v3. See license.txt

// @dokos: "VAT > Check VAT number in VIES" on the Customer form.
//
// The VIES fields exist on sites with a French company (erpnext/regional/france/setup.py). The
// check runs on the server (erpnext/regional/france/intra_eu/vies.py) and stores its result on
// the customer. Loaded through `doctype_js` (hooks.py): a classic script, no module-scope binding.

frappe.ui.form.on("Customer", {
	refresh(frm) {
		if (frm.is_new() || !frm.fields_dict.vies_status || !frm.doc.tax_id) {
			return;
		}
		frm.add_custom_button(
			__("Check VAT number in VIES"),
			() => {
				frappe.call({
					method: "erpnext.regional.france.intra_eu.vies.check_customer_vat",
					args: { customer: frm.doc.name },
					freeze: true,
					freeze_message: __("Checking the VAT number in VIES..."),
					callback({ message }) {
						if (!message) {
							return;
						}
						const indicator = { Valid: "green", Invalid: "red" }[message.status] || "orange";
						const detail = message.error ? `: ${message.error}` : "";
						frappe.show_alert({
							message: __("VIES: {0}", [__(message.status)]) + detail,
							indicator,
						});
						frm.reload_doc();
					},
				});
			},
			__("VAT")
		);
	},
});
