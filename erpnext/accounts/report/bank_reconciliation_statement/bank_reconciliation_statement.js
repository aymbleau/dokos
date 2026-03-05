// Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors
// License: GNU General Public License v3. See license.txt

frappe.query_reports["Bank Reconciliation Statement"] = {
	filters: [
		{
			fieldname: "company",
			label: __("Company"),
			fieldtype: "Link",
			options: "Company",
			reqd: 1,
			default: frappe.defaults.get_user_default("Company"),
		},
		{
			fieldname: "bank_account",
			label: __("Bank Account"),
			fieldtype: "Link",
			options: "Bank Account",
			default: frappe.boot.sysdefaults.default_bank_account_name,
			get_query: function () {
				var company = frappe.query_report.get_filter_value("company");
				return {
					filters: {
						company: company,
					},
				};
			},
			reqd: 1,
		},
		{
			fieldname: "report_date",
			label: __("Date"),
			fieldtype: "Date",
			default: frappe.datetime.get_today(),
			reqd: 1,
			on_change: function () {
				const d = frappe.query_report.get_filter_value("report_date");
				frappe.query_report.set_filter_value("card_expenses_date", d);
			},
		},
		{
			fieldname: "include_pos_transactions",
			label: __("Include POS Transactions"),
			fieldtype: "Check",
			default: 0,
		},
		{
			fieldname: "include_card_accounts",
			label: __("Include Card Account Transactions"),
			fieldtype: "Check",
			default: 0,
			description: __(
				"Show transactions from debit/credit card accounts linked to this bank account (informational only, does not affect the reconciliation)"
			),
		},
		{
			fieldname: "card_expenses_date",
			label: __("Card Expenses Up To"),
			fieldtype: "Date",
			default: frappe.datetime.get_today(),
			depends_on: "eval:doc.include_card_accounts == 1",
			description: __(
				"Only show card charges linked to a card bank transaction up to this date. Leave blank to show all outstanding card entries."
			),
		},
	],
	onload: (report) => {
		report.page.add_action_item(__("Go to Bank Reconciliation Dashboard"), function () {
			frappe.set_route("bank-reconciliation", {
				bank_account: report.filters.filter((f) => f.fieldname == "bank_account")[0].value,
			});
		});
	},
	formatter: function (value, row, column, data, default_formatter) {
		if (!value) {
			value = "";
		} else {
			value = default_formatter(value, row, column, data);
		}

		// Section header rows – grey background
		if (data && data.is_section_header) {
			value = `<span style="font-weight: bold;">${value}</span>`;
			row.forEach((cell) => {
				cell.style = "background-color: #f5f5f5;";
			});
		}

		// Card sub-header rows (one per card account) – blue-tinted header
		if (data && data.is_card_subheader && column.fieldname == "payment_entry") {
			value = `<span style="font-style: italic;">&#x1F4B3; ${value}</span>`;
			row.forEach((cell) => {
				cell.style = "background-color: #dbeafe; font-weight: bold;";
			});
		}

		// Card entries beyond the cutoff date – amber tint (will be reversed in calculation)
		if (data && data.is_card_adjustment) {
			row.forEach((cell) => {
				cell.style = "background-color: #fef9c3;";
			});
			// Confirmed card entry rows – light blue tint
		} else if (data && data.is_card && !data.is_card_subheader) {
			row.forEach((cell) => {
				cell.style = "background-color: #eff6ff;";
			});
		}

		return value;
	},
};
