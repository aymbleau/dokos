frappe.provide("frappe.ui.document_timeline_settings");

frappe.ui.document_timeline_settings["Production Plan"] = [
	{
		doctype: "Production Plan",
		fields: ["workflow_state", "status"],
		timeline_date: "posting_date",
	},
	{
		// MRs are stored in the PP's `material_requests` child table
		doctype: "Material Request",
		fields: ["workflow_state", "status"],
		timeline_date: "transaction_date",
		link_field: "material_request",
		link_field_doctype: "Production Plan Material Request",
	},
	{
		doctype: "Work Order",
		fields: ["workflow_state", "status"],
		timeline_date: "planned_start_date",
		link_field: "production_plan",
	},
];
