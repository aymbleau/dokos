frappe.provide("frappe.ui.document_timeline_settings");

frappe.ui.document_timeline_settings["Sales Order"] = [
	{
		doctype: "Quotation",
		fields: ["workflow_state", "status"],
		timeline_date: "transaction_date",
		...erpnext.utils.timeline_amounts("Quotation"), // @dokos
		link_field: "prevdoc_docname",
		link_field_doctype: "Sales Order Item",
	},
	{
		doctype: "Blanket Order",
		fields: ["workflow_state"],
		timeline_date: "transaction_date",
		link_field: "blanket_order",
		link_field_doctype: "Sales Order Item",
	},
	{
		doctype: "Sales Order",
		fields: ["workflow_state", "status"],
		timeline_date: "transaction_date",
		...erpnext.utils.timeline_amounts("Sales Order"), // @dokos
	},
	{
		doctype: "Delivery Note",
		fields: ["workflow_state", "status"],
		timeline_date: "posting_date",
		...erpnext.utils.timeline_amounts("Delivery Note"), // @dokos
		link_field: "against_sales_order",
		link_field_doctype: "Delivery Note Item",
	},
	{
		doctype: "Sales Invoice",
		fields: ["workflow_state", "status"],
		timeline_date: "posting_date",
		...erpnext.utils.timeline_amounts("Sales Invoice"), // @dokos
		link_field: "sales_order",
		link_field_doctype: "Sales Invoice Item",
	},
];
