import os

import frappe
from frappe import _

FILE_FIELDS = ["name", "file_name", "file_url", "is_private", "file_size", "creation", "owner"]
MAX_FILES = 100
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".gif", ".webp"}


class ReceiptFiles:
	"""Receipt files shown in the drawer of a bank transaction or of a transaction document.

	A document shows its own attachments, plus those of the documents it is reconciled with:
	a Bank Transaction looks at its vouchers, a voucher looks at its Bank Transactions.
	Apps add more sources with the `receipt_file_sources` hook.
	"""

	def __init__(self, doctype: str, name: str):
		if doctype not in frappe.get_hooks("receipt_drawer_doctypes"):
			frappe.throw(_("Receipts are not available for {0}").format(_(doctype)), frappe.PermissionError)

		frappe.has_permission(doctype, "read", doc=name, throw=True)
		self.doctype = doctype
		self.name = name

	def get_files(self) -> list[dict]:
		files = []
		for doctype, name in self._get_source_documents():
			files.extend(self._get_attachments(doctype, name))
		return files[:MAX_FILES]

	def _get_source_documents(self) -> list[tuple[str, str]]:
		sources = [(self.doctype, self.name), *self._get_reconciled_documents(), *self._get_hook_documents()]
		unique = list(dict.fromkeys(sources))
		# The root document was checked in __init__; each linked one is checked on its own.
		return [
			(doctype, name)
			for doctype, name in unique
			if (doctype, name) == (self.doctype, self.name)
			or frappe.has_permission(doctype, "read", doc=name)
		]

	def _get_reconciled_documents(self) -> list[tuple[str, str]]:
		if self.doctype == "Bank Transaction":
			rows = frappe.get_all(
				"Bank Transaction Payments",
				filters={"parent": self.name},
				fields=["payment_document", "payment_entry"],
			)
			return [(row.payment_document, row.payment_entry) for row in rows if row.payment_entry]

		parents = frappe.get_all(
			"Bank Transaction Payments",
			filters={
				"payment_document": self.doctype,
				"payment_entry": self.name,
				"parenttype": "Bank Transaction",
			},
			pluck="parent",
		)
		return [("Bank Transaction", parent) for parent in dict.fromkeys(parents)]

	def _get_hook_documents(self) -> list[tuple[str, str]]:
		documents = []
		for method in frappe.get_hooks("receipt_file_sources"):
			documents.extend(frappe.get_attr(method)(self.doctype, self.name) or [])
		return documents

	def _get_attachments(self, doctype: str, name: str) -> list[dict]:
		files = frappe.get_all(
			"File",
			filters={"attached_to_doctype": doctype, "attached_to_name": name, "is_folder": 0},
			fields=FILE_FIELDS,
			order_by="creation desc",
			limit=MAX_FILES,
		)
		for file in files:
			file.update(
				attached_to_doctype=doctype,
				attached_to_name=name,
				is_image=os.path.splitext(file.file_name or "")[1].lower() in IMAGE_EXTENSIONS,
				is_pdf=(file.file_name or "").lower().endswith(".pdf"),
			)
		return files


@frappe.whitelist()
def get_receipt_files(doctype: str, name: str) -> list[dict]:
	return ReceiptFiles(doctype, name).get_files()
