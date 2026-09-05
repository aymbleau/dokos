// Copyright (c) 2026, Dokos SAS and contributors
// For license information, please see license.txt

frappe.ui.form.on("France Tax Settings", {
	setup(frm) {
		frm.set_query("company", () => ({
			filters: {
				country: "France",
			},
		}));
	},
});
