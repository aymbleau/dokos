frappe.provide("frappe.ui.document_timeline_settings");

frappe.ui.document_timeline_settings["Work Order"] = [
	{
		doctype: "Production Plan",
		fields: ["workflow_state", "status"],
		timeline_date: "posting_date",
		link_field: "production_plan",
	},
	{
		doctype: "Material Request",
		fields: ["workflow_state", "status"],
		timeline_date: "transaction_date",
		link_field: "material_request",
	},
	{
		doctype: "Work Order",
		fields: ["workflow_state", "status"],
		timeline_date: "planned_start_date",
	},
	{
		doctype: "Job Card",
		fields: ["workflow_state", "status"],
		timeline_date: "posting_date",
		link_field: "work_order",
	},
	{
		doctype: "Stock Entry",
		fields: ["workflow_state", "status", "stock_entry_type"],
		timeline_date: "posting_date",
		link_field: "work_order",
	},
];
