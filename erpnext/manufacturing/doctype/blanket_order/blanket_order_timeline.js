frappe.provide("frappe.ui.document_timeline_settings");

frappe.ui.document_timeline_settings["Blanket Order"] = [
	{
		doctype: "Blanket Order",
		fields: ["workflow_state"],
		timeline_date: "from_date",
	},
	{
		doctype: "Quotation",
		fields: ["workflow_state", "status"],
		timeline_date: "transaction_date",
		...erpnext.utils.timeline_amounts("Quotation"), // @dokos
		link_field: "blanket_order",
		link_field_doctype: "Quotation Item",
	},
	{
		doctype: "Sales Order",
		fields: ["workflow_state", "status"],
		timeline_date: "transaction_date",
		...erpnext.utils.timeline_amounts("Sales Order"), // @dokos
		link_field: "blanket_order",
		link_field_doctype: "Sales Order Item",
	},
	{
		doctype: "Purchase Order",
		fields: ["workflow_state", "status"],
		timeline_date: "transaction_date",
		...erpnext.utils.timeline_amounts("Purchase Order"), // @dokos
		link_field: "blanket_order",
		link_field_doctype: "Purchase Order Item",
	},
];
