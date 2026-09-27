# Copyright (c) 2023, Dokos SAS and Contributors
# For license information, please see license.txt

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
