from unittest.mock import patch

import frappe

from erpnext.accounts.doctype.bank_transaction.test_bank_transaction import pay_purchase_invoice
from erpnext.accounts.doctype.bank_transaction.test_receipt_request import (
	ReceiptTestCase,
	attach,
	make_user,
	reconcile,
)
from erpnext.accounts.receipt_files import get_receipt_overview


class TestReceiptFiles(ReceiptTestCase):
	def setUp(self):
		super().setUp()
		self.payment = pay_purchase_invoice(self.gl_account, "Drawer Supplier", 42, "Hotel 10", "2026-10-02")
		self.invoice = self.payment.references[0].reference_name
		reconcile(self.transaction.name, self.payment, 42)
		attach("Bank Transaction", self.transaction.name, "hotel-card.pdf")
		attach("Payment Entry", self.payment.name, "hotel-payment.pdf")
		attach("Purchase Invoice", self.invoice, "hotel-invoice.png")
		self.reader = make_user("receipt.reader@example.com", ["Accounts User"])

	def names(self, doctype: str, name: str) -> set[str]:
		return {file["file_name"] for file in get_receipt_overview(doctype, name)["files"]}

	def test_bank_transaction_reaches_the_invoice_behind_its_payment_entry(self):
		self.assertEqual(
			self.names("Bank Transaction", self.transaction.name),
			{"hotel-card.pdf", "hotel-payment.pdf", "hotel-invoice.png"},
		)

	def test_invoice_reaches_its_bank_transaction_through_the_payment_entry(self):
		overview = get_receipt_overview("Purchase Invoice", self.invoice)
		self.assertEqual(
			[(row["doctype"], row["name"]) for row in overview["documents"]],
			[
				("Purchase Invoice", self.invoice),
				("Payment Entry", self.payment.name),
				("Bank Transaction", self.transaction.name),
			],
		)
		self.assertEqual([row["name"] for row in overview["transactions"]], [self.transaction.name])

	def test_overview_shape(self):
		overview = get_receipt_overview("Bank Transaction", self.transaction.name)
		documents = {(row["doctype"], row["name"]) for row in overview["documents"]}
		for file in overview["files"]:
			self.assertIn((file["attached_to_doctype"], file["attached_to_name"]), documents)
		image = next(file for file in overview["files"] if file["file_name"] == "hotel-invoice.png")
		self.assertTrue(image["is_image"])
		self.assertFalse(image["is_pdf"])
		self.assertTrue(all(row["can_write"] for row in overview["documents"]))

		transaction = overview["transactions"][0]
		self.assertEqual(transaction["name"], self.transaction.name)
		self.assertEqual(transaction["receipt_status"], "Received")
		self.assertTrue(transaction["can_manage"])
		self.assertTrue(transaction["can_upload"])

	def test_document_without_transaction_has_no_transactions(self):
		other = pay_purchase_invoice(self.gl_account, "Drawer Supplier", 10, "Hotel 11", "2026-10-03")
		overview = get_receipt_overview("Payment Entry", other.name)
		self.assertEqual(overview["transactions"], [])
		self.assertEqual(overview["documents"][0]["name"], other.name)

	def test_user_without_read_permission_gets_nothing(self):
		frappe.set_user(self.stranger)
		with self.assertRaises(frappe.PermissionError):
			get_receipt_overview("Bank Transaction", self.transaction.name)

	def test_doctype_outside_the_hook_list_is_refused(self):
		with self.assertRaises(frappe.PermissionError):
			get_receipt_overview("User", "Administrator")

	def test_linked_document_without_read_permission_is_left_out(self):
		frappe.set_user(self.reader)
		real_has_permission = frappe.has_permission

		def deny_payment_entries(doctype, *args, **kwargs):
			if doctype == "Payment Entry":
				return False
			return real_has_permission(doctype, *args, **kwargs)

		with patch("frappe.has_permission", side_effect=deny_payment_entries):
			overview = get_receipt_overview("Bank Transaction", self.transaction.name)

		self.assertNotIn("Payment Entry", {row["doctype"] for row in overview["documents"]})
		self.assertEqual(
			{file["file_name"] for file in overview["files"]}, {"hotel-card.pdf", "hotel-invoice.png"}
		)
