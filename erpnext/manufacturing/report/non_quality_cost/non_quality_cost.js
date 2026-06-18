// Copyright (c) 2026, Dokos SAS and contributors
// For license information, please see license.txt

// @dokos
frappe.query_reports["Non-Quality Cost"] = {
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
			fieldname: "from_date",
			label: __("From Date"),
			fieldtype: "Date",
			default: frappe.datetime.add_months(frappe.datetime.get_today(), -12),
			reqd: 1,
		},
		{
			fieldname: "to_date",
			label: __("To Date"),
			fieldtype: "Date",
			default: frappe.datetime.get_today(),
			reqd: 1,
		},
		{
			fieldname: "warehouse",
			label: __("Quarantine / Scrap Warehouse"),
			fieldtype: "Link",
			options: "Warehouse",
			description: __("Defaults to the company's Default Scrap Warehouse when left blank."),
			get_query: () => {
				const company = frappe.query_report.get_filter_value("company");
				return { filters: { company } };
			},
		},
		{
			fieldname: "range",
			label: __("Period"),
			fieldtype: "Select",
			options: "Daily\nWeekly\nMonthly\nYearly",
			default: "Monthly",
		},
	],
};
