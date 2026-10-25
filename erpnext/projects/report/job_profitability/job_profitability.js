// Copyright (c) 2026, Dokos SAS and contributors
// For license information, please see license.txt

frappe.query_reports["Job Profitability"] = {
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
			fieldname: "project",
			label: __("Project"),
			fieldtype: "Link",
			options: "Project",
		},
		{
			fieldname: "customer",
			label: __("Customer"),
			fieldtype: "Link",
			options: "Customer",
		},
		{
			fieldname: "status",
			label: __("Status"),
			fieldtype: "Select",
			options: "\nOpen\nOn hold\nCompleted\nCancelled",
		},
		{
			fieldname: "from_date",
			label: __("Start Date From"),
			fieldtype: "Date",
		},
		{
			fieldname: "to_date",
			label: __("Start Date To"),
			fieldtype: "Date",
		},
		{
			fieldname: "show_cost_types",
			label: __("Show Cost Types"),
			fieldtype: "Check",
		},
	],
	formatter(value, row, column, data, default_formatter) {
		value = default_formatter(value, row, column, data);
		// a negative margin or a cost over the estimate shows in red
		const over_estimate = column.fieldname.endsWith("_variance") && data?.[column.fieldname] > 0;
		const negative_margin = column.fieldname.includes("margin") && data?.[column.fieldname] < 0;
		if (over_estimate || negative_margin) {
			value = `<span class="text-danger">${value}</span>`;
		}
		return value;
	},
};
