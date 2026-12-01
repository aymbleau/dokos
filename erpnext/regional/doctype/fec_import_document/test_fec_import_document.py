# Copyright (c) 2023, Dokos SAS and Contributors
# For license information, please see license.txt

from unittest.mock import patch

import frappe

from erpnext.tests.utils import ERPNextTestSuite


class TestFECImportDocument(ERPNextTestSuite):
	def make_settings(self, **values):
		"""One settings document per company: reuse it and set the flags under test."""
		name = frappe.db.get_value("FEC Import Settings", {"company": "_Test Company"})
		if not name:
			settings = frappe.get_doc(
				{"doctype": "FEC Import Settings", "name": "_Test Company", "company": "_Test Company"}
			)
			settings.db_insert()
			name = settings.name
		frappe.db.set_value("FEC Import Settings", name, values)
		return name

	def make_document(self, settings=None):
		return frappe.get_doc({"doctype": "FEC Import Document", "settings": settings})

	def test_purchase_invoices_follow_the_purchase_submit_setting(self):
		"""@dokos: the purchase path used to read the sales setting."""
		document = self.make_document(self.make_settings(submit_sales_invoices=0, submit_purchase_invoices=1))
		self.assertTrue(document.submit_after_import("Purchase Invoice"))
		self.assertFalse(document.submit_after_import("Sales Invoice"))

		document = self.make_document(self.make_settings(submit_sales_invoices=1, submit_purchase_invoices=0))
		self.assertFalse(document.submit_after_import("Purchase Invoice"))
		self.assertTrue(document.submit_after_import("Sales Invoice"))

	def test_a_group_account_is_refused_not_converted(self):
		"""@dokos: a group account used to be silently turned into a ledger account."""
		group = frappe.db.get_value("Account", {"is_group": 1, "company": "_Test Company"}, "name")
		if not group:
			self.skipTest("no group account on this site")

		with self.assertRaises(frappe.ValidationError):
			self.make_document().check_account_is_not_a_group(group)

		self.assertEqual(frappe.db.get_value("Account", group, "is_group"), 1)

	def make_voucher(self, *lines):
		"""Validate a voucher the way an import inserts it: from account numbers only."""
		document = self.make_document(self.make_settings())
		document.company = "_Test Company"
		document.status = "Pending"
		for number, party in lines:
			document.append("gl_entries", {"comptenum": number, "compauxnum": party})
		accounts = {"411": "Debtors - _TC", "512": "_Test Bank - _TC", "706": "Sales - _TC"}

		def get_gl_account(row):
			row.account = accounts[row.comptenum]

		with (
			patch.object(document, "get_gl_account", side_effect=get_gl_account),
			patch.object(document, "get_accounting_journal"),
			patch.object(document, "parse_dates"),
		):
			document.run_method("before_insert")
			document.run_method("validate")
		return document

	def test_the_type_follows_the_accounts_and_parties_of_the_lines(self):
		"""@dokos: the type used to be set before the lines had an account or a party."""
		customer = "_Test Customer"
		self.assertEqual(self.make_voucher(("411", customer), ("706", None)).import_type, "Transaction")
		self.assertEqual(self.make_voucher(("512", None), ("411", customer)).import_type, "Payment")
		self.assertEqual(self.make_voucher(("706", None), ("706", None)).import_type, "Miscellaneous")
