# Copyright (c) 2026, Dokos SAS and contributors
# See license.txt

import importlib
from unittest.mock import MagicMock, patch

import frappe

from erpnext.accounts.doctype.bank_transaction.test_bank_transaction import (
	create_bank_account,
	create_gl_account,
)
from erpnext.accounts.doctype.payment_entry.test_payment_entry import get_payment_entry
from erpnext.accounts.doctype.sales_invoice.test_sales_invoice import create_sales_invoice
from erpnext.tests.utils import ERPNextTestSuite

# The auto reconciliation and the bank reconciliation page each ship a copy of the matcher.
MODULES = (
	"erpnext.accounts.doctype.bank_transaction.auto_reconciliation.gocardless_reconciliation",
	"erpnext.accounts.page.bank_reconciliation.gocardless_reconciliation",
)
PAYMENT_ID = "PM_TEST_000001"


class TestGoCardlessReconciliation(ERPNextTestSuite):
	def setUp(self):
		uniq = frappe.generate_hash(length=10)
		self.gl_account = create_gl_account("_Test GoCardless Bank " + uniq)
		create_bank_account(gl_account=self.gl_account, bank_account_name="GoCardless Account " + uniq)
		self.invoice = create_sales_invoice(qty=1, rate=320)

	def _reconciliation(self, module, metadata):
		gocardless_module = importlib.import_module(module)
		reconciliation = gocardless_module.GoCardlessReconciliation.__new__(
			gocardless_module.GoCardlessReconciliation
		)
		reconciliation.gocardless_settings = MagicMock()
		reconciliation.documents = []
		reconciliation.payouts = [MagicMock(links=MagicMock(payment=PAYMENT_ID))]
		self._payments_api = patch.object(
			gocardless_module,
			"GoCardlessPayments",
			return_value=MagicMock(get=MagicMock(return_value=MagicMock(metadata=metadata))),
		)
		self._payments_api.start()
		self.addCleanup(self._payments_api.stop)
		return reconciliation

	def _book_payment_entry(self):
		"""What the payment webhook does through ``on_payment_authorized``."""
		payment_entry = get_payment_entry("Sales Invoice", self.invoice.name, bank_account=self.gl_account)
		payment_entry.reference_no = PAYMENT_ID
		payment_entry.reference_date = frappe.utils.today()
		payment_entry.insert()
		payment_entry.submit()
		return payment_entry

	def _metadata(self):
		return {"reference_doctype": "Sales Invoice", "reference_name": self.invoice.name}

	def test_missing_payment_entry_is_created_from_the_payment_metadata(self):
		for module in MODULES:
			with self.subTest(module=module):
				reconciliation = self._reconciliation(module, self._metadata())
				created = []
				original_run_method = frappe.model.document.Document.run_method
				frappe.db.savepoint("test_gocardless_payment")

				def book(document, method, *args, **kwargs):
					if method != "on_payment_authorized":
						return original_run_method(document, method, *args, **kwargs)
					created.append(kwargs)
					self._book_payment_entry()

				with patch("frappe.model.document.Document.run_method", autospec=True, side_effect=book):
					reconciliation.get_payment_references()

				self.assertEqual(
					created, [{"status": "Paid", "reference_no": PAYMENT_ID}], "the webhook hook is reused"
				)
				self.assertEqual(len(reconciliation.documents), 1)
				self.assertEqual(reconciliation.documents[0].reference_no, PAYMENT_ID)
				frappe.db.rollback(save_point="test_gocardless_payment")

	def test_existing_payment_entry_is_not_duplicated(self):
		payment_entry = self._book_payment_entry()
		for module in MODULES:
			with self.subTest(module=module):
				reconciliation = self._reconciliation(module, self._metadata())
				with patch("frappe.model.document.Document.run_method") as run_method:
					reconciliation.get_payment_references()

				run_method.assert_not_called()
				self.assertEqual([d.name for d in reconciliation.documents], [payment_entry.name])

	def test_reconciled_payment_entry_is_left_alone(self):
		payment_entry = self._book_payment_entry()
		payment_entry.db_set("status", "Reconciled")
		for module in MODULES:
			with self.subTest(module=module):
				reconciliation = self._reconciliation(module, self._metadata())
				with patch("frappe.model.document.Document.run_method") as run_method:
					reconciliation.get_payment_references()

				run_method.assert_not_called()
				self.assertEqual(reconciliation.documents, [])

	def test_payment_without_reference_metadata_is_skipped(self):
		for module in MODULES:
			with self.subTest(module=module):
				reconciliation = self._reconciliation(module, {})
				with patch("frappe.model.document.Document.run_method") as run_method:
					reconciliation.get_payment_references()

				run_method.assert_not_called()
				self.assertEqual(reconciliation.documents, [])

	def test_failed_settlement_is_logged_and_does_not_stop_the_reconciliation(self):
		for module in MODULES:
			with self.subTest(module=module):
				reconciliation = self._reconciliation(module, self._metadata())
				with (
					patch("frappe.model.document.Document.run_method", side_effect=frappe.ValidationError),
					patch("frappe.log_error") as log_error,
				):
					reconciliation.get_payment_references()

				log_error.assert_called_once()
				self.assertEqual(reconciliation.documents, [])
