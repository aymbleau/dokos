# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

import frappe


def execute():
	"""Add the tax children (corporate, local, PAS, other) to an existing default category tree."""
	from erpnext.accounts.cash_flow_forecast.categories import setup_default_categories

	# only trees that were seeded with the defaults (a test site with its own categories is left alone)
	if not frappe.db.exists("Cash Flow Category", {"category_name": "Taxes", "is_group": ("in", (0, 1))}):
		return

	setup_default_categories(force=False)
