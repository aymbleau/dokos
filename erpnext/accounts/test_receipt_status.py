import frappe

from erpnext.accounts.doctype.bank_transaction.bank_transaction import unreconcile_transaction
from erpnext.accounts.doctype.bank_transaction.test_bank_transaction import (
	add_transaction,
	pay_purchase_invoice,
)
from erpnext.accounts.doctype.bank_transaction.test_receipt_request import (
	ReceiptTestCase,
	attach,
	reconcile,
)
from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry
from erpnext.accounts.doctype.sales_invoice.test_sales_invoice import create_sales_invoice
from erpnext.accounts.receipt_status import ReceiptEvidence
from erpnext.patches.dokos.v5_0.set_receipt_status_for_existing_bank_transactions import execute as run_patch


class TestReceiptStatus(ReceiptTestCase):
	def setUp(self):
		super().setUp()
		self.payment = pay_purchase_invoice(self.gl_account, "Receipt Supplier", 42, "Ticket 2", "2026-10-01")
		self.invoice = self.payment.references[0].reference_name

	def reconcile_payment(self):
		reconcile(self.transaction.name, self.payment, 42)

	def receive_sales_payment(self):
		invoice = create_sales_invoice(rate=100)
		payment = get_payment_entry("Sales Invoice", invoice.name, bank_account=self.gl_account)
		payment.reference_no = "Sale 1"
		payment.reference_date = "2026-10-01"
		payment.insert()
		payment.submit()
		deposit = add_transaction(self.bank_account, "Customer payment", "2026-10-01", deposit=100)
		reconcile(deposit.name, payment, 100)
		return deposit

	def test_file_on_the_transaction(self):
		self.assertFalse(self.status())
		attach("Bank Transaction", self.transaction.name)
		self.assertEqual(self.status(), "Received")

	def test_file_on_the_voucher(self):
		self.reconcile_payment()
		self.assertFalse(self.status())
		attach("Payment Entry", self.payment.name)
		self.assertEqual(self.status(), "Received")

	def test_file_on_the_invoice_behind_the_payment_entry(self):
		attach("Purchase Invoice", self.invoice)
		self.assertFalse(self.status())
		self.reconcile_payment()
		self.assertEqual(self.status(), "Received")

	def test_file_added_to_the_invoice_after_reconciliation(self):
		self.reconcile_payment()
		attach("Purchase Invoice", self.invoice)
		self.assertEqual(self.status(), "Received")

	def test_sales_invoice_needs_no_file(self):
		deposit = self.receive_sales_payment()
		self.assertEqual(self.status(deposit.name), "Received")

	def test_file_removed_goes_back_to_requested(self):
		self.request()
		file = attach("Bank Transaction", self.transaction.name)
		self.assertEqual(self.status(), "Received")
		self.assertFalse(self.open_todos())

		frappe.delete_doc("File", file, ignore_permissions=True)
		self.assertEqual(self.status(), "Requested")

	def test_unreconcile_removes_the_voucher_evidence(self):
		attach("Payment Entry", self.payment.name)
		self.reconcile_payment()
		self.assertEqual(self.status(), "Received")

		unreconcile_transaction(self.transaction.name)
		self.assertFalse(self.status())

	def test_not_needed_is_never_changed(self):
		self.transaction.db_set("receipt_status", "Not needed")
		attach("Bank Transaction", self.transaction.name)
		self.assertEqual(self.status(), "Not needed")

	def test_unrelated_file_is_ignored(self):
		attach("User", "Administrator", "avatar.png")
		self.assertFalse(self.status())

	def test_evidence_documents_reach_the_paid_invoice(self):
		self.reconcile_payment()
		self.transaction.reload()
		self.assertEqual(
			ReceiptEvidence(self.transaction).get_documents(),
			[
				("Bank Transaction", self.transaction.name),
				("Payment Entry", self.payment.name),
				("Purchase Invoice", self.invoice),
			],
		)

	def test_patch_marks_the_justified_transactions(self):
		self.reconcile_payment()
		other = add_transaction(self.bank_account, "Parking", "2026-10-02", withdrawal=5)
		deposit = self.receive_sales_payment()
		own = add_transaction(self.bank_account, "Fuel", "2026-10-03", withdrawal=60)
		attach("Purchase Invoice", self.invoice)
		attach("Bank Transaction", own.name)
		skipped = add_transaction(self.bank_account, "Fee", "2026-10-04", withdrawal=1)
		attach("Bank Transaction", skipped.name)
		frappe.db.set_value(
			"Bank Transaction",
			{"name": ("in", [self.transaction.name, deposit.name, own.name, other.name])},
			"receipt_status",
			"",
		)
		skipped.db_set("receipt_status", "Not needed")

		run_patch()
		run_patch()

		self.assertEqual(self.status(), "Received")
		self.assertEqual(self.status(deposit.name), "Received")
		self.assertEqual(self.status(own.name), "Received")
		self.assertFalse(self.status(other.name))
		self.assertEqual(self.status(skipped.name), "Not needed")
