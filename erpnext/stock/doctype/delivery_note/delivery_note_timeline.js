frappe.provide("frappe.ui.document_timeline_settings");

frappe.ui.document_timeline_settings["Delivery Note"] = [
	{
		doctype: "Material Request",
		fields: ["workflow_state", "status"],
		timeline_date: "transaction_date",
		link_field: "material_request",
		link_field_doctype: "Delivery Note Item",
	},
	{
		doctype: "Purchase Order",
		fields: ["workflow_state", "status"],
		timeline_date: "transaction_date",
		link_field: "purchase_order",
		link_field_doctype: "Delivery Note Item",
		timeline_amount: "net_total",
	},
	{
		doctype: "Sales Order",
		fields: ["workflow_state", "status"],
		timeline_date: "transaction_date",
		timeline_amount: "net_total",
		link_field: "against_sales_order",
		link_field_doctype: "Delivery Note Item",
	},
	{
		doctype: "Sales Invoice",
		fields: ["workflow_state", "status"],
		timeline_date: "posting_date",
		timeline_amount: "net_total",
		link_field: "against_sales_invoice",
		link_field_doctype: "Delivery Note Item",
	},
	{
		doctype: "Delivery Note",
		fields: ["workflow_state", "status"],
		timeline_date: "posting_date",
		timeline_amount: "net_total",
	},
	{
		doctype: "Sales Invoice",
		fields: ["workflow_state", "status"],
		timeline_date: "posting_date",
		timeline_amount: "net_total",
		link_field: "delivery_note",
		link_field_doctype: "Sales Invoice Item",
	},
];
