frappe.provide("frappe.ui.document_timeline_settings");

frappe.ui.document_timeline_settings["Sales Invoice"] = [
	{
		doctype: "Sales Order",
		fields: ["workflow_state", "status"],
		timeline_date: "transaction_date",
		...erpnext.utils.timeline_amounts("Sales Order"), // @dokos
		link_field: "sales_order",
		link_field_doctype: "Sales Invoice Item",
	},
	{
		doctype: "Delivery Note",
		fields: ["workflow_state", "status"],
		timeline_date: "posting_date",
		...erpnext.utils.timeline_amounts("Delivery Note"), // @dokos
		link_field: "delivery_note",
		link_field_doctype: "Sales Invoice Item",
	},
	{
		doctype: "Sales Invoice",
		fields: ["workflow_state", "status"],
		timeline_date: "posting_date",
		...erpnext.utils.timeline_amounts("Sales Invoice"), // @dokos
	},
	{
		doctype: "Delivery Note",
		fields: ["workflow_state", "status"],
		timeline_date: "posting_date",
		...erpnext.utils.timeline_amounts("Delivery Note"), // @dokos
		link_field: "against_sales_invoice",
		link_field_doctype: "Delivery Note Item",
	},
	{
		doctype: "Payment Entry",
		fields: ["status", "payment_type"],
		timeline_date: "posting_date",
		timeline_amount: "paid_amount",
		link_field: "reference_name",
		link_field_doctype: "Payment Entry Reference",
	},
];
