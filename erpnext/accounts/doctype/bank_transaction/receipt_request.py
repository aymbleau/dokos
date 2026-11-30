"""Receipt flow of Bank Transactions: request, not needed / needed, upload."""

import json
import os
from typing import TYPE_CHECKING

import frappe
import frappe.share
from frappe import _
from frappe.desk.doctype.notification_log.notification_log import enqueue_create_notification
from frappe.utils import get_fullname, now_datetime
from pypdf.errors import PyPdfError

from erpnext.accounts.doctype.bank_transaction.receipt_mail import ReceiptMail
from erpnext.accounts.receipt_status import ReceiptEvidence, ReceiptToDo

if TYPE_CHECKING:
	from frappe.core.doctype.file.file import File

	from erpnext.accounts.doctype.bank_transaction.bank_transaction import BankTransaction

# Receipts are scans or photos. Anything that a browser could run (html, svg) is refused.
RECEIPT_EXTENSIONS = {".pdf", ".png", ".jpg", ".jpeg", ".gif", ".webp", ".heic"}
UPLOADABLE_STATUSES = ("Requested", "Received")
SKIPPED_STATUSES = ("Received", "Not needed")


def get_denied_message() -> str:
	return _("You are not allowed to add a receipt to this transaction")


class ReceiptTransactions:
	"""Bank Transactions named in a request, loaded and checked before anything changes."""

	def __init__(self, names: list[str] | str, ptype: str = "write"):
		self.names = parse_names(names)
		if not self.names:
			frappe.throw(_("Select at least one bank transaction"))
		self.docs = [self._load(name, ptype) for name in self.names]

	def check_open(self) -> None:
		for doc in self.docs:
			if not is_open_for_receipts(doc):
				frappe.throw(
					_("Bank transaction {0} must be submitted to have a receipt").format(
						frappe.bold(doc.name)
					)
				)

	def _load(self, name: str, ptype: str) -> "BankTransaction":
		doc = frappe.get_doc("Bank Transaction", name)
		doc.check_permission(ptype)
		return doc


class ReceiptRequest:
	"""Ask one holder for the receipts of several transactions, with one email."""

	def __init__(self, transactions: list["BankTransaction"], holder: str, message: str | None = None):
		self.transactions = transactions
		self.holder = holder
		self.message = (message or "").strip() or None
		self.lang = frappe.db.get_value("User", holder, "language") or frappe.local.lang

	def run(self) -> dict:
		self._check_holder()
		# A transaction already requested is requested again: that is a reminder.
		requested = [doc for doc in self.transactions if doc.get("receipt_status") not in SKIPPED_STATUSES]
		skipped = [doc.name for doc in self.transactions if doc.get("receipt_status") in SKIPPED_STATUSES]
		self._check_holder_access(requested)

		for transaction in requested:
			self._request(transaction)
		if requested:
			ReceiptMail(self.holder, requested, self.message).send()
		return {"requested": [doc.name for doc in requested], "skipped": skipped, "holder": self.holder}

	def _check_holder(self) -> None:
		if not frappe.db.exists("User", {"name": self.holder, "enabled": 1, "user_type": "System User"}):
			frappe.throw(
				_("{0} is not an enabled desk user: receipts can only be requested from desk users").format(
					frappe.bold(self.holder)
				)
			)

	def _check_holder_access(self, transactions: list["BankTransaction"]) -> None:
		if not frappe.get_system_settings("disable_document_sharing"):
			return
		for transaction in transactions:
			if not self._holder_can_read(transaction):
				frappe.throw(
					_(
						"{0} cannot read bank transaction {1} and document sharing is disabled. Give them read access to bank transactions first."
					).format(frappe.bold(self.holder), frappe.bold(transaction.name)),
					title=_("Missing Permission"),
				)

	def _request(self, transaction: "BankTransaction") -> None:
		previous = transaction.get("receipt_holder")
		if previous and previous != self.holder:
			ReceiptToDo(transaction).close(previous)

		transaction.db_set(
			{
				"receipt_status": "Requested",
				"receipt_holder": self.holder,
				"receipt_requested_by": frappe.session.user,
				"receipt_requested_on": now_datetime(),
				"receipt_reminded_on": None,
			}
		)
		ReceiptToDo(transaction).open(self.holder, get_todo_description(transaction, self.lang))
		if not self._holder_can_read(transaction):
			frappe.share.add_docshare(
				transaction.doctype,
				transaction.name,
				self.holder,
				read=1,
				flags={"ignore_share_permission": True},
			)

	def _holder_can_read(self, transaction: "BankTransaction") -> bool:
		return bool(frappe.has_permission(transaction.doctype, "read", doc=transaction, user=self.holder))


class ReceiptUpload:
	"""A receipt uploaded for one transaction, by its holder or by a user who can edit it."""

	def __init__(self, transaction: "BankTransaction"):
		self.transaction = transaction

	@classmethod
	def from_name(cls, name: str | None) -> "ReceiptUpload":
		# Same answer for a missing and a forbidden transaction: no existence leak.
		if not name or not frappe.db.exists("Bank Transaction", name):
			frappe.throw(get_denied_message(), frappe.PermissionError)
		return cls(frappe.get_doc("Bank Transaction", name))

	def can_upload(self, user: str) -> bool:
		if user == "Guest" or not is_open_for_receipts(self.transaction):
			return False
		return self._is_requested_holder(user) or self._can_write(user)

	def check_can_upload(self, user: str) -> None:
		if self.can_upload(user):
			return
		if user != "Guest" and self._can_write(user):
			frappe.throw(_("Receipts can only be added to a submitted bank transaction"))
		frappe.throw(get_denied_message(), frappe.PermissionError)

	def receive(self, file_name: str | None, content: bytes | None) -> "File":
		"""Attach the file privately to the transaction, then refresh its receipt status."""
		user = frappe.session.user
		self.check_can_upload(user)
		self._check_file(file_name, content)

		file_doc = frappe.get_doc(
			{
				"doctype": "File",
				"file_name": os.path.basename(file_name),
				"attached_to_doctype": self.transaction.doctype,
				"attached_to_name": self.transaction.name,
				"is_private": 1,
				"content": content,
			}
		)
		try:
			file_doc.insert(ignore_permissions=True)
		except PyPdfError:
			frappe.throw(_("This PDF file is not valid"), frappe.ValidationError)

		ReceiptEvidence(self.transaction).refresh()
		ReceiptToDo(self.transaction).close()
		self._run_received_hooks(file_doc)
		self._notify_requester(user)
		return file_doc

	def _is_requested_holder(self, user: str) -> bool:
		return (
			self.transaction.get("receipt_status") in UPLOADABLE_STATUSES
			and self.transaction.get("receipt_holder") == user
		)

	def _can_write(self, user: str) -> bool:
		return bool(frappe.has_permission(self.transaction.doctype, "write", doc=self.transaction, user=user))

	def _check_file(self, file_name: str | None, content: bytes | None) -> None:
		if os.path.splitext(file_name or "")[1].lower() not in RECEIPT_EXTENSIONS:
			frappe.throw(_("A receipt must be a PDF or an image"), frappe.ValidationError)
		if not content:
			frappe.throw(_("The file is empty"), frappe.ValidationError)

	def _run_received_hooks(self, file_doc: "File") -> None:
		"""Let other apps react (`bank_transaction_receipt_received`). The file is already saved."""
		for method in frappe.get_hooks("bank_transaction_receipt_received"):
			try:
				frappe.get_attr(method)(self.transaction, file_doc)
			except Exception:
				frappe.log_error(
					title=_("Receipt hook failed"),
					reference_doctype=self.transaction.doctype,
					reference_name=self.transaction.name,
				)

	def _notify_requester(self, uploader: str) -> None:
		requester = self.transaction.get("receipt_requested_by")
		if not requester or requester == uploader:
			return
		lang = frappe.db.get_value("User", requester, "language") or frappe.local.lang
		enqueue_create_notification(
			requester,
			{
				"type": "Alert",
				"document_type": self.transaction.doctype,
				"document_name": self.transaction.name,
				"subject": _("{0} added the receipt of {1}", lang=lang).format(
					frappe.bold(get_fullname(uploader)), frappe.bold(self.transaction.name)
				),
				"from_user": uploader,
			},
		)


def is_open_for_receipts(transaction: "BankTransaction") -> bool:
	return transaction.docstatus == 1 and transaction.get("status") != "Cancelled"


def get_todo_description(transaction: "BankTransaction", lang: str | None = None) -> str:
	return _("Upload the receipt of bank transaction {0}", lang=lang).format(transaction.name)


def parse_names(value: list[str] | str | None) -> list[str]:
	if isinstance(value, str):
		try:
			value = json.loads(value)
		except ValueError:
			pass
	if isinstance(value, str):
		value = [value]
	return list(dict.fromkeys(name for name in value or [] if name))


@frappe.whitelist(methods=["POST"])
def request_receipts(transactions: list[str] | str, holder: str, message: str | None = None) -> dict:
	batch = ReceiptTransactions(transactions)
	batch.check_open()
	return ReceiptRequest(batch.docs, holder, message).run()


@frappe.whitelist()
def get_default_holder(transactions: list[str] | str) -> str | None:
	"""The card holder of the bank account, else the employee paid. Only when all agree."""
	holders = {get_transaction_holder(doc) for doc in ReceiptTransactions(transactions, "read").docs}
	if len(holders) == 1:
		return holders.pop()
	return None


def get_transaction_holder(transaction: "BankTransaction") -> str | None:
	if transaction.bank_account:
		if holder := frappe.db.get_value("Bank Account", transaction.bank_account, "card_holder"):
			return holder
	if transaction.party_type == "Employee" and transaction.party:
		return frappe.db.get_value("Employee", transaction.party, "user_id")
	return None


@frappe.whitelist(methods=["POST"])
def mark_receipts_not_needed(transactions: list[str] | str) -> list[str]:
	"""Return the transactions changed. One whose receipt is already received keeps its status."""
	batch = ReceiptTransactions(transactions)
	batch.check_open()
	marked = [doc for doc in batch.docs if doc.get("receipt_status") not in SKIPPED_STATUSES]
	for transaction in marked:
		transaction.db_set("receipt_status", "Not needed")
		ReceiptToDo(transaction).close()
	return [doc.name for doc in marked]


@frappe.whitelist(methods=["POST"])
def mark_receipts_needed(transactions: list[str] | str) -> list[str]:
	batch = ReceiptTransactions(transactions)
	batch.check_open()
	for transaction in batch.docs:
		if transaction.get("receipt_status") == "Not needed":
			transaction.db_set("receipt_status", "")
		status = ReceiptEvidence(transaction).refresh()
		holder = transaction.get("receipt_holder")
		if status == "Requested" and holder:
			lang = frappe.db.get_value("User", holder, "language")
			ReceiptToDo(transaction).open(holder, get_todo_description(transaction, lang))
	return batch.names


@frappe.whitelist(methods=["POST"])
def upload_receipt() -> dict:
	"""Custom `method` of `frappe.ui.FileUploader`, called by `frappe.handler.upload_file`.

	The client leaves `doctype` empty, so the handler does not check write access: the check
	below lets the requested holder upload without it.
	"""
	upload = ReceiptUpload.from_name(frappe.form_dict.get("docname"))
	file_doc = upload.receive(
		getattr(frappe.local, "uploaded_filename", None), getattr(frappe.local, "uploaded_file", None)
	)
	return file_doc.as_dict()
