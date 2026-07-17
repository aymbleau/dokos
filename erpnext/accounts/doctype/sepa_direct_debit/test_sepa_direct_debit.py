# Copyright (c) 2019, Dokos SAS and Contributors
# See license.txt

import unittest
from unittest.mock import MagicMock, patch

import frappe
from frappe.utils import add_days, getdate, nowdate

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

	def test_validate_collection_date_rejects_a_past_date(self):
		doc = self._doc()
		doc.collection_date = add_days(nowdate(), -1)
		with self.assertRaises(frappe.ValidationError):
			doc.validate_collection_date()

	def test_validate_collection_date_allows_a_future_date(self):
		doc = self._doc()
		doc.collection_date = add_days(nowdate(), 3)
		doc.validate_collection_date()  # must not raise

	def test_collection_date_feeds_the_file_not_the_reference_date(self):
		# ReqdColltnDt must come from the document's collection_date, not from the
		# payment entry's reference date (the creation day), which is the bug that
		# made banks reject the file as a same-day collection.
		doc = self._doc()
		doc.direct_debit_type = "First"
		doc.collection_date = add_days(nowdate(), 4)
		doc.append(
			"payment_entries",
			{
				"against_account": "Customer A",
				"payment_document": "Payment Entry",
				"payment_entry": "PE-1",
				"reference_date": nowdate(),  # same day: the old, wrong source
				"amount": 100,
			},
		)

		mandate = frappe._dict(bank_account="BA-1", mandate="RUM-1", creation_date=nowdate())
		payment_entry = frappe._dict(references=[frappe._dict(reference_name="INV-1")], reference_no="E2E-1")
		sepa = MagicMock()

		with patch.object(frappe.db, "exists", return_value=True), patch.object(
			frappe, "get_all", return_value=[frappe._dict(name="M-1")]
		), patch.object(
			frappe.db, "get_value", return_value=("FR7600000000000000", "BICXXXXX")
		), patch.object(frappe, "get_doc", side_effect=[mandate, payment_entry]), patch.object(
			doc, "save_sepa_export"
		):
			doc.add_dd_payments(sepa, frappe._dict(reference_prefix="ACME"))

		sepa.add_payment.assert_called_once()
		payment = sepa.add_payment.call_args[0][0]
		self.assertEqual(payment["collection_date"], getdate(doc.collection_date))
		self.assertNotEqual(payment["collection_date"], getdate(nowdate()))
