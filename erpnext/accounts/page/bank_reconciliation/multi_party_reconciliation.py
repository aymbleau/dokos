# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

"""Reconciliation of one bank transaction against invoices of several parties.

Automatic reconciliation never guesses how a bank line quoting invoices of several parties must be
split: it returns a proposal, and the user validates it. Each party then gets its own Payment Entry,
allocated sequentially from the oldest due date.
"""

from typing import Any

import frappe
from frappe import _
from frappe.query_builder.functions import Coalesce, Lower
from frappe.utils import flt, getdate

from erpnext.accounts.page.bank_reconciliation.bank_reconciliation import (
	PARTY_FIELD,
	PARTY_TYPES,
	BankReconciliation,
)
from erpnext.accounts.page.bank_reconciliation.bank_transaction_match import PARTY_NAME_FIELD

RECONCILE = "reconcile"
PROPOSE = "propose"
SKIP = "skip"


def get_competing_transactions(bank_transaction: dict[str, Any], references: list[str]) -> list[str]:
	"""Other unreconciled bank transactions (any bank account) quoting one of the matched references.

	@dokos: a reference found in the bank text may fit several lines (e.g. an invoice number quoted by
	a customer payment and by a transfer between two accounts of the company). Queried from the database,
	not only from the current batch.
	"""
	references = [reference for reference in set(references or []) if reference]
	if not references:
		return []

	transaction = frappe.qb.DocType("Bank Transaction")
	quoted = None
	for reference in references:
		pattern = f"%{reference.lower()}%"
		condition = Lower(Coalesce(transaction.reference_number, "")).like(pattern) | Lower(
			Coalesce(transaction.description, "")
		).like(pattern)
		quoted = condition if quoted is None else quoted | condition

	query = (
		frappe.qb.from_(transaction)
		.select(transaction.name)
		.where(transaction.docstatus == 1)
		.where(transaction.status == "Unreconciled")
		.where(quoted)
	)
	if bank_transaction.get("name"):
		query = query.where(transaction.name != bank_transaction.get("name"))
	return query.run(pluck=True)


def uses_invoice_path(documents: list[dict[str, Any]]) -> bool:
	"""Mirror BankReconciliation.reconcile(): these documents get one Payment Entry for a single party."""
	return documents[0].get("doctype") in PARTY_TYPES and not (
		documents[0].get("is_pos") or documents[0].get("is_paid")
	)


def get_reconciliation_mode(documents: list[dict[str, Any]]) -> str:
	"""Tell whether the candidates of one bank transaction can be reconciled directly."""
	if len({d.get("doctype") for d in documents}) != 1:
		return SKIP

	if uses_invoice_path(documents) and len(group_by_party(documents)) > 1:
		return PROPOSE

	return RECONCILE


def get_outstanding_amount(document: dict[str, Any]) -> float:
	if document.get("doctype") == "Expense Claim":
		return flt(document.get("grand_total")) - flt(document.get("total_amount_reimbursed"))
	return flt(document.get("outstanding_amount"))


def get_due_date(document: dict[str, Any]):
	return getdate(document.get("due_date") or document.get("posting_date"))


def group_by_party(documents: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
	"""Group documents by party, each group and the groups themselves ordered by oldest due date."""
	party_field = PARTY_FIELD[documents[0]["doctype"]]
	groups: dict[str, list[dict[str, Any]]] = {}
	for document in sorted(documents, key=get_due_date):
		groups.setdefault(document.get(party_field), []).append(document)

	return sorted(groups.values(), key=lambda group: get_due_date(group[0]))


def build_multi_party_proposal(bank_transaction: dict[str, Any], documents: list[dict[str, Any]]) -> dict:
	"""Preview of a party-by-party reconciliation. The server recomputes everything on validation."""
	doctype = documents[0]["doctype"]
	party_field = PARTY_FIELD[doctype]
	remaining = abs(flt(bank_transaction.get("unallocated_amount") or _signed_amount(bank_transaction)))

	groups = []
	for group in group_by_party(documents):
		outstanding = sum(abs(get_outstanding_amount(d)) for d in group)
		allocation = min(remaining, outstanding)
		remaining -= allocation
		party = group[0].get(party_field)
		groups.append(
			{
				"party_type": PARTY_TYPES[doctype],
				"party": party,
				"party_name": group[0].get(PARTY_NAME_FIELD[doctype]) or party,
				"documents": [
					{
						"doctype": d["doctype"],
						"name": d["name"],
						"due_date": get_due_date(d),
						"outstanding_amount": abs(get_outstanding_amount(d)),
					}
					for d in group
				],
				"outstanding": outstanding,
				"proposed_allocation": allocation,
			}
		)

	return {
		"bank_transaction": bank_transaction.get("name"),
		"date": bank_transaction.get("date"),
		"description": bank_transaction.get("description"),
		"amount": _signed_amount(bank_transaction),
		"unallocated_amount": abs(flt(bank_transaction.get("unallocated_amount"))),
		"currency": bank_transaction.get("currency"),
		"doctype": doctype,
		"groups": groups,
		"remaining": remaining,
	}


@frappe.whitelist()
def reconcile_multi_party_proposal(bank_transaction: str, documents: str | list) -> dict:
	"""Reconcile a bank transaction with invoices of several parties, one Payment Entry per party.

	Only the document references are taken from the client: every document is read again and checked.
	"""
	transaction = frappe.get_doc("Bank Transaction", bank_transaction)
	transaction.check_permission("write")
	if transaction.docstatus != 1:
		frappe.throw(_("Bank Transaction {0} must be submitted").format(transaction.name))

	references = frappe.parse_json(documents) or []
	if not references:
		frappe.throw(_("Please select at least one document to reconcile"))

	docs = []
	for reference in references:
		doc = frappe.get_doc(reference.get("doctype"), reference.get("name"))
		doc.check_permission("read")
		if doc.docstatus != 1 or not get_outstanding_amount(doc.as_dict()):
			frappe.throw(_("{0} {1} is not an open submitted document").format(_(doc.doctype), doc.name))
		docs.append(doc.as_dict())

	if len({d.doctype for d in docs}) != 1 or not uses_invoice_path(docs):
		frappe.throw(_("Please select invoices of the same type"))

	payment_entries = []
	for group in group_by_party(docs):
		transaction.reload()
		if not flt(transaction.unallocated_amount):
			break

		bank_reconciliation = BankReconciliation([_transaction_values(transaction)], group)
		bank_reconciliation.reconcile()
		payment_entries.extend(pe.name for pe in bank_reconciliation.payment_entries)

	return {"payment_entries": payment_entries}


def _transaction_values(transaction) -> dict[str, Any]:
	return {
		"name": transaction.name,
		"bank_account": transaction.bank_account,
		"date": str(transaction.date),
		"amount": _signed_amount(transaction),
		"unallocated_amount": flt(transaction.unallocated_amount),
		"reference_number": transaction.reference_number,
		"description": transaction.description,
	}


def _signed_amount(bank_transaction) -> float:
	"""Deposits are positive, withdrawals negative (a page row carries it as `amount`, a document does not)."""
	if bank_transaction.get("amount") is not None:
		return flt(bank_transaction.get("amount"))
	return flt(bank_transaction.get("credit")) - flt(bank_transaction.get("debit"))
