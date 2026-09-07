# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

import frappe


def execute():
	"""@dokos: cash flow category custom fields (Customer, Supplier, Bank Transaction Rule)."""
	from erpnext.setup.install import create_cash_flow_custom_fields

	frappe.reload_doc("accounts", "doctype", "cash_flow_category")
	create_cash_flow_custom_fields()
