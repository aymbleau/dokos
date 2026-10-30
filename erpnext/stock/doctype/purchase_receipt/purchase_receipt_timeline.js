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
		doctype: "Purchase Order",
		fields: ["workflow_state", "status"],
		timeline_date: "transaction_date",
		link_field: "purchase_order",
		link_field_doctype: "Purchase Receipt Item",
		...erpnext.utils.timeline_amounts("Purchase Order"), // @dokos
	},
	{
		doctype: "Purchase Receipt",
		fields: ["status"],
		timeline_date: "posting_date",
		...erpnext.utils.timeline_amounts("Purchase Receipt"), // @dokos
	},
	{
		doctype: "Purchase Invoice",
		fields: ["workflow_state", "status"],
		timeline_date: "posting_date",
		link_field: "purchase_receipt",
		link_field_doctype: "Purchase Invoice Item",
		...erpnext.utils.timeline_amounts("Purchase Invoice"), // @dokos
	},
];
