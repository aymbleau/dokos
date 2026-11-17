import os
from typing import TYPE_CHECKING
from urllib.parse import urlencode

import frappe
from frappe import _
from frappe.core.api.file import get_max_file_size
from frappe.desk.form.assign_to import add as assign_to
from frappe.utils import escape_html, flt, fmt_money, formatdate, get_url, now_datetime
from pypdf.errors import PyPdfError

if TYPE_CHECKING:
	from erpnext.accounts.doctype.bank_transaction.bank_transaction import BankTransaction

# Receipts are scans or photos. Anything that a browser could run (html, svg) is refused.
RECEIPT_EXTENSIONS = {".pdf", ".png", ".jpg", ".jpeg", ".gif", ".webp", ".heic"}
UPLOADABLE_STATUSES = ("Requested", "Received")
DESK_PAGE_PATH = "/app/receipt-request"


class ReceiptRequest:
	"""Receipt flow of one Bank Transaction: request, upload, status."""

	def __init__(self, transaction: "BankTransaction"):
		self.transaction = transaction

	def request(self) -> str:
		self._check_accounts_user()
		self._check_can_be_requested()
		holder = self._get_card_holder()

		self._set_status("Requested", holder=holder, requested_on=now_datetime())
		self._assign(holder)
		self._send_email(holder)
		return holder

	def mark_not_needed(self) -> None:
		self._check_accounts_user()
		self._check_can_be_requested()
		self._set_status("Not needed", holder=None, requested_on=None)

	def receive(self, file_name: str, content: bytes) -> str:
		"""Attach the file privately to the transaction and flag the receipt as received."""
		self.check_can_upload(frappe.session.user)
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

		self._set_status(
			"Received", holder=self.transaction.get("receipt_holder"), requested_on=None, keep=True
		)
		self._run_received_hooks(file_doc)
		return file_doc.name

	def is_requested_holder(self, user: str) -> bool:
		return (
			user != "Guest"
			and self.transaction.get("receipt_status") in UPLOADABLE_STATUSES
			and self.transaction.get("receipt_holder") == user
		)

	def check_can_upload(self, user: str) -> None:
		if self.transaction.docstatus != 1 or self.transaction.status == "Cancelled":
			frappe.throw(_("This bank transaction is not open for receipts"), frappe.PermissionError)

		if self.is_requested_holder(user) or self._is_accounts_user(user):
			return

		# Same answer for a missing and a forbidden transaction: no existence leak.
		frappe.throw(_("You are not allowed to add a receipt to this transaction"), frappe.PermissionError)

	def get_summary(self) -> dict:
		transaction = self.transaction
		return {
			"name": transaction.name,
			"date": formatdate(transaction.date),
			"description": transaction.description,
			"amount": fmt_money(
				flt(transaction.withdrawal) or flt(transaction.deposit), currency=transaction.currency
			),
			"receipt_status": transaction.get("receipt_status"),
			"files": frappe.get_all(
				"File",
				filters={"attached_to_doctype": transaction.doctype, "attached_to_name": transaction.name},
				pluck="file_name",
				order_by="creation",
			),
		}

	def _is_accounts_user(self, user: str) -> bool:
		return bool(frappe.has_permission(self.transaction.doctype, "write", doc=self.transaction, user=user))

	def _check_accounts_user(self) -> None:
		self.transaction.check_permission("write")

	def _check_can_be_requested(self) -> None:
		if self.transaction.docstatus != 1 or self.transaction.status == "Cancelled":
			frappe.throw(_("Only a submitted bank transaction can have a receipt request"))

	def _get_card_holder(self) -> str:
		is_credit_card, holder = frappe.db.get_value(
			"Bank Account", self.transaction.bank_account, ["is_credit_card", "card_holder"]
		)
		if not (is_credit_card and holder):
			frappe.throw(
				_("Bank account {0} must be a credit card with a card holder").format(
					frappe.bold(self.transaction.bank_account)
				)
			)
		if frappe.db.get_value("User", holder, "user_type") != "System User":
			frappe.throw(
				_(
					"Card holder {0} is not a desk user: receipts can only be requested from desk users"
				).format(frappe.bold(holder))
			)
		return holder

	def _check_file(self, file_name: str, content: bytes) -> None:
		if os.path.splitext(file_name or "")[1].lower() not in RECEIPT_EXTENSIONS:
			frappe.throw(_("A receipt must be a PDF or an image"), frappe.ValidationError)
		if not content:
			frappe.throw(_("The file is empty"), frappe.ValidationError)

	def _set_status(self, status: str, holder: str | None, requested_on, keep: bool = False) -> None:
		values = {"receipt_status": status}
		if not keep:
			values.update({"receipt_holder": holder, "receipt_requested_on": requested_on})
		self.transaction.db_set(values)

	def _run_received_hooks(self, file_doc) -> None:
		"""Let other apps react (`bank_transaction_receipt_received`). The file is already saved."""
		for method in frappe.get_hooks("bank_transaction_receipt_received"):
			try:
				frappe.get_attr(method)(self.transaction, file_doc)
			except Exception:
				frappe.log_error(frappe.get_traceback(), _("Receipt hook failed"))

	def _assign(self, holder: str) -> None:
		assign_to(
			{
				"assign_to": [holder],
				"doctype": self.transaction.doctype,
				"name": self.transaction.name,
				"description": _("Upload the receipt of this card payment"),
				"notify": 0,
			},
			ignore_permissions=True,
		)

	def _send_email(self, holder: str) -> None:
		transaction = self.transaction
		lang = frappe.db.get_value("User", holder, "language") or frappe.local.lang
		link = get_url(f"{DESK_PAGE_PATH}?{urlencode({'transaction': transaction.name})}")
		summary = self.get_summary()

		intro = _("Please upload the receipt of this card payment:", lang=lang)
		button = _("Upload the receipt", lang=lang)
		message = (
			f"<p>{escape_html(intro)}</p>"
			f"<p>{escape_html(summary['date'])} - {escape_html(summary['amount'])}<br>"
			f"{escape_html(transaction.description or '')}</p>"
			f'<p><a href="{escape_html(link)}">{escape_html(button)}</a></p>'
		)
		frappe.sendmail(
			recipients=[holder],
			subject=_("Receipt requested: {0}", lang=lang).format(summary["amount"]),
			message=message,
			reference_doctype=transaction.doctype,
			reference_name=transaction.name,
		)


@frappe.whitelist()
def get_receipt_page(transaction: str) -> dict:
	"""Data of the desk page behind the email link.

	A user who can read the transaction is sent to its form; the holder gets the summary.
	A missing and a forbidden transaction give the same answer.
	"""
	denied = frappe.PermissionError(_("You are not allowed to add a receipt to this transaction"))
	if not frappe.db.exists("Bank Transaction", transaction):
		raise denied

	doc = frappe.get_doc("Bank Transaction", transaction)
	if frappe.has_permission("Bank Transaction", "read", doc=doc):
		return {"open_form": True}

	request = ReceiptRequest(doc)
	try:
		request.check_can_upload(frappe.session.user)
	except frappe.PermissionError:
		raise denied from None
	return {"open_form": False, "summary": request.get_summary()}


@frappe.whitelist(methods=["POST"])
def upload_receipt(transaction: str) -> str:
	"""Upload endpoint of the receipt page. Multipart field name: `file`."""
	if not frappe.db.exists("Bank Transaction", transaction):
		frappe.throw(_("You are not allowed to add a receipt to this transaction"), frappe.PermissionError)

	upload = frappe.request.files.get("file")
	if not upload:
		frappe.throw(_("Choose a file to upload"), frappe.ValidationError)

	request = ReceiptRequest(frappe.get_doc("Bank Transaction", transaction))
	# One byte over the limit is enough for File to refuse it, without reading a huge body.
	content = upload.stream.read(get_max_file_size() + 1)
	return request.receive(upload.filename, content)
