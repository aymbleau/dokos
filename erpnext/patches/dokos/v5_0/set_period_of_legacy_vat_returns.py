# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""@dokos: give the quarterly and annual legacy VAT returns their real period.

``stamp_declared_vat_gl_entries`` gave every legacy return a period of one month. A return that
also declared entries of the months before, and that follows the previous return by three or
twelve months, covers that whole time.

Idempotent: a corrected return no longer starts on the first day of the month of its end.
"""

import frappe
from frappe.utils import add_days, get_first_day, get_last_day, getdate

DOCTYPE = "France Tax Declaration Preparation"
DETAIL = "France Tax Declaration Preparation Details"
PERIOD_LENGTHS = (3, 12)


def execute():
	for company in frappe.get_all(DOCTYPE, filters={"docstatus": 1}, pluck="company", distinct=True):
		set_periods(company)


def set_periods(company: str) -> None:
	returns = frappe.get_all(
		DOCTYPE,
		filters={"company": company, "docstatus": 1, "declaration_type": ("!=", "Opening")},
		fields=["name", "period_start", "period_end"],
		order_by="period_end asc",
	)
	previous = None
	for row in returns:
		if previous and is_legacy_month(row) and covers_earlier_months(row, previous):
			frappe.db.set_value(
				DOCTYPE, row.name, "period_start", add_days(previous.period_end, 1), update_modified=False
			)
		previous = row


def is_legacy_month(row) -> bool:
	if not (row.period_start and row.period_end):
		return False
	if getdate(row.period_start) != getdate(get_first_day(row.period_end)):
		return False
	return not frappe.db.exists("VAT Declaration Line", {"parenttype": DOCTYPE, "parent": row.name})


def covers_earlier_months(row, previous) -> bool:
	start, end = getdate(previous.period_end), getdate(row.period_end)
	months = (end.year - start.year) * 12 + end.month - start.month
	if months not in PERIOD_LENGTHS or start != getdate(get_last_day(start)):
		return False
	return bool(
		frappe.db.exists(
			DETAIL,
			{
				"parenttype": DOCTYPE,
				"parent": row.name,
				"date": ("between", [add_days(start, 1), add_days(row.period_start, -1)]),
			},
		)
	)
