import frappe


def execute():
	from erpnext.setup.install import create_print_setting_custom_fields

	create_print_setting_custom_fields()
	frappe.clear_cache(doctype="Print Settings")
