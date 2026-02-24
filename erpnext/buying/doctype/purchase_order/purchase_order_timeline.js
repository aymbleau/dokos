frappe.provide("frappe.ui.document_timeline_settings");

frappe.ui.document_timeline_settings["Purchase Order"] = [
	{
		doctype: "Material Request",
		fields: ["workflow_state", "status"],
		timeline_date: "transaction_date",
		link_field: "material_request",
		link_field_doctype: "Purchase Order Item",
	},
	{
		doctype: "Supplier Quotation",
		fields: ["workflow_state", "status"],
		timeline_date: "transaction_date",
		link_field: "supplier_quotation",
		link_field_doctype: "Purchase Order Item",
		timeline_amount: "net_total",
	},
	{
		doctype: "Blanket Order",
		fields: ["workflow_state"],
		timeline_date: "from_date",
		link_field: "blanket_order",
		link_field_doctype: "Purchase Order Item",
	},
	{
		doctype: "Purchase Order",
		fields: ["workflow_state", "status"],
		timeline_date: "transaction_date",
		timeline_amount: "net_total",
	},
	{
		doctype: "Purchase Receipt",
		fields: ["status"],
		timeline_date: "posting_date",
		link_field: "purchase_order",
		link_field_doctype: "Purchase Receipt Item",
		timeline_amount: "net_total",
	},
	{
		doctype: "Purchase Invoice",
		fields: ["workflow_state", "status"],
		timeline_date: "posting_date",
		link_field: "purchase_order",
		link_field_doctype: "Purchase Invoice Item",
		timeline_amount: "net_total",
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
