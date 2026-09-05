# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

import frappe


def execute():
	"""Append the account prefixes added to the shipped categories (VAT 4456/4457, social 4486, advances)."""
	from erpnext.accounts.cash_flow_forecast.categories import setup_default_categories

	if not frappe.db.exists("Cash Flow Category", {"category_name": "Taxes"}):
		return

	setup_default_categories(force=False)
