# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt
"""@dokos: a credit transfer of a Payment Order returned by the beneficiary's bank.

The bank credits the amount back (with an R-code such as AC04 "account closed"). The return is
booked with a Journal Entry Dr bank / Cr supplier against the invoice, so the invoice is open
again and can be put in a new order; the row becomes "Returned" and, when a bank transaction is
given, the Journal Entry is reconciled with it.
"""

import json

import frappe
from frappe import _
from frappe.utils import flt, getdate, nowdate

RETURNABLE_STATUSES = ("Released", "Executed")


def record_return(
	payment_order: str,
	reference_row_name: str,
	bank_transaction: str | None = None,
	reason_code: str | None = None,
	posting_date=None,
) -> str:
	"""Book the return of one row of the order and return the Journal Entry name."""
	frappe.db.get_value("Payment Order", payment_order, "name", for_update=True)
	order = frappe.get_doc("Payment Order", payment_order)
	order.check_permission("submit")

	row = next((row for row in order.references if row.name == reference_row_name), None)
	_validate_return(order, row)

	transaction = None
	if bank_transaction:
		transaction = frappe.get_doc("Bank Transaction", bank_transaction)
		_validate_bank_transaction(order, row, transaction)
		posting_date = transaction.date

	journal_entry = make_return_journal_entry(
		order, row, getdate(posting_date or nowdate()), reason_code=reason_code
	)
	row.db_set(
		{
			"execution_status": "Returned",
			"return_journal_entry": journal_entry.name,
			"return_reason_code": reason_code,
		},
		update_modified=False,
	)
	# the invoice is open again: it can be put in another Payment Order (employee documents have no
	# such status: their open amount tells it)
	if row.reference_doctype == "Purchase Invoice":
		frappe.db.set_value(row.reference_doctype, row.reference_name, "payment_order_status", "Initiated")

	if transaction:
		from erpnext.accounts.doctype.bank_reconciliation_tool.bank_reconciliation_tool import (
			reconcile_vouchers,
		)

		reconcile_vouchers(
			transaction.name,
			json.dumps(
				[
					{
						"payment_doctype": "Journal Entry",
						"payment_name": journal_entry.name,
						"amount": flt(row.amount),
					}
				]
			),
		)

	order.reload()
	order.check_execution_status()
	return journal_entry.name


def _validate_return(order, row) -> None:
	if order.docstatus != 1:
		frappe.throw(_("Payment Order {0} must be submitted first").format(frappe.bold(order.name)))
	if not row:
		frappe.throw(_("This row does not belong to Payment Order {0}").format(frappe.bold(order.name)))
	from erpnext.accounts.doctype.payment_order.services.employees import EMPLOYEE_DOCTYPES, is_employee_order

	if row.reference_doctype != "Purchase Invoice" and not (
		is_employee_order(order) and row.reference_doctype in EMPLOYEE_DOCTYPES
	):
		frappe.throw(_("Row {0}: only the payment of a Purchase Invoice can be returned").format(row.idx))
	if row.execution_status == "Returned" or row.return_journal_entry:
		frappe.throw(_("Row {0}: the payment is already returned").format(row.idx))
	if row.execution_status not in RETURNABLE_STATUSES:
		frappe.throw(_("Row {0}: the payment is not released to the bank yet").format(row.idx))


def _validate_bank_transaction(order, row, transaction) -> None:
	if transaction.docstatus != 1:
		frappe.throw(_("Bank Transaction {0} must be submitted").format(frappe.bold(transaction.name)))
	if transaction.bank_account != order.company_bank_account:
		frappe.throw(
			_("Bank Transaction {0} is not on bank account {1}").format(
				frappe.bold(transaction.name), frappe.bold(order.company_bank_account)
			)
		)
	if flt(transaction.deposit) <= 0 or flt(transaction.unallocated_amount) < flt(row.amount):
		frappe.throw(
			_("Bank Transaction {0} has no credit of {1} left to reconcile").format(
				frappe.bold(transaction.name), row.amount
			)
		)


def make_return_journal_entry(order, row, posting_date, reason_code: str | None = None):
	"""Dr bank / Cr supplier payable against the invoice (its outstanding amount reopens).

	An employee row credits the account it was paid on: an Expense Claim reopens; net pay is owed
	to the employee again (a Journal Entry credit row cannot reference the payroll entry)."""
	from erpnext.accounts.doctype.payment_order.services.employees import EMPLOYEE, party_account, row_party

	party_type, party = row_party(row)
	if party_type == EMPLOYEE:
		credit_to = party_account(row)
	else:
		credit_to = frappe.db.get_value(row.reference_doctype, row.reference_name, "credit_to")
	amount = flt(row.amount)

	journal_entry = frappe.new_doc("Journal Entry")
	journal_entry.voucher_type = "Bank Entry"
	journal_entry.company = order.company
	journal_entry.posting_date = posting_date
	journal_entry.cheque_no = row.end_to_end_id or order.name
	journal_entry.cheque_date = posting_date
	journal_entry.payment_order = order.name
	remark = _("Transfer of {0} {1} (Payment Order {2}) returned by the bank").format(
		_(row.reference_doctype), row.reference_name, order.name
	)
	if reason_code:
		remark += " - " + _("Reason code: {0}").format(reason_code)
	journal_entry.user_remark = remark
	journal_entry.append(
		"accounts",
		{
			"account": order.account,
			"debit_in_account_currency": amount,
			"bank_account": order.company_bank_account,
		},
	)
	journal_entry.append(
		"accounts",
		{
			"account": credit_to,
			"credit_in_account_currency": amount,
			"party_type": party_type,
			"party": party,
			"reference_type": None if row.reference_doctype == "Journal Entry" else row.reference_doctype,
			"reference_name": None if row.reference_doctype == "Journal Entry" else row.reference_name,
		},
	)
	journal_entry.insert()
	journal_entry.submit()
	return journal_entry
