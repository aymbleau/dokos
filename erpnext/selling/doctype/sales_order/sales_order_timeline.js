frappe.provide("frappe.ui.document_timeline_settings");

frappe.ui.document_timeline_settings["Sales Order"] = [
	{
		doctype: "Quotation",
		fields: ["workflow_state", "status"],
		timeline_date: "transaction_date",
		timeline_amount: "net_total",
		link_field: "prevdoc_docname",
		link_field_doctype: "Sales Order Item",
	},
	{
		doctype: "Blanket Order",
		fields: ["workflow_state"],
		timeline_date: "transaction_date",
		link_field: "blanket_order",
		link_field_doctype: "Sales Order Item",
	},
	{
		doctype: "Sales Order",
		fields: ["workflow_state", "status"],
		timeline_date: "transaction_date",
		timeline_amount: "net_total",
	},
	{
		doctype: "Delivery Note",
		fields: ["workflow_state", "status"],
		timeline_date: "posting_date",
		timeline_amount: "net_total",
		link_field: "against_sales_order",
		link_field_doctype: "Delivery Note Item",
	},
	{
		doctype: "Sales Invoice",
		fields: ["workflow_state", "status"],
		timeline_date: "posting_date",
		timeline_amount: "net_total",
		link_field: "sales_order",
		link_field_doctype: "Sales Invoice Item",
	},
	{
		doctype: "Payment Entry",
		fields: ["status"],
		timeline_date: "posting_date",
		timeline_amount: "paid_amount",
		link_field: "reference_name",
		link_field_doctype: "Payment Entry Reference",
	},
	{
		doctype: "Journal Entry",
		fields: ["status"],
		timeline_date: "posting_date",
		timeline_amount: "total_amount",
		link_field: "reference_name",
		link_field_doctype: "Journal Entry Account",
	},
];
