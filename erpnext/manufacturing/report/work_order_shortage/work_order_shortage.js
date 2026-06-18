// Copyright (c) 2026, Dokos SAS and contributors
// For license information, please see license.txt

// @dokos
frappe.query_reports["Work Order Shortage"] = {
	filters: [
		{
			fieldname: "company",
			label: __("Company"),
			fieldtype: "Link",
			options: "Company",
			default: frappe.defaults.get_user_default("Company"),
		},
		{
			fieldname: "from_date",
			label: __("Planned From Date"),
			fieldtype: "Date",
		},
		{
			fieldname: "to_date",
			label: __("Planned To Date"),
			fieldtype: "Date",
			default: frappe.datetime.add_months(frappe.datetime.get_today(), 1),
		},
		{
			fieldname: "warehouse",
			label: __("Default Warehouse"),
			fieldtype: "Link",
			options: "Warehouse",
		},
		{
			fieldname: "show_all",
			label: __("Show Covered Items Too"),
			fieldtype: "Check",
			default: 0,
		},
	],
};
