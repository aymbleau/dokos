// Copyright (c) 2019, Dokos SAS and contributors
// For license information, please see license.txt

frappe.ui.form.on("Sepa Direct Debit Settings", {
	onload: function (frm) {
		frm.set_query("bank_account", function () {
			return {
				filters: {
					is_company_account: 1,
					company: frm.doc.company,
				},
			};
		});
		// @dokos: the transit (clearing) account of released Payment Orders
		frm.set_query("transit_account", function () {
			return {
				filters: {
					company: frm.doc.company,
					is_group: 0,
					report_type: "Balance Sheet",
					account_type: ["not in", ["Bank", "Cash", "Receivable", "Payable"]],
				},
			};
		});
	},
});
