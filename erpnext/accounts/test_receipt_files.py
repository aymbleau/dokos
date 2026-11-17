import json

import frappe

from erpnext.accounts.doctype.bank_reconciliation_tool.bank_reconciliation_tool import reconcile_vouchers
from erpnext.accounts.doctype.bank_transaction.test_bank_transaction import (
	add_transaction,
	create_bank_account,
	create_gl_account,
	pay_purchase_invoice,
)
from erpnext.accounts.doctype.bank_transaction.test_receipt_request import PDF, make_user
from erpnext.accounts.receipt_files import get_receipt_files
from erpnext.tests.utils import ERPNextTestSuite


def attach(doctype: str, name: str, file_name: str) -> str:
	return (
		frappe.get_doc(
			{
				"doctype": "File",
				"file_name": file_name,
				"attached_to_doctype": doctype,
				"attached_to_name": name,
				"is_private": 1,
				"content": PDF,
			}
		)
		.insert(ignore_permissions=True)
		.name
	)


class TestReceiptFiles(ERPNextTestSuite):
	def setUp(self):
		identifier = frappe.generate_hash(length=8)
		gl_account = create_gl_account("_Test Drawer " + identifier)
		bank_account = create_bank_account(gl_account=gl_account, bank_account_name="Drawer " + identifier)
		self.transaction = add_transaction(bank_account, "Hotel", "2026-10-02", withdrawal=690)
		self.payment = pay_purchase_invoice(gl_account, "Drawer Supplier", 690, "Hotel 10", "2026-10-02")
		reconcile_vouchers(
			self.transaction.name,
			json.dumps(
				[{"payment_doctype": "Payment Entry", "payment_name": self.payment.name, "amount": 690}]
			),
		)
		attach("Bank Transaction", self.transaction.name, "hotel-card.pdf")
		attach("Payment Entry", self.payment.name, "hotel-invoice.pdf")
		self.reader = make_user("receipt.reader@example.com", ["Accounts User"])
		self.outsider = make_user("receipt.outsider@example.com", ["Employee"])

	def tearDown(self):
		frappe.set_user("Administrator")

	def names(self, doctype: str, name: str) -> set[str]:
		return {file["file_name"] for file in get_receipt_files(doctype, name)}

	def test_bank_transaction_shows_its_own_and_its_voucher_files(self):
		self.assertEqual(
			self.names("Bank Transaction", self.transaction.name), {"hotel-card.pdf", "hotel-invoice.pdf"}
		)

	def test_voucher_shows_its_own_and_its_bank_transaction_files(self):
		self.assertEqual(
			self.names("Payment Entry", self.payment.name), {"hotel-card.pdf", "hotel-invoice.pdf"}
		)

	def test_file_entries_carry_a_preview_kind(self):
		file = get_receipt_files("Bank Transaction", self.transaction.name)[0]
		self.assertTrue(file["is_pdf"])
		self.assertFalse(file["is_image"])

	def test_user_without_read_permission_gets_nothing(self):
		frappe.set_user(self.outsider)
		with self.assertRaises(frappe.PermissionError):
			get_receipt_files("Bank Transaction", self.transaction.name)

	def test_doctype_outside_the_hook_list_is_refused(self):
		with self.assertRaises(frappe.PermissionError):
			get_receipt_files("User", "Administrator")

	def test_linked_document_without_read_permission_is_left_out(self):
		frappe.set_user(self.reader)
		real_has_permission = frappe.has_permission

		def deny_payment_entries(doctype, *args, **kwargs):
			if doctype == "Payment Entry":
				return False
			return real_has_permission(doctype, *args, **kwargs)

		frappe.has_permission = deny_payment_entries
		try:
			self.assertEqual(self.names("Bank Transaction", self.transaction.name), {"hotel-card.pdf"})
		finally:
			frappe.has_permission = real_has_permission
