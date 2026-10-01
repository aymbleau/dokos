# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt
"""@dokos: clearing the transit account of a released direct debit when the bank credits it.

At release, the customer collections of the file are booked on the transit account
(``services/collection.py``). The bank credit of the file is matched with **one** Journal Entry
Dr bank / Cr transit, dated the bank transaction date, stored on the file
(``Sepa Direct Debit.clearing_journal_entry``) and reconciled with the bank transaction through
the same path as a Payment Order (``bank_reconciliation_tool.reconcile_vouchers``).
"""

import json

import frappe
from frappe import _
from frappe.utils import flt

from erpnext.accounts.doctype.sepa_direct_debit.services.collection import is_collection


@frappe.whitelist()
def reconcile_from_direct_debit(bank_transaction: str, sepa_direct_debit: str) -> str:
	"""Clear the transit account of the file against the bank transaction; return the Journal Entry."""
	from erpnext.accounts.doctype.bank_reconciliation_tool.bank_reconciliation_tool import (
		reconcile_vouchers,
	)

	frappe.db.get_value("Sepa Direct Debit", sepa_direct_debit, "name", for_update=True)
	doc = frappe.get_doc("Sepa Direct Debit", sepa_direct_debit)
	doc.check_permission("read")
	transaction = frappe.get_doc("Bank Transaction", bank_transaction)
	transaction.check_permission("write")

	bank_account = _validate(doc, transaction)
	journal_entry = get_clearing_journal_entry(doc, transaction, bank_account)
	amount = flt(frappe.db.get_value("Journal Entry", journal_entry, "unreconciled_amount"))
	if amount <= 0:
		frappe.throw(_("Journal Entry {0} is already reconciled").format(frappe.bold(journal_entry)))
	if journal_entry in {row.payment_entry for row in transaction.payment_entries}:
		frappe.throw(
			_("{0} {1} is already allocated in Bank Transaction {2}").format(
				_("Journal Entry"), journal_entry, frappe.bold(transaction.name)
			)
		)
	if flt(transaction.unallocated_amount) + 0.005 < amount:
		frappe.throw(
			_("Unallocated amount ({0}) is less than voucher total ({1})").format(
				transaction.unallocated_amount, amount
			)
		)

	reconcile_vouchers(
		transaction.name,
		json.dumps([{"payment_doctype": "Journal Entry", "payment_name": journal_entry, "amount": amount}]),
	)

	for row in doc.payment_entries:
		if row.execution_status == "Released":
			row.db_set("execution_status", "Executed", update_modified=False)
	return journal_entry


def _validate(doc, transaction) -> str:
	if doc.docstatus != 1 or not is_collection(doc) or not doc.transit_account:
		frappe.throw(
			_("{0} is not a direct debit released through a transit account").format(frappe.bold(doc.name))
		)
	if transaction.docstatus != 1:
		frappe.throw(_("Bank Transaction {0} must be submitted").format(frappe.bold(transaction.name)))
	if flt(transaction.deposit) <= 0:
		frappe.throw(_("Bank Transaction {0} is not a credit").format(frappe.bold(transaction.name)))

	bank_account = frappe.db.get_value("Sepa Direct Debit Settings", doc.settings, "bank_account")
	if transaction.bank_account != bank_account:
		frappe.throw(
			_("Bank Transaction {0} is not on bank account {1}").format(
				frappe.bold(transaction.name), frappe.bold(bank_account)
			)
		)
	return bank_account


def get_released_amount(doc) -> float:
	"""The amount booked on the transit account at release."""
	return flt(sum(flt(row.amount) for row in doc.payment_entries if row.collection_payment_entry), 2)


def get_clearing_journal_entry(doc, transaction, bank_account: str) -> str:
	"""The clearing Journal Entry of the file, created on the bank transaction date if needed."""
	if doc.clearing_journal_entry and (
		frappe.db.get_value("Journal Entry", doc.clearing_journal_entry, "docstatus") == 1
	):
		return doc.clearing_journal_entry

	amount = get_released_amount(doc)
	if amount <= 0:
		frappe.throw(_("Nothing was booked on the transit account for {0}").format(frappe.bold(doc.name)))
	account = frappe.db.get_value("Bank Account", bank_account, "account")
	if not account:
		frappe.throw(
			_("Company bank account {0} has no accounting account").format(frappe.bold(bank_account))
		)

	journal_entry = frappe.new_doc("Journal Entry")
	journal_entry.voucher_type = "Bank Entry"
	journal_entry.company = doc.company
	journal_entry.posting_date = transaction.date
	journal_entry.cheque_no = doc.message_id or doc.name
	journal_entry.cheque_date = transaction.date
	journal_entry.user_remark = _("Direct debit {0} credited by the bank").format(doc.name)
	journal_entry.append(
		"accounts",
		{"account": account, "debit_in_account_currency": amount, "bank_account": bank_account},
	)
	journal_entry.append("accounts", {"account": doc.transit_account, "credit_in_account_currency": amount})
	journal_entry.insert()
	journal_entry.submit()

	doc.db_set("clearing_journal_entry", journal_entry.name, update_modified=False)
	return journal_entry.name


@frappe.whitelist()
def get_matching_direct_debit(bank_transaction: str) -> str | None:
	"""The only released, uncleared direct debit whose total is the unallocated amount of a credit."""
	from frappe.query_builder.functions import Abs

	# A pre-fill suggestion: a missing transaction must not raise an error dialog
	if not frappe.db.exists("Bank Transaction", bank_transaction):
		return None

	transaction = frappe.get_doc("Bank Transaction", bank_transaction)
	transaction.check_permission("read")
	unallocated_amount = abs(flt(transaction.unallocated_amount))
	if transaction.docstatus != 1 or flt(transaction.deposit) <= 0 or not unallocated_amount:
		return None

	SepaDirectDebit = frappe.qb.DocType("Sepa Direct Debit")
	Settings = frappe.qb.DocType("Sepa Direct Debit Settings")
	matches = (
		frappe.qb.from_(SepaDirectDebit)
		.inner_join(Settings)
		.on(Settings.name == SepaDirectDebit.settings)
		.select(SepaDirectDebit.name)
		.where(SepaDirectDebit.docstatus == 1)
		.where(SepaDirectDebit.schema.like("pain.008%"))
		.where(SepaDirectDebit.transit_account.isnotnull() & (SepaDirectDebit.transit_account != ""))
		.where(
			SepaDirectDebit.clearing_journal_entry.isnull() | (SepaDirectDebit.clearing_journal_entry == "")
		)
		.where(Settings.bank_account == transaction.bank_account)
		.where(Abs(SepaDirectDebit.total_amount - unallocated_amount) < 0.005)
	).run(pluck=True)

	if len(matches) != 1 or not frappe.has_permission("Sepa Direct Debit", "read", matches[0]):
		return None
	return matches[0]
