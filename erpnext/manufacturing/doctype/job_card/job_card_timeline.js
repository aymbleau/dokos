frappe.provide("frappe.ui.document_timeline_settings");

frappe.ui.document_timeline_settings["Job Card"] = [
	{
		doctype: "Job Card",
		fields: ["workflow_state", "status"],
		timeline_date: "posting_date",
	},
	{
		doctype: "Work Order",
		fields: ["workflow_state", "status"],
		timeline_date: "planned_start_date",
		link_field: "work_order",
	},
	{
		doctype: "Stock Entry",
		fields: ["workflow_state", "status", "stock_entry_type"],
		timeline_date: "posting_date",
		link_field: "job_card",
	},
];
