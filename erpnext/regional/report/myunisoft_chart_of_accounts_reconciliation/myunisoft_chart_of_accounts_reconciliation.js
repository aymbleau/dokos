// Copyright (c) 2026, Dokos SAS and Contributors
// License: GNU General Public License v3. See license.txt

frappe.query_reports["MyUnisoft Chart of Accounts Reconciliation"] = {
	filters: [
		{
			fieldname: "company",
			label: __("Company"),
			fieldtype: "Link",
			options: "Company",
			reqd: 1,
			get_query: () => ({ filters: { country: "France" } }),
		},
		{
			fieldname: "only_differences",
			label: __("Only differences"),
			fieldtype: "Check",
			default: 1,
		},
		{
			fieldname: "account_class",
			label: __("Account class"),
			fieldtype: "Select",
			options: ["", "1", "2", "3", "4", "5", "6", "7"],
		},
	],

	formatter(value, row, column, data, default_formatter) {
		value = default_formatter(value, row, column, data);
		if (column.fieldname !== "diagnosis") return value;

		const colours = {
			match: "green",
			consolidated: "blue",
			label_differs: "orange",
			missing_in_myunisoft: "red",
			missing_in_dokos: "red",
			blocked_in_myunisoft: "orange",
			invalid_number: "red",
			missing_number: "red",
		};
		const colour = colours[data.diagnosis_key] || "gray";
		return `<span class="indicator ${colour}">${value}</span>`;
	},

	onload(report) {
		// Both actions are opt-in and one-directional: the report never mutates either
		// side on its own.
		report.page.add_inner_button(__("Create missing in MyUnisoft"), () =>
			run_action(report, {
				method: "erpnext.regional.france.integrations.myunisoft.coa.create_missing_in_myunisoft",
				diagnosis: "missing_in_myunisoft",
				confirm: __("Create the accounts missing in MyUnisoft?"),
			})
		);

		report.page.add_inner_button(__("Create missing in Dokos"), () =>
			run_action(report, {
				method: "erpnext.regional.france.integrations.myunisoft.coa.create_missing_in_dokos",
				diagnosis: "missing_in_dokos",
				confirm: __("Create the Dokos accounts for MyUnisoft accounts holding a balance?"),
			})
		);
	},
};

function run_action(report, { method, diagnosis, confirm }) {
	const company = report.get_filter_value("company");
	if (!company) {
		frappe.msgprint(__("Select a company first."));
		return;
	}

	const numbers = (report.data || [])
		.filter((row) => row.diagnosis_key === diagnosis)
		.map((row) => row.myunisoft_account_number);

	if (!numbers.length) {
		frappe.msgprint(__("Nothing to do — no rows with this diagnosis."));
		return;
	}

	frappe.confirm(`${confirm}<br><br><b>${numbers.length}</b> ${__("account(s)")}`, () => {
		frappe.call({
			method,
			args: { company, account_numbers: numbers },
			freeze: true,
			freeze_message: __("Working…"),
			callback(r) {
				const result = r.message || {};
				const created = (result.created || []).length;
				const failed = result.failed || [];
				frappe.msgprint({
					title: __("Done"),
					indicator: failed.length ? "orange" : "green",
					message:
						`${__("Created")}: ${created}` +
						(failed.length
							? `<br>${__("Failed")}: ${failed.length}<br><pre>${frappe.utils.escape_html(
									JSON.stringify(failed, null, 2)
							  )}</pre>`
							: ""),
				});
				report.refresh();
			},
		});
	});
}
