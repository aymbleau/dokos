frappe.provide("frappe.ui.document_timeline_settings");

frappe.ui.document_timeline_settings["Supplier Quotation"] = [
	{
		doctype: "Material Request",
		fields: ["workflow_state", "status"],
		timeline_date: "transaction_date",
		link_field: "material_request",
		link_field_doctype: "Supplier Quotation Item",
	},
	{
		doctype: "Supplier Quotation",
		fields: ["workflow_state", "status"],
		timeline_date: "transaction_date",
		...erpnext.utils.timeline_amounts("Supplier Quotation"), // @dokos
	},
	{
		doctype: "Purchase Order",
		fields: ["workflow_state", "status"],
		timeline_date: "transaction_date",
		link_field: "supplier_quotation",
		link_field_doctype: "Purchase Order Item",
		...erpnext.utils.timeline_amounts("Purchase Order"), // @dokos
	},
];
