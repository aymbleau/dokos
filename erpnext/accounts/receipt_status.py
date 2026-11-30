"""Receipt status of a Bank Transaction, kept in sync with the files that justify it.

A transaction is justified by a file on itself, on a voucher it is reconciled with, or on a
document paid by a reconciled Payment Entry. A reconciliation with a Sales Invoice is enough:
the company issued the document.
"""

from typing import TYPE_CHECKING

import frappe
from frappe import _
from frappe.query_builder import Tuple

if TYPE_CHECKING:
	from frappe.model.document import Document

	from erpnext.accounts.doctype.bank_transaction.bank_transaction import BankTransaction

BANK_TRANSACTION = "Bank Transaction"
SAVEPOINT = "receipt_status"
SELF_JUSTIFIED_DOCTYPES = {"Sales Invoice"}
# Documents a receipt can be attached to, besides those listed in the `receipt_drawer_doctypes` hook.
RECEIPT_SOURCE_DOCTYPES = {
	BANK_TRANSACTION,
	"Payment Entry",
	"Journal Entry",
	"Purchase Invoice",
	"Expense Claim",
}


class ReceiptEvidence:
	"""Documents that can hold the receipt of one Bank Transaction, and the status they give."""

	def __init__(self, transaction: "BankTransaction", ignored_file: str | None = None):
		self.transaction = transaction
		# A file being deleted is still in the database during `on_trash`.
		self.ignored_file = ignored_file

	def get_documents(self) -> list[tuple[str, str]]:
		"""The transaction, its vouchers, then the documents its Payment Entries pay."""
		vouchers = [
			(row.payment_document, row.payment_entry)
			for row in self.transaction.get("payment_entries") or []
			if row.payment_document and row.payment_entry
		]
		payment_entries = [name for doctype, name in vouchers if doctype == "Payment Entry"]
		references = []
		if payment_entries:
			references = frappe.get_all(
				"Payment Entry Reference",
				filters={"parent": ("in", payment_entries), "parenttype": "Payment Entry"},
				fields=["reference_doctype", "reference_name"],
				order_by="idx",
			)
		documents = [
			(BANK_TRANSACTION, self.transaction.name),
			*vouchers,
			*((row.reference_doctype, row.reference_name) for row in references if row.reference_name),
		]
		return list(dict.fromkeys(documents))

	def is_justified(self) -> bool:
		documents = self.get_documents()
		if any(doctype in SELF_JUSTIFIED_DOCTYPES for doctype, _name in documents):
			return True
		return self._has_file(documents)

	def get_status(self) -> str:
		if self.transaction.get("receipt_status") == "Not needed":
			return "Not needed"
		if self.is_justified():
			return "Received"
		return "Requested" if self.transaction.get("receipt_holder") else ""

	def refresh(self) -> str:
		"""Store the status given by the evidence. `Not needed` is a decision and stays."""
		current = self.transaction.get("receipt_status") or ""
		if self.transaction.docstatus != 1 or current == "Not needed":
			return current

		status = self.get_status()
		if status != current:
			# No `modified` change: a form open elsewhere must still save after a receipt arrives.
			self.transaction.db_set("receipt_status", status, update_modified=False)
		if status == "Received":
			ReceiptToDo(self.transaction).close()
		return status

	def _has_file(self, documents: list[tuple[str, str]]) -> bool:
		file = frappe.qb.DocType("File")
		query = (
			frappe.qb.from_(file)
			.select(file.name)
			.where(
				Tuple(file.attached_to_doctype, file.attached_to_name).isin(
					[Tuple(doctype, name) for doctype, name in documents]
				)
			)
			.where(file.is_folder == 0)
			.limit(1)
		)
		if self.ignored_file:
			query = query.where(file.name != self.ignored_file)
		return bool(query.run())


class ReceiptLinks:
	"""Bank Transactions a document is reconciled with, directly or through a Payment Entry."""

	def __init__(self, doctype: str, name: str):
		self.doctype = doctype
		self.name = name

	def get_transactions(self) -> dict[str, list[tuple[str, str]]]:
		"""Map each submitted transaction to the Payment Entries between it and the document."""
		if self.doctype == BANK_TRANSACTION:
			return {self.name: []} if self._is_submitted(self.name) else {}

		links = {name: [] for name in self._get_parents(self.doctype, [self.name])}
		for payment_entry in self._get_paying_entries():
			for name in self._get_parents("Payment Entry", [payment_entry]):
				links.setdefault(name, []).append(("Payment Entry", payment_entry))
		return {name: path for name, path in links.items() if self._is_submitted(name)}

	def _get_parents(self, doctype: str, names: list[str]) -> list[str]:
		parents = frappe.get_all(
			"Bank Transaction Payments",
			filters={
				"payment_document": doctype,
				"payment_entry": ("in", names),
				"parenttype": BANK_TRANSACTION,
			},
			pluck="parent",
		)
		return list(dict.fromkeys(parents))

	def _get_paying_entries(self) -> list[str]:
		if self.doctype == "Payment Entry":
			return []
		entries = frappe.get_all(
			"Payment Entry Reference",
			filters={
				"reference_doctype": self.doctype,
				"reference_name": self.name,
				"parenttype": "Payment Entry",
				"docstatus": 1,
			},
			pluck="parent",
		)
		return list(dict.fromkeys(entries))

	def _is_submitted(self, name: str) -> bool:
		return frappe.db.get_value(BANK_TRANSACTION, name, "docstatus") == 1


class ReceiptToDo:
	"""The open ToDo that asks the receipt holder for the receipt of one transaction.

	It is handled directly, not through `assign_to`: the holder gets one grouped email instead of
	one assignment notification per transaction.
	"""

	def __init__(self, transaction: "BankTransaction"):
		self.transaction = transaction

	def open(self, holder: str, description: str) -> str:
		if existing := self._get_open(holder):
			return existing[0]
		todo = frappe.new_doc("ToDo")
		todo.update(
			{
				"allocated_to": holder,
				"reference_type": self.transaction.doctype,
				"reference_name": self.transaction.name,
				"description": description,
				"assigned_by": frappe.session.user,
				"date": frappe.utils.nowdate(),
			}
		)
		todo.insert(ignore_permissions=True)
		return todo.name

	def close(self, holder: str | None = None) -> None:
		holder = holder or self.transaction.get("receipt_holder")
		if not holder:
			return
		for name in self._get_open(holder):
			todo = frappe.get_doc("ToDo", name)
			todo.status = "Closed"
			todo.save(ignore_permissions=True)

	def _get_open(self, holder: str) -> list[str]:
		return frappe.get_all(
			"ToDo",
			filters={
				"reference_type": self.transaction.doctype,
				"reference_name": self.transaction.name,
				"allocated_to": holder,
				"status": "Open",
			},
			pluck="name",
		)


def get_receipt_source_doctypes() -> set[str]:
	return RECEIPT_SOURCE_DOCTYPES | set(frappe.get_hooks("receipt_drawer_doctypes"))


def on_file_change(doc: "Document", method: str | None = None) -> None:
	"""`File` hook: refresh the receipt status of the transactions the file can justify."""
	if doc.get("is_folder") or not doc.get("attached_to_name"):
		return
	if doc.get("attached_to_doctype") not in get_receipt_source_doctypes():
		return

	ignored_file = doc.name if method == "on_trash" else None
	frappe.db.savepoint(SAVEPOINT)
	try:
		links = ReceiptLinks(doc.attached_to_doctype, doc.attached_to_name)
		for name in links.get_transactions():
			transaction = frappe.get_doc(BANK_TRANSACTION, name)
			ReceiptEvidence(transaction, ignored_file=ignored_file).refresh()
	except Exception:
		# A receipt status must never block a file upload or deletion.
		frappe.db.rollback(save_point=SAVEPOINT)
		frappe.log_error(
			title=_("Receipt status refresh failed"),
			reference_doctype=doc.attached_to_doctype,
			reference_name=doc.attached_to_name,
		)
