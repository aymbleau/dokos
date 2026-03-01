frappe.provide("frappe.ui.document_timeline_settings"); // @dokos

frappe.ui.document_timeline_settings["Payment Entry"] = [
	// @dokos
	{
		doctype: "Payment Entry",
		fields: ["status", "payment_type"],
		timeline_date: "posting_date",
		timeline_amount: "paid_amount",
	},
	{
		doctype: "Sales Invoice",
		fields: ["workflow_state", "status"],
		timeline_date: "posting_date",
		timeline_amount: "grand_total",
		link_field: "reference_name",
		link_field_doctype: "Payment Entry Reference",
	},
	{
		doctype: "Purchase Invoice",
		fields: ["workflow_state", "status"],
		timeline_date: "posting_date",
		timeline_amount: "grand_total",
		link_field: "reference_name",
		link_field_doctype: "Payment Entry Reference",
	},
	{
		doctype: "Sales Order",
		fields: ["workflow_state", "status"],
		timeline_date: "transaction_date",
		timeline_amount: "net_total",
		link_field: "reference_name",
		link_field_doctype: "Payment Entry Reference",
	},
	{
		doctype: "Purchase Order",
		fields: ["workflow_state", "status"],
		timeline_date: "transaction_date",
		timeline_amount: "net_total",
		link_field: "reference_name",
		link_field_doctype: "Payment Entry Reference",
	},
	{
		doctype: "Journal Entry",
		fields: ["workflow_state"],
		timeline_date: "posting_date",
		timeline_amount: "total_debit",
		link_field: "reference_name",
		link_field_doctype: "Payment Entry Reference",
	},
];
