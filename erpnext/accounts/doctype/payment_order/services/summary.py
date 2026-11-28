# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt
"""@dokos: the figures shown on a Payment Order: its total, its number of transfers and the due
date of each invoice it pays."""

import frappe
from frappe.utils import flt


def set_order_summary(doc) -> None:
	"""Fill ``total_amount``, ``number_of_transfers`` and the missing invoice due dates."""
	rows = get_payable_rows(doc)
	doc.total_amount = get_total_amount(doc, rows)
	doc.number_of_transfers = count_transfers(rows)
	set_missing_due_dates(rows)


def get_payable_rows(doc) -> list:
	return [row for row in doc.get("references") or [] if row.reference_name]


def get_total_amount(doc, rows=None) -> float:
	rows = get_payable_rows(doc) if rows is None else rows
	return flt(sum(flt(row.amount) for row in rows), doc.precision("total_amount"))


def count_transfers(rows) -> int:
	"""One transfer per supplier and beneficiary account, like the SEPA file groups the rows.

	The file may split a supplier's transfer when its remittance information exceeds 140
	characters: this is the number of beneficiaries paid, not a guarantee on the file layout."""
	return len({(row.party or row.supplier, row.bank_account) for row in rows})


def set_missing_due_dates(rows) -> None:
	invoices = [
		row.reference_name for row in rows if row.reference_doctype == "Purchase Invoice" and not row.due_date
	]
	if not invoices:
		return

	due_dates = dict(
		frappe.get_all(
			"Purchase Invoice",
			filters={"name": ["in", invoices]},
			fields=["name", "due_date"],
			as_list=True,
		)
	)
	for row in rows:
		if row.reference_doctype == "Purchase Invoice" and not row.due_date:
			row.due_date = due_dates.get(row.reference_name)
