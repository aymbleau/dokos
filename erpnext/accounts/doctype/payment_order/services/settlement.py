# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt
"""@dokos: clearing the transit account of a released Payment Order when the bank books it.

At release, the supplier payments of the order are booked on the transit account
(``services/release.py``). The bank line of the transfer is matched with **one** Journal Entry
Dr transit / Cr bank, dated the bank transaction date, stored on the order
(``Payment Order.clearing_journal_entry``) and reconciled with the bank transaction.
"""

import frappe
from frappe import _
from frappe.utils import flt

from erpnext.accounts.doctype.payment_order.services.release import get_released_amount


def get_clearing_vouchers(payment_order, bank_transaction) -> list[dict]:
	"""The clearing Journal Entry of the order, created on the bank transaction date if needed."""
	journal_entry = _get_open_clearing_journal_entry(payment_order)
	if not journal_entry:
		journal_entry = make_clearing_journal_entry(payment_order, bank_transaction)

	unreconciled_amount = flt(frappe.db.get_value("Journal Entry", journal_entry, "unreconciled_amount"))
	if unreconciled_amount <= 0:
		frappe.msgprint(_("Already fully reconciled: {0}").format(journal_entry), alert=True)
		return []

	already_in_bank_transaction = {row.payment_entry for row in bank_transaction.payment_entries}
	if journal_entry in already_in_bank_transaction:
		frappe.throw(
			_("{0} {1} is already allocated in Bank Transaction {2}").format(
				_("Journal Entry"), journal_entry, frappe.bold(bank_transaction.name)
			)
		)

	return [
		{
			"payment_doctype": "Journal Entry",
			"payment_name": journal_entry,
			"amount": unreconciled_amount,
		}
	]


def _get_open_clearing_journal_entry(payment_order) -> str | None:
	name = payment_order.clearing_journal_entry
	if name and frappe.db.get_value("Journal Entry", name, "docstatus") == 1:
		return name
	return None


def make_clearing_journal_entry(payment_order, bank_transaction) -> str:
	"""Dr transit / Cr bank for the amount released, on the bank transaction date."""
	amount = get_released_amount(payment_order)
	if amount <= 0:
		frappe.throw(
			_("Nothing was booked on the transit account for Payment Order {0}").format(
				frappe.bold(payment_order.name)
			)
		)
	if not payment_order.account:
		frappe.throw(
			_("Company bank account {0} has no accounting account").format(
				frappe.bold(payment_order.company_bank_account)
			)
		)

	journal_entry = frappe.new_doc("Journal Entry")
	journal_entry.voucher_type = "Bank Entry"
	journal_entry.company = payment_order.company
	journal_entry.posting_date = bank_transaction.date
	journal_entry.cheque_no = payment_order.name
	journal_entry.cheque_date = bank_transaction.date
	journal_entry.payment_order = payment_order.name
	journal_entry.user_remark = _("Transfer of Payment Order {0} booked by the bank").format(
		payment_order.name
	)
	journal_entry.append(
		"accounts",
		{"account": payment_order.transit_account, "debit_in_account_currency": amount},
	)
	journal_entry.append(
		"accounts",
		{
			"account": payment_order.account,
			"credit_in_account_currency": amount,
			"bank_account": payment_order.company_bank_account,
		},
	)
	journal_entry.insert()
	journal_entry.submit()

	payment_order.db_set("clearing_journal_entry", journal_entry.name, update_modified=False)
	return journal_entry.name
