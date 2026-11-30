import json
from email import message_from_string
from io import BytesIO
from unittest.mock import patch

import frappe
from frappe.utils import add_days, now_datetime
from pypdf import PdfWriter

from erpnext.accounts.doctype.bank_reconciliation_tool.bank_reconciliation_tool import reconcile_vouchers
from erpnext.accounts.doctype.bank_transaction.receipt_mail import send_receipt_reminders
from erpnext.accounts.doctype.bank_transaction.receipt_request import (
	get_default_holder,
	mark_receipts_needed,
	mark_receipts_not_needed,
	request_receipts,
	upload_receipt,
)
from erpnext.accounts.doctype.bank_transaction.test_bank_transaction import (
	add_transaction,
	create_bank_account,
	create_gl_account,
	pay_purchase_invoice,
)
from erpnext.setup.doctype.employee.test_employee import make_employee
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


def attach(doctype: str, name: str, file_name: str = "receipt.pdf") -> str:
	file_doc = frappe.get_doc(
		{
			"doctype": "File",
			"file_name": file_name,
			"attached_to_doctype": doctype,
			"attached_to_name": name,
			"is_private": 1,
			"content": PDF,
		}
	)
	return file_doc.insert(ignore_permissions=True).name


def reconcile(transaction: str, payment_entry, amount: float) -> None:
	reconcile_vouchers(
		transaction,
		json.dumps(
			[{"payment_doctype": "Payment Entry", "payment_name": payment_entry.name, "amount": amount}]
		),
	)


def upload(transaction: str | None, file_name: str = "ticket.pdf", content: bytes = PDF) -> dict:
	"""Call the upload method the way `frappe.handler.upload_file` does."""
	frappe.local.form_dict = frappe._dict(docname=transaction, doctype=None)
	frappe.local.uploaded_file = content
	frappe.local.uploaded_filename = file_name
	return upload_receipt()


def emails_to(user: str) -> list[str]:
	return frappe.get_all("Email Queue Recipient", filters={"recipient": user}, pluck="parent")


def email_text(queue_name: str) -> str:
	mime = message_from_string(frappe.get_doc("Email Queue", queue_name).message)
	return "".join(
		part.get_payload(decode=True).decode()
		for part in mime.walk()
		if part.get_content_maintype() == "text"
	)


class ReceiptTestCase(ERPNextTestSuite):
	"""Users, a bank account and a withdrawal shared by the receipt tests."""

	def setUp(self):
		super().setUp()
		identifier = frappe.generate_hash(length=8)
		self.holder = make_user("receipt.holder@example.com", ["Employee"])
		self.stranger = make_user("receipt.stranger@example.com", ["Employee"])
		self.accountant = make_user("receipt.accountant@example.com", ["Accounts User"])
		self.gl_account = create_gl_account("_Test Receipt " + identifier)
		self.bank_account = create_bank_account(
			gl_account=self.gl_account, bank_account_name="Receipt " + identifier
		)
		self.transaction = add_transaction(self.bank_account, "Train ticket", "2026-10-01", withdrawal=42)

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.local.form_dict = frappe._dict()
		frappe.local.uploaded_file = None
		frappe.local.uploaded_filename = None
		super().tearDown()

	def status(self, name: str | None = None) -> str:
		return frappe.db.get_value("Bank Transaction", name or self.transaction.name, "receipt_status")

	def open_todos(self, name: str | None = None, user: str | None = None) -> list[str]:
		return frappe.get_all(
			"ToDo",
			filters={
				"reference_type": "Bank Transaction",
				"reference_name": name or self.transaction.name,
				"allocated_to": user or self.holder,
				"status": "Open",
			},
			pluck="name",
		)

	def request(self, *names: str, message: str | None = None) -> dict:
		frappe.set_user(self.accountant)
		result = request_receipts(list(names) or [self.transaction.name], self.holder, message)
		frappe.set_user("Administrator")
		return result


class TestReceiptRequest(ReceiptTestCase):
	def test_batch_request_sends_one_email_and_opens_one_todo_each(self):
		other = add_transaction(self.bank_account, "Hotel", "2026-10-02", withdrawal=120)
		before = len(emails_to(self.holder))

		result = self.request(self.transaction.name, other.name, message="<b>Before Friday</b>")

		self.assertEqual(result["requested"], [self.transaction.name, other.name])
		self.assertEqual(result["skipped"], [])
		for name in (self.transaction.name, other.name):
			self.assertEqual(self.status(name), "Requested")
			self.assertEqual(len(self.open_todos(name)), 1)
			self.assertEqual(
				frappe.db.get_value("Bank Transaction", name, "receipt_requested_by"), self.accountant
			)
		self.assertFalse(
			frappe.db.exists("Notification Log", {"for_user": self.holder, "type": "Assignment"})
		)

		emails = emails_to(self.holder)
		self.assertEqual(len(emails), before + 1)
		text = email_text(emails[-1])
		self.assertIn(self.transaction.name, text)
		self.assertIn(other.name, text)
		self.assertIn("receipt_status=Requested", text)
		self.assertIn("&lt;b&gt;Before Friday&lt;/b&gt;", text)

	def test_request_works_on_any_bank_account_and_shares_the_transaction(self):
		self.request()
		self.assertTrue(
			frappe.db.exists(
				"DocShare",
				{
					"share_doctype": "Bank Transaction",
					"share_name": self.transaction.name,
					"user": self.holder,
				},
			)
		)

	def test_request_again_keeps_one_todo(self):
		self.request()
		self.request()
		self.assertEqual(len(self.open_todos()), 1)

	def test_received_and_not_needed_transactions_are_skipped(self):
		other = add_transaction(self.bank_account, "Bank fee", "2026-10-02", withdrawal=3)
		self.transaction.db_set("receipt_status", "Received")
		other.db_set("receipt_status", "Not needed")
		result = self.request(self.transaction.name, other.name)
		self.assertEqual(result["requested"], [])
		self.assertEqual(result["skipped"], [self.transaction.name, other.name])
		self.assertFalse(self.open_todos())

	def test_request_again_is_a_reminder(self):
		self.request()
		self.transaction.db_set("receipt_reminded_on", now_datetime())
		before = len(emails_to(self.holder))
		result = self.request()
		self.assertEqual(result["requested"], [self.transaction.name])
		self.assertFalse(
			frappe.db.get_value("Bank Transaction", self.transaction.name, "receipt_reminded_on")
		)
		self.assertEqual(len(emails_to(self.holder)), before + 1)

	def test_request_needs_write_permission(self):
		frappe.set_user(self.holder)
		with self.assertRaises(frappe.PermissionError):
			request_receipts([self.transaction.name], self.holder)

	def test_portal_user_cannot_be_asked(self):
		portal = make_user("receipt.portal@example.com", [], user_type="Website User")
		frappe.set_user(self.accountant)
		with self.assertRaises(frappe.ValidationError):
			request_receipts(json.dumps([self.transaction.name]), portal)
		self.assertFalse(self.status())

	def test_request_is_refused_when_sharing_is_disabled_and_the_holder_cannot_read(self):
		real = frappe.get_system_settings

		def settings(key):
			return 1 if key == "disable_document_sharing" else real(key)

		frappe.set_user(self.accountant)
		with patch("frappe.get_system_settings", side_effect=settings):
			with self.assertRaises(frappe.ValidationError):
				request_receipts([self.transaction.name], self.holder)
		self.assertFalse(self.status())
		self.assertFalse(self.open_todos())

	def test_draft_transaction_is_refused(self):
		draft = frappe.get_doc(
			{
				"doctype": "Bank Transaction",
				"description": "Draft",
				"date": "2026-10-03",
				"currency": "INR",
				"bank_account": self.bank_account,
				"company": "_Test Company",
				"withdrawal": 10,
			}
		).insert()
		frappe.set_user(self.accountant)
		with self.assertRaises(frappe.ValidationError):
			request_receipts([draft.name], self.holder)

	def test_default_holder_is_the_card_holder_then_the_employee(self):
		frappe.db.set_value(
			"Bank Account", self.bank_account, {"is_credit_card": 1, "card_holder": self.holder}
		)
		self.assertEqual(get_default_holder(self.transaction.name), self.holder)

		employee_user = make_user("receipt.employee@example.com", ["Employee"])
		employee = make_employee(employee_user, company="_Test Company")
		other_account = create_bank_account(
			gl_account=create_gl_account("_Test Receipt Other " + frappe.generate_hash(length=6)),
			bank_account_name="Receipt Other " + frappe.generate_hash(length=6),
		)
		refund = add_transaction(
			other_account, "Refund", "2026-10-04", withdrawal=15, party_type="Employee", party=employee
		)
		self.assertEqual(get_default_holder([refund.name]), employee_user)
		self.assertIsNone(get_default_holder([self.transaction.name, refund.name]))

	def test_not_needed_and_needed_again(self):
		self.request()
		frappe.set_user(self.accountant)
		mark_receipts_not_needed([self.transaction.name])
		self.assertEqual(self.status(), "Not needed")
		self.assertFalse(self.open_todos())

		mark_receipts_needed([self.transaction.name])
		self.assertEqual(self.status(), "Requested")
		self.assertEqual(len(self.open_todos()), 1)

	def test_not_needed_skips_received_transactions(self):
		missing = add_transaction(self.bank_account, "Bank fee", "2026-10-02", withdrawal=3)
		self.transaction.db_set("receipt_status", "Received")
		frappe.set_user(self.accountant)
		self.assertEqual(mark_receipts_not_needed([self.transaction.name, missing.name]), [missing.name])
		self.assertEqual(self.status(), "Received")
		self.assertEqual(self.status(missing.name), "Not needed")

	def test_needed_again_with_a_file_is_received(self):
		frappe.set_user(self.accountant)
		mark_receipts_not_needed([self.transaction.name])
		frappe.set_user("Administrator")
		attach("Bank Transaction", self.transaction.name)
		self.assertEqual(self.status(), "Not needed")

		frappe.set_user(self.accountant)
		mark_receipts_needed([self.transaction.name])
		self.assertEqual(self.status(), "Received")

	def test_reconciliation_keeps_the_receipt_todo_until_the_receipt_arrives(self):
		self.request()
		payment = pay_purchase_invoice(self.gl_account, "Receipt Supplier", 42, "Ticket 1", "2026-10-01")
		reconcile(self.transaction.name, payment, 42)

		self.assertEqual(
			frappe.db.get_value("Bank Transaction", self.transaction.name, "status"), "Reconciled"
		)
		self.assertEqual(self.status(), "Requested")
		self.assertEqual(len(self.open_todos()), 1)

		frappe.set_user(self.holder)
		upload(self.transaction.name)
		self.assertEqual(self.status(), "Received")
		self.assertFalse(self.open_todos())


class TestReceiptUpload(ReceiptTestCase):
	def test_holder_uploads_and_the_requester_is_told(self):
		self.request()
		frappe.set_user(self.holder)
		file = upload(self.transaction.name)

		self.assertEqual(file["attached_to_name"], self.transaction.name)
		self.assertTrue(file["is_private"])
		self.assertEqual(self.status(), "Received")
		self.assertFalse(self.open_todos())
		self.assertTrue(
			frappe.db.exists(
				"Notification Log",
				{"for_user": self.accountant, "type": "Alert", "document_name": self.transaction.name},
			)
		)

	def test_requester_who_uploads_is_not_told(self):
		self.request()
		frappe.set_user(self.accountant)
		upload(self.transaction.name)
		self.assertEqual(self.status(), "Received")
		self.assertFalse(frappe.db.exists("Notification Log", {"for_user": self.accountant, "type": "Alert"}))

	def test_other_users_and_missing_transactions_get_the_same_refusal(self):
		self.request()
		for user, name in (
			(self.stranger, self.transaction.name),
			("Guest", self.transaction.name),
			(self.holder, "ACC-BTN-DOES-NOT-EXIST"),
			(self.holder, None),
		):
			frappe.set_user(user)
			with self.assertRaises(frappe.PermissionError):
				upload(name)

	def test_holder_cannot_upload_before_the_request_or_once_not_needed(self):
		frappe.set_user(self.holder)
		with self.assertRaises(frappe.PermissionError):
			upload(self.transaction.name)

		self.request()
		frappe.set_user(self.accountant)
		mark_receipts_not_needed([self.transaction.name])
		frappe.set_user(self.holder)
		with self.assertRaises(frappe.PermissionError):
			upload(self.transaction.name)

	def test_received_hook_runs_and_a_failing_hook_keeps_the_receipt(self):
		real_get_hooks = frappe.get_hooks

		def get_hooks(hook=None, *args, **kwargs):
			if hook == "bank_transaction_receipt_received":
				return [HOOK + "failing_receipt_hook", HOOK + "record_receipt"]
			return real_get_hooks(hook, *args, **kwargs)

		HOOK_CALLS.clear()
		frappe.set_user(self.accountant)
		with patch("frappe.get_hooks", side_effect=get_hooks):
			file = upload(self.transaction.name)

		self.assertEqual(HOOK_CALLS, [(self.transaction.name, file["name"])])
		self.assertTrue(frappe.db.exists("File", file["name"]))

	def test_only_valid_pdf_and_images_are_accepted(self):
		frappe.set_user(self.accountant)
		for file_name, content in (
			("page.html", b"<script>1</script>"),
			("logo.svg", b"<svg/>"),
			("a.pdf", b""),
			("broken.pdf", b"%PDF-1.4 truncated"),
		):
			with self.assertRaises(frappe.ValidationError):
				upload(self.transaction.name, file_name, content)


class TestReceiptReminders(ReceiptTestCase):
	def setUp(self):
		super().setUp()
		frappe.db.set_single_value("Accounts Settings", "receipt_reminder_days", 7)

	def age(self, name: str, days: int) -> None:
		frappe.db.set_value("Bank Transaction", name, "receipt_requested_on", add_days(now_datetime(), -days))

	def test_one_reminder_per_holder_after_the_delay(self):
		other = add_transaction(self.bank_account, "Taxi", "2026-10-05", withdrawal=30)
		recent = add_transaction(self.bank_account, "Lunch", "2026-10-06", withdrawal=18)
		self.request(self.transaction.name, other.name, recent.name)
		self.age(self.transaction.name, 8)
		self.age(other.name, 10)
		self.age(recent.name, 2)
		sent_before = set(emails_to(self.holder))
		before = len(sent_before)

		send_receipt_reminders()

		# Not `[-1]`: the request and the reminder can share a creation second.
		reminders = set(emails_to(self.holder)) - sent_before
		self.assertEqual(len(reminders), 1)
		text = email_text(reminders.pop())
		self.assertIn(self.transaction.name, text)
		self.assertIn(other.name, text)
		self.assertNotIn(recent.name, text)
		self.assertTrue(frappe.db.get_value("Bank Transaction", other.name, "receipt_reminded_on"))
		self.assertFalse(frappe.db.get_value("Bank Transaction", recent.name, "receipt_reminded_on"))

		send_receipt_reminders()
		self.assertEqual(len(emails_to(self.holder)), before + 1)

	def test_zero_days_disables_the_reminder(self):
		frappe.db.set_single_value("Accounts Settings", "receipt_reminder_days", 0)
		self.request()
		self.age(self.transaction.name, 30)
		before = len(emails_to(self.holder))

		send_receipt_reminders()
		self.assertEqual(len(emails_to(self.holder)), before)
