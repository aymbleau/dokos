frappe.provide("frappe.ui.document_timeline_settings");

frappe.ui.document_timeline_settings["Quotation"] = [
	{
		doctype: "Blanket Order",
		fields: ["workflow_state"],
		timeline_date: "from_date",
		link_field: "blanket_order",
		link_field_doctype: "Quotation Item",
	},
	{
		doctype: "Quotation",
		fields: ["workflow_state", "status"],
		timeline_date: "transaction_date",
		timeline_amount: "net_total",
	},
	{
		doctype: "Sales Order",
		fields: ["workflow_state", "status"],
		timeline_date: "transaction_date",
		timeline_amount: "net_total",
		link_field: "prevdoc_docname",
		link_field_doctype: "Sales Order Item",
	},
];

// TODO: Add quotation to all sales documents: DN and SI
