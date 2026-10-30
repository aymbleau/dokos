frappe.provide("frappe.ui.document_timeline_settings");

frappe.ui.document_timeline_settings["Delivery Note"] = [
	{
		doctype: "Sales Order",
		fields: ["workflow_state", "status"],
		timeline_date: "transaction_date",
		...erpnext.utils.timeline_amounts("Sales Order"), // @dokos
		link_field: "against_sales_order",
		link_field_doctype: "Delivery Note Item",
	},
	{
		doctype: "Sales Invoice",
		fields: ["workflow_state", "status"],
		timeline_date: "posting_date",
		...erpnext.utils.timeline_amounts("Sales Invoice"), // @dokos
		link_field: "against_sales_invoice",
		link_field_doctype: "Delivery Note Item",
	},
	{
		doctype: "Delivery Note",
		fields: ["workflow_state", "status"],
		timeline_date: "posting_date",
		...erpnext.utils.timeline_amounts("Delivery Note"), // @dokos
	},
	{
		doctype: "Sales Invoice",
		fields: ["workflow_state", "status"],
		timeline_date: "posting_date",
		...erpnext.utils.timeline_amounts("Sales Invoice"), // @dokos
		link_field: "delivery_note",
		link_field_doctype: "Sales Invoice Item",
	},
];
