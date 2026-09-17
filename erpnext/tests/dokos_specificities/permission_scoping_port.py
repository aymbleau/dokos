# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""Dokos regression guards — whitelisted-method permission scoping port (PR #59100).

See ``erpnext/tests/test_dokos_specificities.py`` for the full coverage catalog.
"""

import frappe

from erpnext.tests.utils import ERPNextTestSuite


class TestDokosPermissionScopingPort(ERPNextTestSuite):
	"""@dokos: upstream PR #59100 (MR !11904) added permission checks to ~70 whitelisted methods
	and, while doing it, re-imported the upstream shape of several functions over their dokos
	versions. Most were mode A (the call site survived, the definition did not):

	- pos_invoice.get_stock_availability lost its ``product_bundle`` param while the body still
	  passes it to get_product_bundle_name -> NameError on every non-stock item in the POS;
	- selling_controller lost the GROSS_PROFIT_CALCULATION_RULES / MANUAL_COST_PRICE_RULE
	  imports its gross-profit block still uses -> NameError on submit;
	- bank_transaction_upload lost upload_ofx_bank_statement (the OFX importer's endpoint).

	And two were untagged mode B:

	- get_item_details.get_bin_details lost its ``if not item_code: return {}`` short-circuit;
	- rename_tool.get_doctypes went back to ``order_by="name"`` instead of sorting by the
	  translated label, so the French dropdown is ordered by the English identifier."""

	def test_stock_availability_keeps_product_bundle_param(self):
		from erpnext.accounts.doctype.pos_invoice.pos_invoice import get_stock_availability

		# an unknown item is not a stock item, so this reaches the bundle lookup that reads
		# `product_bundle`; the broken port raised NameError here
		qty, is_stock_item, _allow_negative = get_stock_availability(
			"_Test Dokos No Such Item", "_Test Warehouse - _TC", product_bundle=""
		)
		self.assertEqual(qty, 0)
		self.assertFalse(is_stock_item)

	def test_selling_controller_gross_profit_names_are_bound(self):
		from erpnext.controllers import selling_controller

		for name in ("GROSS_PROFIT_CALCULATION_RULES", "MANUAL_COST_PRICE_RULE"):
			self.assertTrue(
				hasattr(selling_controller, name),
				f"selling_controller must import {name}: the gross-profit block uses it",
			)

	def test_ofx_upload_endpoint_is_whitelisted(self):
		from erpnext.accounts.doctype.bank_transaction import bank_transaction_upload

		fn = getattr(bank_transaction_upload, "upload_ofx_bank_statement", None)
		# BankTransactionImporter.vue posts OFX files to this endpoint
		self.assertIn(fn, frappe.whitelisted, "upload_ofx_bank_statement dropped or no longer whitelisted")

	def test_bin_details_without_item_returns_empty(self):
		from erpnext.stock.get_item_details import get_bin_details

		self.assertEqual(get_bin_details(None, "_Test Warehouse - _TC"), {})

	def test_rename_tool_doctypes_sorted_by_translated_label(self):
		from erpnext.utilities.doctype.rename_tool.rename_tool import get_doctypes

		previous_lang = frappe.local.lang
		frappe.local.lang = "fr"
		try:
			doctypes = get_doctypes()
			self.assertEqual(doctypes, sorted(doctypes, key=lambda x: frappe._(x)))
		finally:
			frappe.local.lang = previous_lang
