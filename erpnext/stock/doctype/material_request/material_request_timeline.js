frappe.provide("frappe.ui.document_timeline_settings");

frappe.ui.document_timeline_settings["Material Request"] = [
	{
		doctype: "Material Request",
		fields: ["workflow_state", "status"],
		timeline_date: "transaction_date",
	},
	{
		doctype: "Request for Quotation",
		fields: ["workflow_state", "status"],
		timeline_date: "transaction_date",
		link_field: "material_request",
		link_field_doctype: "Request for Quotation Item",
	},
	{
		doctype: "Supplier Quotation",
		fields: ["workflow_state", "status"],
		timeline_date: "transaction_date",
		timeline_amount: "net_total",
		link_field: "material_request",
		link_field_doctype: "Supplier Quotation Item",
	},
	{
		doctype: "Purchase Order",
		fields: ["workflow_state", "status"],
		timeline_date: "transaction_date",
		timeline_amount: "net_total",
		link_field: "material_request",
		link_field_doctype: "Purchase Order Item",
	},
	{
		doctype: "Purchase Receipt",
		fields: ["workflow_state", "status"],
		timeline_date: "posting_date",
		timeline_amount: "net_total",
		link_field: "material_request",
		link_field_doctype: "Purchase Receipt Item",
	},
	{
		doctype: "Purchase Invoice",
		fields: ["workflow_state", "status"],
		timeline_date: "posting_date",
		timeline_amount: "net_total",
		link_field: "material_request",
		link_field_doctype: "Purchase Invoice Item",
	},
];
