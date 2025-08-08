frappe.provide("frappe.ui.document_timeline_settings");

frappe.ui.document_timeline_settings["Sales Invoice"] = [
	{
		doctype: "Sales Order",
		fields: ["workflow_state", "status"],
		timeline_date: "transaction_date",
		timeline_amount: "net_total",
		link_field: "sales_order",
		link_field_doctype: "Sales Invoice Item",
	},
	{
		doctype: "Delivery Note",
		fields: ["workflow_state", "status"],
		timeline_date: "posting_date",
		timeline_amount: "net_total",
		link_field: "delivery_note",
		link_field_doctype: "Sales Invoice Item",
	},
	{
		doctype: "Sales Invoice",
		fields: ["workflow_state", "status"],
		timeline_date: "posting_date",
		timeline_amount: "net_total",
	},
	{
		doctype: "Delivery Note",
		fields: ["workflow_state", "status"],
		timeline_date: "posting_date",
		timeline_amount: "net_total",
		link_field: "against_sales_invoice",
		link_field_doctype: "Delivery Note Item",
	},
];
