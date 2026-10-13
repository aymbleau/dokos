// Copyright (c) 2026, Dokos SAS and contributors
// For license information, please see license.txt

frappe.ui.form.on("Trade Bill Settings", {
	setup(frm) {
		const account_fields = [
			"bills_receivable_account",
			"bills_payable_account",
			"collection_account",
			"charges_account",
			"interest_account",
		];
		account_fields.forEach((fieldname) => {
			frm.set_query(fieldname, "accounts", (doc, cdt, cdn) => {
				const row = locals[cdt][cdn];
				return { filters: { company: row.company, is_group: 0 } };
			});
		});
	},
});
