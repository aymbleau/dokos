frappe.provide("frappe.ui.document_timeline_settings"); // @dokos

frappe.ui.document_timeline_settings["Purchase Invoice"] = [
	// @dokos
	{
		doctype: "Material Request",
		fields: ["workflow_state", "status"],
		timeline_date: "transaction_date",
		link_field: "material_request",
		link_field_doctype: "Purchase Invoice Item",
	},
	{
		doctype: "Supplier Quotation",
		fields: ["workflow_state", "status"],
		timeline_date: "transaction_date",
		timeline_amount: "net_total",
		link_field: "purchase_order",
		link_field_doctype: "Purchase Order Item",
		link_source_doctype: "Purchase Invoice Item",
		link_source_field: "supplier_quotation",
		link_direction: "reverse",
	},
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
