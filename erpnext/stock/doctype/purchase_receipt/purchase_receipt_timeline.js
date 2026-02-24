frappe.provide("frappe.ui.document_timeline_settings");

frappe.ui.document_timeline_settings["Purchase Receipt"] = [
	{
		doctype: "Material Request",
		fields: ["workflow_state", "status"],
		timeline_date: "transaction_date",
		link_field: "material_request",
		link_field_doctype: "Purchase Receipt Item",
	},
	{
		doctype: "Supplier Quotation",
		fields: ["workflow_state", "status"],
		timeline_date: "transaction_date",
		timeline_amount: "net_total",
		link_field: "purchase_order",
		link_field_doctype: "Purchase Order Item",
		link_source_doctype: "Purchase Receipt Item",
		link_source_field: "supplier_quotation",
		link_direction: "reverse",
	},
	{
		doctype: "Purchase Order",
		fields: ["workflow_state", "status"],
		timeline_date: "transaction_date",
		link_field: "purchase_order",
		link_field_doctype: "Purchase Receipt Item",
		timeline_amount: "net_total",
	},
	{
		doctype: "Purchase Receipt",
		fields: ["status"],
		timeline_date: "posting_date",
		timeline_amount: "net_total",
	},
	{
		doctype: "Purchase Invoice",
		fields: ["workflow_state", "status"],
		timeline_date: "posting_date",
		link_field: "purchase_receipt",
		link_field_doctype: "Purchase Invoice Item",
		timeline_amount: "net_total",
	},
];
