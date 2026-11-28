# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt
"""@dokos: the execution status of a Payment Order and of each of its rows.

Row statuses: ``Ordered`` (submitted) → ``Released`` (file sent to the bank) → ``Executed``
(the bank booked it) or ``Returned`` (the beneficiary's bank sent it back).

- An order **released via a transit account** is executed when its clearing Journal Entry is
  reconciled with the bank transaction (batch booking: one bank line for the whole file).
- Any other order is executed reference by reference, when the payment of the reference is
  reconciled with the bank (``payment_order.get_executed_references``).

Returned rows never count as executed: an order with returned rows is at best "Partially
Executed".
"""

import frappe
from frappe.utils import flt


def get_row_execution_statuses(order) -> dict[str, str]:
	"""``{row name: execution status}`` of the order's rows."""
	from erpnext.accounts.doctype.payment_order.payment_order import get_executed_references

	released = is_released(order)
	executed_rows = set()
	if order.transit_account:
		executed = (
			{(row.reference_doctype, row.reference_name) for row in order.references}
			if is_cleared(order)
			else set()
		)
	elif order.payment_order_type == "Employee":
		# a payroll entry pays several employees: each row is executed by its own Payment Entry
		executed = set()
		executed_rows = _rows_with_reconciled_payment(order.references)
	else:
		executed = get_executed_references(order.references)

	statuses = {}
	for row in order.references:
		if row.execution_status == "Returned" or row.return_journal_entry:
			statuses[row.name] = "Returned"
		elif (row.reference_doctype, row.reference_name) in executed or row.name in executed_rows:
			statuses[row.name] = "Executed"
		elif released:
			statuses[row.name] = "Released"
		else:
			statuses[row.name] = "Ordered"
	return statuses


def _rows_with_reconciled_payment(rows) -> set[str]:
	payment_entries = {row.payment_entry for row in rows if row.payment_entry}
	if not payment_entries:
		return set()
	reconciled = set(
		frappe.get_all(
			"Payment Entry",
			filters={"name": ["in", list(payment_entries)], "docstatus": 1, "unreconciled_amount": ["<=", 0]},
			pluck="name",
		)
	)
	return {row.name for row in rows if row.payment_entry in reconciled}


def get_order_status(order, statuses: dict[str, str]) -> str:
	total = len(statuses)
	executed = sum(1 for status in statuses.values() if status == "Executed")
	returned = sum(1 for status in statuses.values() if status == "Returned")

	if total and executed == total:
		return "Executed"
	if executed or (returned and is_cleared(order)):
		return "Partially Executed"
	if is_released(order):
		return "Released"
	return "Payment Ordered"


def is_released(order) -> bool:
	return bool(
		order.transit_account
		or (order.sepa_file and frappe.db.get_value("Sepa Direct Debit", order.sepa_file, "docstatus") == 1)
	)


def is_cleared(order) -> bool:
	"""The clearing Journal Entry of a transit order is reconciled with the bank."""
	if not (order.transit_account and order.clearing_journal_entry):
		return False
	journal_entry = frappe.db.get_value(
		"Journal Entry", order.clearing_journal_entry, ["docstatus", "unreconciled_amount"], as_dict=True
	)
	return bool(
		journal_entry and journal_entry.docstatus == 1 and flt(journal_entry.unreconciled_amount) <= 0
	)
