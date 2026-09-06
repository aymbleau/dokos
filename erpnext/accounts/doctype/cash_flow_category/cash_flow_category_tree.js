// Copyright (c) 2026, Dokos SAS and contributors
// For license information, please see license.txt

frappe.treeview_settings["Cash Flow Category"] = {
	ignore_fields: ["parent_cash_flow_category"],
	fields: [
		{ fieldtype: "Data", fieldname: "category_name", label: __("Category Name"), reqd: true },
		{
			fieldtype: "Select",
			fieldname: "flow",
			label: __("Flow"),
			options: ["Inflow", "Outflow", "Transfer"],
			reqd: true,
		},
		{ fieldtype: "Check", fieldname: "is_group", label: __("Is Group") },
	],
};
