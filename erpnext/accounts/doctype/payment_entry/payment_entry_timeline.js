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
		...erpnext.utils.timeline_amounts("Sales Invoice", "grand_total"), // @dokos
		link_field: "reference_name",
		link_field_doctype: "Payment Entry Reference",
	},
	{
		doctype: "Purchase Invoice",
		fields: ["workflow_state", "status"],
		timeline_date: "posting_date",
		...erpnext.utils.timeline_amounts("Purchase Invoice", "grand_total"), // @dokos
		link_field: "reference_name",
		link_field_doctype: "Payment Entry Reference",
	},
	{
		doctype: "Sales Order",
		fields: ["workflow_state", "status"],
		timeline_date: "transaction_date",
		...erpnext.utils.timeline_amounts("Sales Order"), // @dokos
		link_field: "reference_name",
		link_field_doctype: "Payment Entry Reference",
	},
	{
		doctype: "Purchase Order",
		fields: ["workflow_state", "status"],
		timeline_date: "transaction_date",
		...erpnext.utils.timeline_amounts("Purchase Order"), // @dokos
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
