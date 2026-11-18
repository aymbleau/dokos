import json
from email import message_from_string
from io import BytesIO
from unittest.mock import patch

import frappe
from pypdf import PdfWriter

from erpnext.accounts.doctype.bank_transaction.receipt_request import (
	ReceiptRequest,
	get_receipt_page,
	upload_receipt,
)
from erpnext.accounts.doctype.bank_transaction.test_bank_transaction import (
	add_transaction,
	create_bank_account,
	create_gl_account,
)
from erpnext.tests.utils import ERPNextTestSuite


def make_pdf() -> bytes:
	writer = PdfWriter()
	writer.add_blank_page(width=100, height=100)
	buffer = BytesIO()
	writer.write(buffer)
	return buffer.getvalue()


PDF = make_pdf()
HOOK_CALLS = []
HOOK = "erpnext.accounts.doctype.bank_transaction.test_receipt_request."


def record_receipt(transaction, file_doc):
	HOOK_CALLS.append((transaction.name, file_doc.name))


def failing_receipt_hook(transaction, file_doc):
	raise ValueError("hook failure")


def make_user(email: str, roles: list[str], user_type: str = "System User") -> str:
	if not frappe.db.exists("User", email):
		user = frappe.get_doc(
			{
				"doctype": "User",
				"email": email,
				"first_name": email.split("@")[0],
				"user_type": user_type,
				"send_welcome_email": 0,
			}
		)
		user.insert(ignore_permissions=True)
		if roles:
			user.add_roles(*roles)
	return email


class TestReceiptRequest(ERPNextTestSuite):
	def setUp(self):
		identifier = frappe.generate_hash(length=8)
		self.holder = make_user("receipt.holder@example.com", ["Employee"])
		self.stranger = make_user("receipt.stranger@example.com", ["Employee"])
		self.accountant = make_user("receipt.accountant@example.com", ["Accounts User"])
		self.bank_account = create_bank_account(
			gl_account=create_gl_account("_Test Card " + identifier),
			bank_account_name="Card " + identifier,
		)
		frappe.db.set_value(
			"Bank Account", self.bank_account, {"is_credit_card": 1, "card_holder": self.holder}
		)
		self.transaction = add_transaction(self.bank_account, "Train ticket", "2026-10-01", withdrawal=42)

	def tearDown(self):
		frappe.set_user("Administrator")

	def request_as_accountant(self):
		frappe.set_user(self.accountant)
		return self.transaction.request_receipt()

	def test_request_sets_status_assigns_and_emails_the_holder(self):
		self.assertEqual(self.request_as_accountant(), self.holder)

		self.transaction.reload()
		self.assertEqual(self.transaction.receipt_status, "Requested")
		self.assertEqual(self.transaction.receipt_holder, self.holder)
		self.assertTrue(
			frappe.db.exists(
				"ToDo",
				{
					"reference_type": "Bank Transaction",
					"reference_name": self.transaction.name,
					"allocated_to": self.holder,
					"status": "Open",
				},
			)
		)
		email = frappe.get_all(
			"Email Queue",
			filters={"reference_doctype": "Bank Transaction", "reference_name": self.transaction.name},
			pluck="name",
		)
		self.assertTrue(email)
		mime = message_from_string(frappe.get_doc("Email Queue", email[0]).message)
		message = "".join(
			part.get_payload(decode=True).decode()
			for part in mime.walk()
			if part.get_content_maintype() == "text"
		)
		self.assertIn(f"/app/receipt-request?transaction={self.transaction.name}", message)

	def test_request_needs_a_card_holder(self):
		frappe.db.set_value("Bank Account", self.bank_account, "card_holder", None)
		with self.assertRaises(frappe.ValidationError):
			self.request_as_accountant()

	def test_request_needs_a_credit_card_account(self):
		frappe.db.set_value("Bank Account", self.bank_account, "is_credit_card", 0)
		with self.assertRaises(frappe.ValidationError):
			self.request_as_accountant()

	def test_card_holder_is_cleared_when_the_account_is_not_a_credit_card(self):
		account = frappe.get_doc("Bank Account", self.bank_account)
		account.is_credit_card = 0
		account.card_holder = self.holder
		account.save()
		self.assertFalse(account.card_holder)

	def test_request_is_reserved_to_accounts_users(self):
		frappe.set_user(self.holder)
		with self.assertRaises(frappe.PermissionError):
			self.transaction.request_receipt()

	def test_portal_only_holder_is_refused(self):
		portal_holder = make_user("receipt.portal@example.com", [], user_type="Website User")
		frappe.db.set_value("Bank Account", self.bank_account, "card_holder", portal_holder)
		with self.assertRaises(frappe.ValidationError):
			self.request_as_accountant()
		self.assertFalse(frappe.db.exists("Email Queue", {"reference_name": self.transaction.name}))

	def test_page_sends_a_reader_to_the_form(self):
		frappe.set_user(self.accountant)
		self.assertEqual(get_receipt_page(self.transaction.name), {"open_form": True})

	def test_page_sends_the_assigned_holder_to_the_form(self):
		self.request_as_accountant()
		frappe.set_user(self.holder)
		self.assertEqual(get_receipt_page(self.transaction.name), {"open_form": True})

	def test_page_gives_the_holder_the_summary_when_the_form_is_closed(self):
		self.request_as_accountant()
		# The assignment shares the document; without the share the holder cannot read it.
		frappe.set_user("Administrator")
		frappe.share.remove("Bank Transaction", self.transaction.name, self.holder)
		frappe.set_user(self.holder)
		data = get_receipt_page(self.transaction.name)
		self.assertFalse(data["open_form"])
		self.assertEqual(data["summary"]["name"], self.transaction.name)

	def test_page_hides_missing_and_forbidden_transactions(self):
		self.request_as_accountant()
		frappe.set_user(self.stranger)
		for name in (self.transaction.name, "ACC-BTN-DOES-NOT-EXIST"):
			with self.assertRaises(frappe.PermissionError):
				get_receipt_page(name)

	def test_requested_holder_uploads_and_status_becomes_received(self):
		self.request_as_accountant()
		self.transaction.reload()

		frappe.set_user(self.holder)
		file_name = ReceiptRequest(self.transaction).receive("ticket.pdf", PDF)

		file_doc = frappe.get_doc("File", file_name)
		self.assertEqual(file_doc.attached_to_name, self.transaction.name)
		self.assertTrue(file_doc.is_private)
		self.assertEqual(
			frappe.db.get_value("Bank Transaction", self.transaction.name, "receipt_status"), "Received"
		)

	def test_other_users_cannot_upload(self):
		self.request_as_accountant()
		self.transaction.reload()

		for user in (self.stranger, "Guest"):
			frappe.set_user(user)
			with self.assertRaises(frappe.PermissionError):
				ReceiptRequest(self.transaction).receive("ticket.pdf", PDF)

	def test_holder_cannot_upload_before_the_request(self):
		frappe.set_user(self.holder)
		with self.assertRaises(frappe.PermissionError):
			ReceiptRequest(self.transaction).receive("ticket.pdf", PDF)

	def test_accounts_user_can_upload_directly(self):
		frappe.set_user(self.accountant)
		ReceiptRequest(self.transaction).receive("ticket.pdf", PDF)
		self.assertEqual(
			frappe.db.get_value("Bank Transaction", self.transaction.name, "receipt_status"), "Received"
		)

	def test_received_hook_runs_and_a_failing_hook_keeps_the_receipt(self):
		real_get_hooks = frappe.get_hooks

		def get_hooks(hook=None, *args, **kwargs):
			if hook == "bank_transaction_receipt_received":
				return [HOOK + "failing_receipt_hook", HOOK + "record_receipt"]
			return real_get_hooks(hook, *args, **kwargs)

		HOOK_CALLS.clear()
		frappe.set_user(self.accountant)
		with patch("frappe.get_hooks", side_effect=get_hooks):
			file_name = ReceiptRequest(self.transaction).receive("ticket.pdf", PDF)

		self.assertEqual(HOOK_CALLS, [(self.transaction.name, file_name)])
		self.assertTrue(frappe.db.exists("File", file_name))

	def test_broken_pdf_is_refused(self):
		frappe.set_user(self.accountant)
		with self.assertRaises(frappe.ValidationError):
			ReceiptRequest(self.transaction).receive("broken.pdf", b"%PDF-1.4 truncated")

	def test_only_pdf_and_images_are_accepted(self):
		frappe.set_user(self.accountant)
		for file_name, content in (
			("page.html", b"<script>1</script>"),
			("logo.svg", b"<svg/>"),
			("a.pdf", b""),
		):
			with self.assertRaises(frappe.ValidationError):
				ReceiptRequest(self.transaction).receive(file_name, content)

	def test_not_needed_closes_the_request(self):
		frappe.set_user(self.accountant)
		self.transaction.mark_receipt_not_needed()
		self.transaction.reload()
		self.assertEqual(self.transaction.receipt_status, "Not needed")

		frappe.set_user(self.holder)
		with self.assertRaises(frappe.PermissionError):
			ReceiptRequest(self.transaction).receive("ticket.pdf", PDF)

	def test_endpoint_hides_missing_transactions(self):
		frappe.set_user(self.holder)
		with self.assertRaises(frappe.PermissionError):
			upload_receipt("ACC-BTN-DOES-NOT-EXIST")

	def test_portal_summary_lists_file_names_only(self):
		self.request_as_accountant()
		self.transaction.reload()
		frappe.set_user(self.holder)
		ReceiptRequest(self.transaction).receive("ticket.pdf", PDF)

		summary = ReceiptRequest(self.transaction).get_summary()
		self.assertEqual(summary["files"], ["ticket.pdf"])
		self.assertEqual(json.loads(json.dumps(summary))["receipt_status"], "Received")
