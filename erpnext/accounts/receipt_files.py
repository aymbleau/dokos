import os

import frappe
from frappe import _
from frappe.utils import formatdate, get_fullname

from erpnext.accounts.doctype.bank_transaction.receipt_mail import format_receipt_amount
from erpnext.accounts.doctype.bank_transaction.receipt_request import ReceiptUpload
from erpnext.accounts.receipt_status import BANK_TRANSACTION, ReceiptEvidence, ReceiptLinks

FILE_FIELDS = ["name", "file_name", "file_url", "is_private", "file_size", "creation", "owner"]
MAX_FILES = 100
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".gif", ".webp"}


class ReceiptOverview:
	"""Receipt files of a bank transaction or of a document reconciled with one.

	A Bank Transaction shows the files of its vouchers and of the documents its Payment Entries
	pay. Another document shows the files of its Bank Transactions and of the Payment Entries in
	between.
	"""

	def __init__(self, doctype: str, name: str):
		if doctype not in frappe.get_hooks("receipt_drawer_doctypes"):
			frappe.throw(_("Receipts are not available for {0}").format(_(doctype)), frappe.PermissionError)

		frappe.has_permission(doctype, "read", doc=name, throw=True)
		self.doctype = doctype
		self.name = name
		self.links = ReceiptLinks(doctype, name).get_transactions()

	def get(self) -> dict:
		documents = self._get_documents()
		files = []
		for doctype, name in documents:
			files.extend(self._get_attachments(doctype, name))
		return {
			"files": files[:MAX_FILES],
			"documents": [
				{"doctype": doctype, "name": name, "can_write": self._can_write(doctype, name)}
				for doctype, name in documents
			],
			"transactions": [self._get_transaction(name) for name in self._get_readable_transactions()],
		}

	def _get_documents(self) -> list[tuple[str, str]]:
		root = (self.doctype, self.name)
		if self.doctype == BANK_TRANSACTION:
			linked = ReceiptEvidence(frappe.get_doc(BANK_TRANSACTION, self.name)).get_documents()
		else:
			linked = []
			for transaction, path in self.links.items():
				linked.extend(path)
				linked.append((BANK_TRANSACTION, transaction))

		unique = list(dict.fromkeys([root, *linked]))
		# The root document was checked in __init__; each linked one is checked on its own.
		return [root] + [
			(doctype, name)
			for doctype, name in unique[1:]
			if frappe.has_permission(doctype, "read", doc=name)
		]

	def _get_readable_transactions(self) -> list[str]:
		if self.doctype == BANK_TRANSACTION:
			return [self.name]
		return [name for name in self.links if frappe.has_permission(BANK_TRANSACTION, "read", doc=name)]

	def _get_transaction(self, name: str) -> dict:
		transaction = frappe.get_doc(BANK_TRANSACTION, name)
		user = frappe.session.user
		holder = transaction.get("receipt_holder")
		return {
			"name": transaction.name,
			"date": transaction.date,
			"amount": format_receipt_amount(transaction),
			"description": transaction.description,
			"receipt_status": transaction.get("receipt_status") or "",
			"receipt_holder": holder,
			"receipt_holder_name": get_fullname(holder) if holder else None,
			"receipt_requested_on": transaction.get("receipt_requested_on"),
			"receipt_requested_by": transaction.get("receipt_requested_by"),
			"can_manage": bool(frappe.has_permission(BANK_TRANSACTION, "write", doc=transaction)),
			"can_upload": ReceiptUpload(transaction).can_upload(user),
		}

	def _can_write(self, doctype: str, name: str) -> bool:
		return bool(frappe.has_permission(doctype, "write", doc=name))

	def _get_attachments(self, doctype: str, name: str) -> list[dict]:
		files = frappe.get_all(
			"File",
			filters={"attached_to_doctype": doctype, "attached_to_name": name, "is_folder": 0},
			fields=FILE_FIELDS,
			order_by="creation desc",
			limit=MAX_FILES,
		)
		for file in files:
			extension = os.path.splitext(file.file_name or "")[1].lower()
			file.update(
				attached_to_doctype=doctype,
				attached_to_name=name,
				is_image=extension in IMAGE_EXTENSIONS,
				is_pdf=extension == ".pdf",
			)
		return files


@frappe.whitelist()
def get_receipt_overview(doctype: str, name: str) -> dict:
	return ReceiptOverview(doctype, name).get()
