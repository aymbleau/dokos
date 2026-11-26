# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt
"""@dokos: a direct debit returned (or rejected) by the customer's bank.

The bank debits the amount back (with an R-code such as AM04 "insufficient funds" or MD06
"refund request"), often with a fee. The return of one debit (every invoice sharing its
EndToEndId) is booked with a Journal Entry Dr customer receivable / Cr bank against each invoice,
so the invoices are open again and can be collected in a new file, plus Dr bank fee / Cr bank for
the fee. The rows become "Returned" and, when a bank transaction is given, the Journal Entry is
reconciled with it.

The fee account is the Fee Account of the Settings' Mode of Payment for the company (the one the
bank reconciliation uses), else the company's Bank Charges Account.
"""

import json

import frappe
from frappe import _
from frappe.utils import flt, getdate, nowdate

from erpnext.accounts.doctype.sepa_direct_debit.services.collection import is_collection

RETURNABLE_STATUSES = ("Released", "Executed")


@frappe.whitelist()
def record_direct_debit_return(
	sepa_direct_debit: str,
	row_name: str,
	bank_transaction: str | None = None,
	reason_code: str | None = None,
	fee_amount: float | str | None = 0,
	posting_date: str | None = None,
) -> str:
	"""Book the return of the debit of a row and return the Journal Entry name."""
	frappe.db.get_value("Sepa Direct Debit", sepa_direct_debit, "name", for_update=True)
	doc = frappe.get_doc("Sepa Direct Debit", sepa_direct_debit)
	doc.check_permission("submit")

	row = next((row for row in doc.payment_entries if row.name == row_name), None)
	_validate_return(doc, row)
	rows = [
		other
		for other in doc.payment_entries
		if other.name == row.name
		or (
			row.end_to_end_id
			and other.end_to_end_id == row.end_to_end_id
			and other.execution_status != "Returned"
		)
	]
	fee_amount = flt(fee_amount, 2)
	if fee_amount < 0:
		frappe.throw(_("The bank fee cannot be negative"))
	total = flt(sum(flt(other.amount) for other in rows) + fee_amount, 2)

	bank_account = frappe.db.get_value("Sepa Direct Debit Settings", doc.settings, "bank_account")
	transaction = None
	if bank_transaction:
		transaction = frappe.get_doc("Bank Transaction", bank_transaction)
		transaction.check_permission("write")
		_validate_bank_transaction(transaction, bank_account, total)
		posting_date = transaction.date

	journal_entry = make_return_journal_entry(
		doc,
		rows,
		bank_account,
		getdate(posting_date or nowdate()),
		fee_amount=fee_amount,
		reason_code=reason_code,
	)
	for other in rows:
		other.db_set(
			{
				"execution_status": "Returned",
				"return_journal_entry": journal_entry.name,
				"return_reason_code": reason_code,
			},
			update_modified=False,
		)

	if transaction:
		from erpnext.accounts.doctype.bank_reconciliation_tool.bank_reconciliation_tool import (
			reconcile_vouchers,
		)

		reconcile_vouchers(
			transaction.name,
			json.dumps(
				[{"payment_doctype": "Journal Entry", "payment_name": journal_entry.name, "amount": total}]
			),
		)

	from erpnext.accounts.payments_hub.live import RETURNED, notify  # @dokos

	notify(doc.company, RETURNED)
	return journal_entry.name


def _validate_return(doc, row) -> None:
	if doc.docstatus != 1 or not is_collection(doc):
		frappe.throw(_("{0} is not a released collection of Sales Invoices").format(frappe.bold(doc.name)))
	if not row:
		frappe.throw(_("This row does not belong to {0}").format(frappe.bold(doc.name)))
	if row.execution_status == "Returned" or row.return_journal_entry:
		frappe.throw(_("Row {0}: the debit is already returned").format(row.idx))
	if row.execution_status not in RETURNABLE_STATUSES:
		frappe.throw(_("Row {0}: the debit is not released to the bank yet").format(row.idx))


def _validate_bank_transaction(transaction, bank_account: str, total: float) -> None:
	if transaction.docstatus != 1:
		frappe.throw(_("Bank Transaction {0} must be submitted").format(frappe.bold(transaction.name)))
	if transaction.bank_account != bank_account:
		frappe.throw(
			_("Bank Transaction {0} is not on bank account {1}").format(
				frappe.bold(transaction.name), frappe.bold(bank_account)
			)
		)
	if flt(transaction.withdrawal) <= 0 or flt(transaction.unallocated_amount) + 0.005 < total:
		frappe.throw(
			_("Bank Transaction {0} has no debit of {1} left to reconcile").format(
				frappe.bold(transaction.name), total
			)
		)


def get_fee_account(doc) -> tuple[str | None, str | None]:
	"""``(account, cost center)`` of the bank fee of a returned debit."""
	from erpnext.accounts.doctype.bank_reconciliation_tool.bank_reconciliation_tool import (
		get_mode_of_payment_fee_account,
	)

	company_account, company_cost_center = frappe.get_cached_value(
		"Company", doc.company, ["bank_charges_account", "cost_center"]
	)
	account = get_mode_of_payment_fee_account(doc.mode_of_payment, doc.company)
	cost_center = None
	if account:
		cost_center = frappe.db.get_value(
			"Mode of Payment Account", {"parent": doc.mode_of_payment, "company": doc.company}, "cost_center"
		)
	return account or company_account, cost_center or company_cost_center


def make_return_journal_entry(
	doc, rows, bank_account: str, posting_date, fee_amount: float = 0, reason_code: str | None = None
):
	"""Dr customer receivable against each invoice (outstanding reopens) and bank fee / Cr bank."""
	account = frappe.db.get_value("Bank Account", bank_account, "account")
	invoices = {
		invoice.name: invoice
		for invoice in frappe.get_all(
			"Sales Invoice",
			filters={"name": ["in", [row.payment_entry for row in rows]]},
			fields=["name", "customer", "debit_to"],
		)
	}

	journal_entry = frappe.new_doc("Journal Entry")
	journal_entry.voucher_type = "Bank Entry"
	journal_entry.company = doc.company
	journal_entry.posting_date = posting_date
	journal_entry.cheque_no = rows[0].end_to_end_id or doc.name
	journal_entry.cheque_date = posting_date
	remark = _("Direct debit {0} of {1} returned by the bank").format(
		rows[0].end_to_end_id or rows[0].payment_entry, doc.name
	)
	if reason_code:
		remark += " - " + _("Reason code: {0}").format(reason_code)
	journal_entry.user_remark = remark

	for row in rows:
		invoice = invoices[row.payment_entry]
		journal_entry.append(
			"accounts",
			{
				"account": invoice.debit_to,
				"debit_in_account_currency": flt(row.amount),
				"party_type": "Customer",
				"party": invoice.customer,
				"reference_type": "Sales Invoice",
				"reference_name": invoice.name,
			},
		)

	if fee_amount:
		fee_account, cost_center = get_fee_account(doc)
		if not fee_account:
			frappe.throw(
				_(
					"Please set a Fee Account on Mode of Payment {0} or a Bank Charges Account on company {1}"
				).format(frappe.bold(doc.mode_of_payment), frappe.bold(doc.company))
			)
		journal_entry.append(
			"accounts",
			{"account": fee_account, "debit_in_account_currency": fee_amount, "cost_center": cost_center},
		)

	journal_entry.append(
		"accounts",
		{
			"account": account,
			"credit_in_account_currency": flt(sum(flt(row.amount) for row in rows) + fee_amount, 2),
			"bank_account": bank_account,
		},
	)
	journal_entry.insert()
	journal_entry.submit()
	return journal_entry
