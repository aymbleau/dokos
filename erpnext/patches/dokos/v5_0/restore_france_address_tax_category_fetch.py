import frappe

from erpnext.regional.france.setup import make_custom_fields


def execute():
	"""Give the Address tax category back its fetch from the country's default tax category.

	erpnext.patches.v16_0.migrate_address_contact_custom_fields runs after the France
	custom fields are set up: it deletes `Address-tax_category` and recreates it without
	`fetch_from`, so new addresses no longer get the tax category of their country.
	"""
	if not frappe.get_all("Company", filters={"country": "France"}, limit=1):
		return

	make_custom_fields()
	frappe.clear_cache(doctype="Address")
