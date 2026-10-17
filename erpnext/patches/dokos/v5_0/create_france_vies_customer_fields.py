# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

"""@dokos: create the VIES Customer fields (last check of the VAT number) on existing French sites.

The France custom fields are created by the regional setup of a new French company; a site
whose French company already exists needs this patch to get the new fields.
"""

import frappe

from erpnext.regional.france.setup import make_custom_fields


def execute():
	if not frappe.get_all("Company", filters={"country": "France"}, limit=1):
		return

	make_custom_fields()
	frappe.clear_cache(doctype="Customer")
