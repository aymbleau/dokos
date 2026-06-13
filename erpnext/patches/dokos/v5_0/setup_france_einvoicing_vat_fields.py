import frappe

from erpnext.regional.france.setup import make_custom_fields


def execute():
	company = frappe.get_all("Company", filters={"country": "France"})
	if not company:
		return

	make_custom_fields()
	frappe.clear_cache(doctype="Country")
	frappe.clear_cache(doctype="Address")
