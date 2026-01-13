import frappe


def execute():
	if field := frappe.db.get_value("Custom Field", dict(dt="Company", fieldname="siren_number")):
		frappe.delete_doc("Custom Field", field)
