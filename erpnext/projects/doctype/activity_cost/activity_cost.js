// Copyright (c) 2026, Dokos SAS and Contributors
// License: GNU General Public License v3. See license.txt

// @dokos: show the costing rate calculated from the annual employer cost while typing
frappe.ui.form.on("Activity Cost", {
	annual_employer_cost(frm) {
		frm.trigger("calculate_costing_rate");
	},

	annual_productive_hours(frm) {
		frm.trigger("calculate_costing_rate");
	},

	employee(frm) {
		frm.trigger("calculate_costing_rate");
	},

	async calculate_costing_rate(frm) {
		const employer_cost = flt(frm.doc.annual_employer_cost);
		if (!employer_cost) return;

		const hours = flt(frm.doc.annual_productive_hours) || (await get_company_productive_hours(frm));
		if (hours) {
			frm.set_value("costing_rate", employer_cost / hours);
		}
	},
});

async function get_company_productive_hours(frm) {
	let company = frappe.defaults.get_user_default("Company");
	if (frm.doc.employee) {
		const { message } = await frappe.db.get_value("Employee", frm.doc.employee, "company");
		company = message?.company || company;
	}
	if (!company) return 0;

	const { message } = await frappe.db.get_value("Company", company, "annual_productive_hours");
	return flt(message?.annual_productive_hours);
}
