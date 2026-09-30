# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt
"""@dokos: which references of a Payment Order are already paid, and by which Payment Entry.

Both payment paths (``PaymentOrder.make_payments_in_batch`` and the order-level bank
reconciliation) create the Payment Entries of an order. They record the entry on each
Payment Order Reference row they pay, so running them again never pays a row twice.
"""

import frappe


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
		payment_entry = paid_by.get((row.reference_doctype, row.reference_name))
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
		)
		.where(PaymentEntryReference.parenttype == "Payment Entry")
		.where(PaymentEntry.payment_order == payment_order)
		.where(PaymentEntry.docstatus == 1)
	).run(as_dict=True)
	return {(entry.reference_doctype, entry.reference_name): entry.name for entry in entries}
