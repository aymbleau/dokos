// Copyright (c) 2026, Dokos SAS and Contributors
// License: GNU General Public License v3. See license.txt

frappe.query_reports["MyUnisoft Reconciliation"] = {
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
			fieldname: "to_date",
			label: __("As at"),
			fieldtype: "Date",
			reqd: 1,
			default: frappe.datetime.get_today(),
		},
		{
			fieldname: "mode",
			label: __("Mode"),
			fieldtype: "Select",
			options: ["Cumulative to date", "Period movements"],
			default: "Cumulative to date",
		},
		{
			// Only meaningful for Period movements: the cumulative mode always starts at the
			// exercice, which is what makes a mid-year comparison valid.
			fieldname: "from_date",
			label: __("From date"),
			fieldtype: "Date",
			depends_on: 'eval:doc.mode == "Period movements"',
		},
		{
			fieldname: "only_discrepancies",
			label: __("Only discrepancies"),
			fieldtype: "Check",
			default: 1,
		},
		{
			fieldname: "compare_at_collective_level",
			label: __("Compare at collective level"),
			fieldtype: "Check",
			default: 1,
		},
	],

	formatter(value, row, column, data, default_formatter) {
		value = default_formatter(value, row, column, data);

		if (column.fieldname === "diagnosis") {
			const colours = {
				balanced: "green",
				rounding: "green",
				accountant_entry: "blue",
				skipped: "orange",
				not_pushed: "red",
				unmapped_journal: "red",
				missing_in_myunisoft: "red",
				missing_in_dokos: "red",
				opening_mismatch: "red",
				unexplained: "red",
			};
			return `<span class="indicator ${colours[data.diagnosis_key] || "gray"}">${value}</span>`;
		}

		if (column.fieldname === "difference" && data.difference) {
			return `<span style="color: var(--red-500)">${value}</span>`;
		}
		return value;
	},

	onload(report) {
		report.page.add_inner_button(__("Retry unsent entries"), () => {
			const company = report.get_filter_value("company");
			if (!company) {
				frappe.msgprint(__("Select a company first."));
				return;
			}
			frappe.call({
				method: "erpnext.regional.france.integrations.myunisoft.sync.enqueue_retry",
				args: { company },
				freeze: true,
				callback(r) {
					frappe.msgprint({ title: __("Retry"), indicator: "blue", message: r.message });
				},
			});
		});

		report.page.add_inner_button(__("Chart of accounts"), () => {
			frappe.set_route("query-report", "MyUnisoft Chart of Accounts Reconciliation", {
				company: report.get_filter_value("company"),
			});
		});
	},
};
