// Copyright (c) 2026, Dokos SAS and Contributors
// License: See license.txt

frappe.ui.form.on("Accounts Settings", {
	refresh(frm) {
		// @dokos: the VAT amount is a mandatory mention, always shown for French companies
		frm.toggle_display("show_inclusive_tax_in_print", false);
	},
});
