// Copyright (c) 2022, Dokos SAS and contributors
// For license information, please see license.txt
/* eslint-disable */

frappe.query_reports["Cash Flow Budget"] = {
	collapse_all_rows: 1,
	filters: [
		{
			fieldname: "company",
			label: __("Company"),
			fieldtype: "Link",
			options: "Company",
			default: frappe.defaults.get_user_default("Company"),
			reqd: 1,
		},
		{
			fieldname: "bank_account",
			label: __("Bank Account"),
			fieldtype: "Link",
			options: "Bank Account",
			get_query: function () {
				var company = frappe.query_report.get_filter_value("company");
				return {
					filters: {
						company: company,
						is_company_account: 1,
						disabled: 0,
					},
				};
			},
		},
		{
			fieldname: "period_end_date",
			label: __("End Date"),
			fieldtype: "Date",
			default: frappe.datetime.add_days(
				frappe.datetime.add_months(frappe.datetime.month_start(), 6),
				-1
			),
			reqd: 1,
			min_date: frappe.datetime.now_date(true),
		},
		{
			fieldname: "granularity",
			label: __("Granularity"),
			fieldtype: "Select",
			options: [
				{ value: "Daily", label: __("Daily") },
				{ value: "Weekly", label: __("Weekly") },
				{ value: "Monthly", label: __("Monthly") },
				{ value: "Quarterly", label: __("Quarterly") },
			],
			default: "Monthly",
			reqd: 1,
		},
		{
			fieldname: "group_by",
			label: __("Group By"),
			fieldtype: "Select",
			options: [
				{ value: "Category", label: __("Category") },
				{ value: "Source", label: __("Source") },
			],
			default: "Category",
		},
		{
			fieldname: "mode",
			label: __("Forecast Basis"),
			fieldtype: "Select",
			options: [
				{ value: "", label: __("Default") },
				{ value: "Committed", label: __("Committed") },
				{ value: "Order book", label: __("Order book") },
			],
		},
		{
			fieldname: "history_months",
			label: __("Months of History"),
			fieldtype: "Int",
		},
		{
			fieldname: "scenario",
			label: __("Scenario"),
			fieldtype: "Link",
			options: "Cash Flow Forecast Scenario",
		},
	],
	onload: function (report) {
		report.page.add_inner_button(__("Open Cash Flow Forecast"), function () {
			frappe.set_route("cash-flow-forecast");
		});
	},
	formatter: function (value, row, column, data, default_formatter) {
		value = default_formatter(value, row, column, data);

		if (column && column.fieldname == "label") {
			value = $(`<span>${value}</span>`);

			var $value = $(value).css("font-weight", "bold");

			value = $value.wrap("<p></p>").parent().html();
		}

		if (
			data &&
			Array.isArray(data.threshold_breaches) &&
			data.threshold_breaches.includes(column.fieldname)
		) {
			value = `<span style="color: var(--text-on-red); font-weight: bold;">${value}</span>`;
		}

		return value;
	},
};
