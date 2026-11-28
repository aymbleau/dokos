# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt
"""@dokos: which references of a Payment Order are already paid, and by which Payment Entry.

Both payment paths (``PaymentOrder.make_payments_in_batch`` and the order-level bank
reconciliation) create the Payment Entries of an order. They record the entry on each
Payment Order Reference row they pay, so running them again never pays a row twice.
"""

from itertools import groupby

import frappe
from frappe.utils import flt


def make_supplier_payment_entries(
	payment_order,
	rows,
	paid_from: str | None = None,
	posting_date=None,
	company_bank_account: str | None = None,
) -> list:
	"""Create and submit one Payment Entry per supplier of the given rows, and link it to them.

	- ``paid_from``: the account the payments leave; the order's bank account by default, the
	  transit account when the order is released to the bank;
	- ``posting_date``: today by default (the execution date at release, the bank transaction date
	  at reconciliation);
	- ``company_bank_account``: the company Bank Account set on the entries (none for transit
	  entries: they never reach the bank and must not be offered in the bank reconciliation).
	"""
	from erpnext.accounts.doctype.payment_order.services.employees import (
		is_employee_order,
		make_employee_payment_entries,
	)

	if is_employee_order(payment_order):
		return make_employee_payment_entries(
			payment_order, rows, paid_from, posting_date, company_bank_account
		)

	payment_entries = []
	for _supplier, group in groupby(
		sorted(rows, key=lambda row: row.supplier or ""), lambda row: row.supplier
	):
		entries = list(group)
		payment_entry = build_supplier_payment_entry(
			payment_order,
			entries,
			paid_from=paid_from,
			posting_date=posting_date,
			company_bank_account=company_bank_account,
		)
		payment_entry.insert()
		payment_entry.submit()
		link_payment_entry(entries, payment_entry.name)
		payment_entries.append(payment_entry)
	return payment_entries


def build_supplier_payment_entry(
	payment_order,
	rows,
	paid_from: str | None = None,
	posting_date=None,
	company_bank_account: str | None = None,
):
	"""A draft Payment Entry paying the rows of one supplier, each row for its own amount."""
	from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry
	from erpnext.accounts.utils import get_account_currency

	paid_from = paid_from or payment_order.account
	supplier = rows[0].supplier
	payment_entry = get_payment_entry(
		rows[0].reference_doctype,
		rows[0].reference_name,
		party_amount=sum(flt(row.amount) for row in rows),
		bank_account=paid_from,
		reference_date=payment_order.posting_date,
	)
	if posting_date:
		payment_entry.posting_date = posting_date
	payment_entry.mode_of_payment = frappe.get_cached_value("Supplier", supplier, "mode_of_payment")
	payment_entry.bank_account = company_bank_account
	if paid_from and payment_entry.paid_from != paid_from:
		# the invoice's mode of payment takes precedence over `bank_account` in get_payment_entry
		payment_entry.paid_from = paid_from
		payment_entry.paid_from_account_currency = get_account_currency(paid_from)
		payment_entry.paid_from_account_type = frappe.get_cached_value("Account", paid_from, "account_type")
	if len(party_bank_accounts := {row.bank_account for row in rows}) == 1:
		payment_entry.party_bank_account = party_bank_accounts.pop()

	# get_payment_entry allocates the whole party amount to the first reference
	for reference in payment_entry.references:
		if (reference.reference_doctype, reference.reference_name) == (
			rows[0].reference_doctype,
			rows[0].reference_name,
		):
			reference.allocated_amount = rows[0].amount

	for row in rows[1:]:
		payment_entry.append(
			"references",
			{
				"reference_doctype": row.reference_doctype,
				"reference_name": row.reference_name,
				"allocated_amount": row.amount,
			},
		)

	payment_entry.reference_no = (supplier or "")[:10] + "/" + payment_order.name  # at most 35 characters
	payment_entry.reference_date = posting_date or payment_order.posting_date
	payment_entry.payment_order = payment_order.name
	return payment_entry


def get_unpaid_references(payment_order) -> list:
	"""Return the reference rows that no submitted Payment Entry pays yet.

	A row is paid when its ``payment_entry`` is set, or when a submitted Payment Entry linked to
	the order already allocates to its document (entries created before ``payment_entry`` was
	recorded): those rows get their ``payment_entry`` backfilled.
	"""
	rows = [row for row in payment_order.references if not row.payment_entry]
	if not rows:
		return []

	paid_by = _get_linked_payment_entries(payment_order.name)
	unpaid = []
	for row in rows:
		# a payroll entry pays several employees: the party tells their Payment Entries apart
		payment_entry = paid_by.get(
			(row.reference_doctype, row.reference_name, row.party or row.supplier)
		) or paid_by.get((row.reference_doctype, row.reference_name))
		if payment_entry:
			link_payment_entry([row], payment_entry)
		else:
			unpaid.append(row)
	return unpaid


def link_payment_entry(rows, payment_entry: str) -> None:
	"""Record the Payment Entry paying each row (the order is submitted: write to the database)."""
	for row in rows:
		row.db_set("payment_entry", payment_entry, update_modified=False)


def _get_linked_payment_entries(payment_order: str) -> dict[tuple[str, str], str]:
	PaymentEntry = frappe.qb.DocType("Payment Entry")
	PaymentEntryReference = frappe.qb.DocType("Payment Entry Reference")
	entries = (
		frappe.qb.from_(PaymentEntryReference)
		.inner_join(PaymentEntry)
		.on(PaymentEntry.name == PaymentEntryReference.parent)
		.select(
			PaymentEntryReference.reference_doctype,
			PaymentEntryReference.reference_name,
			PaymentEntry.name,
			PaymentEntry.party,
		)
		.where(PaymentEntryReference.parenttype == "Payment Entry")
		.where(PaymentEntry.payment_order == payment_order)
		.where(PaymentEntry.docstatus == 1)
	).run(as_dict=True)
	paid_by = {}
	for entry in entries:
		paid_by[(entry.reference_doctype, entry.reference_name, entry.party)] = entry.name
		paid_by.setdefault((entry.reference_doctype, entry.reference_name), entry.name)
	return paid_by
