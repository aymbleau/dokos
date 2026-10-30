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
		...erpnext.utils.timeline_amounts("Supplier Quotation"), // @dokos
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
		...erpnext.utils.timeline_amounts("Purchase Order"), // @dokos
	},
	{
		doctype: "Purchase Receipt",
		fields: ["status"],
		timeline_date: "posting_date",
		link_field: "purchase_order",
		link_field_doctype: "Purchase Receipt Item",
		...erpnext.utils.timeline_amounts("Purchase Receipt"), // @dokos
	},
	{
		doctype: "Purchase Invoice",
		fields: ["workflow_state", "status"],
		timeline_date: "posting_date",
		link_field: "purchase_order",
		link_field_doctype: "Purchase Invoice Item",
		...erpnext.utils.timeline_amounts("Purchase Invoice"), // @dokos
	},
];
