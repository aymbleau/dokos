import frappe


def execute():
	global_defauts = frappe.get_single("Global Defaults")
	if global_defauts.pappers_api_key:
		frappe.db.set_single_value("Global Defaults", "enable_pappers", 1)
