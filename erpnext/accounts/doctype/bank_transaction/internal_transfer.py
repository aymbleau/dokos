# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

# @dokos: detection of internal transfers in bank reconciliation.

"""A transfer between two bank accounts of the same company.

The counterparty of such a bank line is the company itself (its name) or one of its own bank accounts
(its IBAN). These lines must never be matched with invoices or payments of third parties: the user
gets a proposal to create the Internal Transfer Payment Entry between the two bank accounts.
"""

import re
from datetime import timedelta
from typing import Any

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt, getdate

MIRROR_MAX_DAYS = 7


def _normalize_name(value: str | None) -> str:
	return re.sub(r"[\W_]+", "", value or "").casefold()


def _normalize_iban(value: str | None) -> str:
	return re.sub(r"\s+", "", value or "").upper()


def _get_transaction_values(bank_transaction: Any) -> dict[str, Any]:
	"""A page row may not carry the counterparty fields: read them from the database."""
	if bank_transaction.get("name"):
		values = frappe.db.get_value(
			"Bank Transaction",
			bank_transaction.get("name"),
			[
				"name",
				"company",
				"bank_account",
				"bank_party_name",
				"bank_party_iban",
				"date",
				"deposit",
				"withdrawal",
				"unallocated_amount",
				"currency",
				"description",
			],
			as_dict=True,
		)
		if values:
			return values
	return frappe._dict(
		bank_transaction.as_dict() if isinstance(bank_transaction, Document) else bank_transaction
	)


def get_internal_transfer(bank_transaction: Any) -> dict[str, Any] | None:
	"""Tell if a bank transaction is a transfer between two bank accounts of its company.

	Returns None for any other transaction. `bank_account` is the counterpart Bank Account when its
	IBAN is known, None when only the company name was recognised.
	"""
	values = _get_transaction_values(bank_transaction)
	company = values.get("company") or (
		values.get("bank_account")
		and frappe.get_cached_value("Bank Account", values.get("bank_account"), "company")
	)
	if not company:
		return None

	party_iban = _normalize_iban(values.get("bank_party_iban"))
	if party_iban:
		own_accounts = frappe.get_all(
			"Bank Account",
			filters={"company": company, "iban": ("is", "set"), "name": ("!=", values.get("bank_account"))},
			fields=["name", "iban", "account"],
		)
		for account in own_accounts:
			if _normalize_iban(account.iban) == party_iban:
				return {"company": company, "bank_account": account.name, "account": account.account}

	party_name = _normalize_name(values.get("bank_party_name"))
	if party_name and party_name == _normalize_name(company):
		return {"company": company, "bank_account": None, "account": None}

	return None


def get_mirror_transaction(bank_transaction: Any, counterpart_bank_account: str) -> str | None:
	"""The unreconciled line of the other account carrying the same amount in the opposite direction."""
	values = _get_transaction_values(bank_transaction)
	amount = flt(values.get("unallocated_amount"))
	if not (values.get("name") and amount and values.get("date")):
		return None

	is_withdrawal = flt(values.get("withdrawal")) > 0
	date = getdate(values.get("date"))
	candidates = frappe.get_all(
		"Bank Transaction",
		filters={
			"docstatus": 1,
			"status": "Unreconciled",
			"bank_account": counterpart_bank_account,
			"unallocated_amount": amount,
			("deposit" if is_withdrawal else "withdrawal"): (">", 0),
			"date": (
				"between",
				[date - timedelta(days=MIRROR_MAX_DAYS), date + timedelta(days=MIRROR_MAX_DAYS)],
			),
		},
		pluck="name",
	)
	# Several candidates: do not guess
	return candidates[0] if len(candidates) == 1 else None


def build_internal_transfer_proposal(bank_transaction: Any, transfer: dict[str, Any]) -> dict[str, Any]:
	values = _get_transaction_values(bank_transaction)
	is_withdrawal = flt(values.get("withdrawal")) > 0
	amount = abs(flt(values.get("unallocated_amount")))
	return {
		"bank_transaction": values.get("name"),
		"date": values.get("date"),
		"description": values.get("description"),
		"amount": -amount if is_withdrawal else amount,
		"currency": values.get("currency"),
		"groups": [],
		"internal_transfer": {
			"bank_account": transfer["bank_account"],
			"mirror_transaction": get_mirror_transaction(values, transfer["bank_account"]),
		},
	}


def propose_internal_transfer(bank_transaction: Any) -> tuple[bool, dict[str, Any] | None]:
	"""Returns (is_internal_transfer, proposal). No proposal when the counterpart account is unknown."""
	transfer = get_internal_transfer(bank_transaction)
	if not transfer:
		return False, None
	if not transfer["bank_account"]:
		return True, None
	return True, build_internal_transfer_proposal(bank_transaction, transfer)


def dedupe_internal_transfer_proposals(proposals: list[dict[str, Any]]) -> list[dict[str, Any]]:
	"""Both sides of a transfer are in the batch: keep one proposal, it reconciles the mirror too."""
	mirrors = set()
	unique = []
	for proposal in proposals:
		transfer = proposal.get("internal_transfer")
		if transfer:
			if proposal["bank_transaction"] in mirrors:
				continue
			if transfer.get("mirror_transaction"):
				mirrors.add(transfer["mirror_transaction"])
		unique.append(proposal)
	return unique


@frappe.whitelist(methods=["POST"])
def reconcile_internal_transfer(bank_transaction: str) -> dict:
	"""Create the Internal Transfer Payment Entry of a detected transfer and reconcile both lines.

	Only the transaction name comes from the client: the counterpart is detected again.
	"""
	from erpnext.accounts.doctype.bank_reconciliation_tool.bank_reconciliation_tool import (
		create_internal_transfer,
	)

	transaction = frappe.get_doc("Bank Transaction", bank_transaction)
	transaction.check_permission("write")
	if transaction.docstatus != 1 or not flt(transaction.unallocated_amount):
		frappe.throw(_("Bank Transaction {0} has nothing left to reconcile").format(transaction.name))

	transfer = get_internal_transfer(transaction)
	if not transfer or not transfer["bank_account"]:
		frappe.throw(
			_("Bank Transaction {0} is not a transfer between two bank accounts of the company").format(
				transaction.name
			)
		)

	own_account = frappe.get_cached_value("Bank Account", transaction.bank_account, "account")
	is_withdrawal = flt(transaction.withdrawal) > 0
	return create_internal_transfer(
		bank_transaction_name=transaction.name,
		posting_date=transaction.date,
		reference_date=transaction.date,
		reference_no=(transaction.reference_number or transaction.description or "")[:140],
		paid_from=own_account if is_withdrawal else transfer["account"],
		paid_to=transfer["account"] if is_withdrawal else own_account,
		mirror_transaction_name=get_mirror_transaction(transaction, transfer["bank_account"]),
	)
