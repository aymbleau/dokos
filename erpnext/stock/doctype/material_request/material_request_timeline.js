frappe.provide("frappe.ui.document_timeline_settings");

frappe.ui.document_timeline_settings["Material Request"] = [
	{
		doctype: "Material Request",
		fields: ["workflow_state", "status"],
		timeline_date: "transaction_date",
	},
	{
		doctype: "Supplier Quotation",
		fields: ["workflow_state", "status"],
		timeline_date: "transaction_date",
		...erpnext.utils.timeline_amounts("Supplier Quotation"), // @dokos
		link_field: "material_request",
		link_field_doctype: "Supplier Quotation Item",
	},
	{
		doctype: "Purchase Order",
		fields: ["workflow_state", "status"],
		timeline_date: "transaction_date",
		...erpnext.utils.timeline_amounts("Purchase Order"), // @dokos
		link_field: "material_request",
		link_field_doctype: "Purchase Order Item",
	},
	{
		doctype: "Purchase Receipt",
		fields: ["workflow_state", "status"],
		timeline_date: "posting_date",
		...erpnext.utils.timeline_amounts("Purchase Receipt"), // @dokos
		link_field: "material_request",
		link_field_doctype: "Purchase Receipt Item",
	},
	{
		doctype: "Purchase Invoice",
		fields: ["workflow_state", "status"],
		timeline_date: "posting_date",
		...erpnext.utils.timeline_amounts("Purchase Invoice"), // @dokos
		link_field: "material_request",
		link_field_doctype: "Purchase Invoice Item",
	},
	{
		doctype: "Production Plan",
		fields: ["workflow_state", "status"],
		timeline_date: "posting_date",
		link_field: "production_plan",
		link_field_doctype: "Material Request Item",
	},
	{
		doctype: "Stock Entry",
		fields: ["workflow_state", "status"],
		timeline_date: "posting_date",
		link_field: "material_request",
		link_field_doctype: "Stock Entry Detail",
	},
	{
		doctype: "Work Order",
		fields: ["workflow_state", "status"],
		timeline_date: "planned_start_date",
		link_field: "material_request",
	},
	{
		doctype: "Sales Order",
		fields: ["workflow_state", "status"],
		timeline_date: "transaction_date",
		link_field: "sales_order",
		link_field_doctype: "Material Request Item",
	},
];
