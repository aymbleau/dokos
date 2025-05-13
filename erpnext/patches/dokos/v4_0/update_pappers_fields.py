import frappe

from erpnext.regional.france.pappers.api import setup_custom_fields


def execute():
	global_defauts = frappe.get_single("Global Defaults")
	if global_defauts.get("enable_pappers") and global_defauts.get("pappers_api_key"):
		setup_custom_fields()
