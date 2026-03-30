import frappe


def clear_france_regional_settings():
	frappe.flags.country = None
	frappe.delete_doc("Custom Field", "Company-siren_number", ignore_missing=True)
