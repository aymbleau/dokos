# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

"""Realised cash movements, read from submitted bank transactions.

Amounts come from the cash flow allocation rows written at reconciliation
(see ``allocation.py``); a transaction without any allocation row counts in
full under the ``None`` (uncategorised) key, so the grid always adds up to
the bank statement.
"""

from __future__ import annotations

from collections import defaultdict

import frappe
from frappe.query_builder.functions import Count, Sum
from frappe.utils import flt, getdate

from erpnext.accounts.doctype.bank_transaction.bank_transaction import PENDING_STATUS


def get_actuals(company, from_date, to_date, bank_accounts=None):
	"""``{(category or None, flow): {date: {"amount": signed float, "count": int}}}``

	``flow`` is the category's flow; uncategorised money is keyed by the sign
	of the movement so inflows and outflows never net against each other.
	"""
	transaction = frappe.qb.DocType("Bank Transaction")
	allocation = frappe.qb.DocType("Bank Transaction Cash Flow Allocation")
	flows = _category_flows()

	conditions = (
		(transaction.docstatus == 1)
		& (transaction.company == company)
		& (transaction.date >= getdate(from_date))
		& (transaction.date <= getdate(to_date))
		# a Pending transaction is an operation the bank feed announced but has not booked:
		# it is a forecast item, never a realised movement
		& (transaction.status != PENDING_STATUS)
	)
	if bank_accounts:
		conditions &= transaction.bank_account.isin(bank_accounts)

	actuals = defaultdict(lambda: defaultdict(lambda: {"amount": 0.0, "count": 0}))

	allocated = (
		frappe.qb.from_(allocation)
		.join(transaction)
		.on(allocation.parent == transaction.name)
		.select(
			allocation.cash_flow_category,
			transaction.date,
			(allocation.amount > 0).as_("is_inflow"),
			Sum(allocation.amount).as_("amount"),
			Count(allocation.name).as_("count"),
		)
		.where(conditions & (allocation.parenttype == "Bank Transaction"))
		.groupby(allocation.cash_flow_category, transaction.date, allocation.amount > 0)
		.run(as_dict=True)
	)
	for row in allocated:
		category = row.cash_flow_category or None
		flow = flows.get(category) if category else _flow_of_amount(row.amount)
		cell = actuals[(category, flow)][getdate(row.date)]
		cell["amount"] += flt(row.amount)
		cell["count"] += row.count

	# transactions with no allocation row at all: whole amount, uncategorised
	unallocated = (
		frappe.qb.from_(transaction)
		.left_join(allocation)
		.on((allocation.parent == transaction.name) & (allocation.parenttype == "Bank Transaction"))
		.select(
			transaction.date,
			(transaction.credit > transaction.debit).as_("is_inflow"),
			Sum(transaction.credit - transaction.debit).as_("amount"),
			Count(transaction.name).as_("count"),
		)
		.where(conditions & allocation.name.isnull())
		.groupby(transaction.date, transaction.credit > transaction.debit)
		.run(as_dict=True)
	)
	for row in unallocated:
		cell = actuals[(None, _flow_of_amount(row.amount))][getdate(row.date)]
		cell["amount"] += flt(row.amount)
		cell["count"] += row.count

	return actuals


def get_internal_transfer_movement(company, from_date, to_date, bank_accounts=None) -> float:
	"""Net movement of the bank lines that only shuffle money between own accounts.

	@dokos: an internal transfer is neither income nor spending, and leaving it
	in the burn rate made a 50 k€ move to the company's own savings account read
	as a month of losses. ``get_actuals`` already drops movements allocated to a
	``Transfer`` category, but that only works on a site that has categories at
	all: this reads the reconciled voucher instead, so it holds everywhere.

	Transactions already excluded by their allocation are left out, so a caller
	can subtract this from a total that dropped them without counting twice.
	"""
	transaction = frappe.qb.DocType("Bank Transaction")
	payment = frappe.qb.DocType("Bank Transaction Payments")

	conditions = (
		(transaction.docstatus == 1)
		& (transaction.company == company)
		& (transaction.date >= getdate(from_date))
		& (transaction.date <= getdate(to_date))
		& (transaction.status != PENDING_STATUS)
	)
	if bank_accounts:
		conditions &= transaction.bank_account.isin(bank_accounts)

	rows = (
		frappe.qb.from_(transaction)
		.join(payment)
		.on((payment.parent == transaction.name) & (payment.parenttype == "Bank Transaction"))
		.select(
			transaction.name,
			payment.payment_document,
			payment.payment_entry,
			(transaction.credit - transaction.debit).as_("amount"),
		)
		.where(conditions)
		.run(as_dict=True)
	)
	if not rows:
		return 0.0

	by_transaction = {}
	for row in rows:
		entry = by_transaction.setdefault(row.name, {"amount": flt(row.amount), "vouchers": []})
		entry["vouchers"].append((row.payment_document, row.payment_entry))

	internal = _internal_transfer_vouchers({v for entry in by_transaction.values() for v in entry["vouchers"]})
	already_excluded = _transactions_allocated_to_a_transfer(list(by_transaction))

	return sum(
		entry["amount"]
		for name, entry in by_transaction.items()
		if name not in already_excluded and all(voucher in internal for voucher in entry["vouchers"])
	)


def _internal_transfer_vouchers(vouchers) -> set:
	"""Of the given ``(doctype, name)`` pairs, those that move money between own accounts."""
	internal = set()

	payments = [name for doctype, name in vouchers if doctype == "Payment Entry" and name]
	if payments:
		for name in frappe.get_all(
			"Payment Entry",
			filters={"name": ("in", payments), "payment_type": "Internal Transfer"},
			pluck="name",
		):
			internal.add(("Payment Entry", name))

	entries = [name for doctype, name in vouchers if doctype == "Journal Entry" and name]
	if entries:
		line = frappe.qb.DocType("Journal Entry Account")
		account = frappe.qb.DocType("Account")
		rows = (
			frappe.qb.from_(line)
			.join(account)
			.on(account.name == line.account)
			.select(line.parent, account.account_type)
			.where(line.parent.isin(entries))
			.run(as_dict=True)
		)
		types_by_entry = defaultdict(list)
		for row in rows:
			types_by_entry[row.parent].append(row.account_type)
		for name, types in types_by_entry.items():
			# every leg on a bank or cash account: the money never left the company
			if types and all(account_type in ("Bank", "Cash") for account_type in types):
				internal.add(("Journal Entry", name))

	return internal


def _transactions_allocated_to_a_transfer(names) -> set:
	"""Transactions ``get_actuals`` already dropped because their category is a Transfer."""
	transfer_categories = frappe.get_all("Cash Flow Category", filters={"flow": "Transfer"}, pluck="name")
	if not transfer_categories or not names:
		return set()

	return set(
		frappe.get_all(
			"Bank Transaction Cash Flow Allocation",
			filters={
				"parenttype": "Bank Transaction",
				"parent": ("in", names),
				"cash_flow_category": ("in", transfer_categories),
			},
			pluck="parent",
		)
	)


def _category_flows() -> dict:
	return dict(frappe.get_all("Cash Flow Category", fields=["name", "flow"], as_list=True))


def _flow_of_amount(amount) -> str:
	return "Inflow" if flt(amount) >= 0 else "Outflow"


def get_actual_transactions(company, from_date, to_date, category=None, bank_accounts=None, limit=500):
	"""Bank transactions behind one cell, for the drill-down.

	``category`` None returns the uncategorised ones: transactions with an
	uncategorised allocation row or with no allocation at all.
	"""
	transaction = frappe.qb.DocType("Bank Transaction")
	allocation = frappe.qb.DocType("Bank Transaction Cash Flow Allocation")

	conditions = (
		(transaction.docstatus == 1)
		& (transaction.company == company)
		& (transaction.date >= getdate(from_date))
		& (transaction.date <= getdate(to_date))
		# a Pending transaction is an operation the bank feed announced but has not booked:
		# it is a forecast item, never a realised movement
		& (transaction.status != PENDING_STATUS)
	)
	if bank_accounts:
		conditions &= transaction.bank_account.isin(bank_accounts)

	query = (
		frappe.qb.from_(transaction)
		.left_join(allocation)
		.on((allocation.parent == transaction.name) & (allocation.parenttype == "Bank Transaction"))
		.select(
			transaction.name,
			transaction.date,
			transaction.description,
			transaction.bank_account,
			transaction.party_type,
			transaction.party,
			transaction.status,
			transaction.category.as_("bank_category"),
			transaction.cash_flow_category,
			transaction.cash_flow_provenance,
			(transaction.credit - transaction.debit).as_("transaction_amount"),
			allocation.cash_flow_category.as_("allocation_category"),
			allocation.amount.as_("allocation_amount"),
			allocation.provenance,
			allocation.account,
			allocation.voucher_type,
			allocation.voucher_no,
		)
		.where(conditions)
		.orderby(transaction.date)
		.limit(limit)
	)
	if category:
		query = query.where(allocation.cash_flow_category == category)
	else:
		query = query.where(allocation.name.isnull() | allocation.cash_flow_category.isnull())

	rows = query.run(as_dict=True)
	for row in rows:
		row.amount = (
			flt(row.allocation_amount) if row.allocation_amount is not None else flt(row.transaction_amount)
		)
	return rows
