frappe.provide("frappe.ui.document_timeline_settings"); // @dokos

frappe.ui.document_timeline_settings["Purchase Invoice"] = [
	// @dokos
	{
		doctype: "Purchase Order",
		fields: ["workflow_state", "status"],
		timeline_date: "transaction_date",
		link_field: "purchase_order",
		link_field_doctype: "Purchase Invoice Item",
		timeline_amount: "total",
	},
	{
		doctype: "Purchase Receipt",
		fields: ["status"],
		timeline_date: "posting_date",
		link_field: "purchase_receipt",
		link_field_doctype: "Purchase Invoice Item",
		timeline_amount: "total",
	},
	{
		doctype: "Purchase Invoice",
		fields: ["workflow_state", "status"],
		timeline_date: "posting_date",
		timeline_amount: "total",
	},
];
