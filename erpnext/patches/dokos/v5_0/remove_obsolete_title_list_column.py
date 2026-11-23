import json

import frappe

DOCTYPES = (
	"Sales Invoice",
	"POS Invoice",
	"Sales Order",
	"Quotation",
	"Delivery Note",
	"Purchase Invoice",
	"Purchase Order",
	"Supplier Quotation",
	"Purchase Receipt",
)


def execute():
	"""Drop the list columns set up for `title` when it was the subject of these transactions."""
	for doctype in DOCTYPES:
		if frappe.get_meta(doctype).title_field == "title":
			continue

		frappe.db.delete(
			"Property Setter",
			{"doc_type": doctype, "field_name": "title", "property": "in_list_view"},
		)
		remove_title_from_list_view_settings(doctype)
		frappe.clear_cache(doctype=doctype)


def remove_title_from_list_view_settings(doctype: str):
	saved_fields = frappe.db.get_value("List View Settings", doctype, "fields")
	if not saved_fields:
		return

	fields = json.loads(saved_fields)
	kept_fields = [field for field in fields if field.get("fieldname") != "title"]
	if len(kept_fields) == len(fields):
		return

	frappe.db.set_value("List View Settings", doctype, "fields", json.dumps(kept_fields))
