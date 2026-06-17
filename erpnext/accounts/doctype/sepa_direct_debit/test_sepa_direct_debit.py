# Copyright (c) 2019, Dokos SAS and Contributors
# See license.txt

import unittest
from unittest.mock import MagicMock, patch

import frappe
from frappe.utils import nowdate

GET_PAYMENT_ENTRY = "erpnext.accounts.doctype.payment_entry.payment_entry.get_payment_entry"


def _invoice(name, customer="Customer A"):
	return frappe._dict(name=name, customer=customer, due_date=nowdate())


def _payment_entry(name):
	entry = MagicMock()
	entry.name = name
	return entry


class TestSepaDirectDebit(unittest.TestCase):
	def _doc(self):
		doc = frappe.new_doc("Sepa Direct Debit")
		doc.mode_of_payment = "Wire Transfer"
		return doc

	def test_create_sepa_payment_entries_returns_the_result(self):
		# The whitelisted entry point used to return None, so the client always
		# fell into the error branch even on a clean run.
		doc = self._doc()
		doc.schema = "pain.008.001.02"
		with patch.object(doc, "create_sepa_direct_debit_payments", return_value="Success") as method:
			self.assertEqual(doc.create_sepa_payment_entries(), "Success")
			method.assert_called_once()

	@patch(GET_PAYMENT_ENTRY)
	def test_direct_debit_does_not_commit_inside_the_loop(self, get_payment_entry):
		# Committing per entry is what made the next name_after_submit rename
		# deadlock; the batch must run in a single transaction.
		get_payment_entry.side_effect = [_payment_entry("PE-1"), _payment_entry("PE-2")]
		invoices = [_invoice("INV-1"), _invoice("INV-2", "Customer B")]
		with patch.object(frappe, "get_all", return_value=invoices), patch.object(
			frappe.db, "exists", return_value=True
		), patch.object(frappe.db, "commit") as commit:
			result = self._doc().create_sepa_direct_debit_payments()

		self.assertEqual(result, "Success")
		self.assertEqual(get_payment_entry.call_count, 2)
		commit.assert_not_called()

	def test_failure_before_any_entry_is_reported_without_crashing(self):
		# A failure before the first entry is built used to raise
		# UnboundLocalError (the handler called payment_entry.log_error). It must
		# now report the error and roll the batch back cleanly.
		with patch.object(frappe, "get_all", side_effect=Exception("db error")), patch.object(
			frappe.db, "rollback"
		) as rollback, patch.object(frappe, "log_error") as log_error:
			result = self._doc().create_sepa_direct_debit_payments()

		self.assertEqual(result, "Error")
		rollback.assert_called_once()
		log_error.assert_called_once()
