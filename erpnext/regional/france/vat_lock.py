# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""@dokos: the lock of the declared VAT periods, and the check of the year end.

A declared return stamps its entries: they cannot be cancelled, and a voucher posted later in
the period goes to the next return as a late entry. This is the soft lock, the default.

A company may ask for a hard lock (``France Tax Settings.vat_lock_policy``): the accounts of the
company are then frozen up to the end of each declared period, with the native freeze of the
company (``Company.accounts_frozen_till_date``). Only the role allowed on frozen entries posts
before this date.

The freeze is set when the return entry is posted, not when the return is declared: the return
entry is dated on the last day of the period, and a freeze set before it would refuse it. A
return without amounts has no entry, so it freezes when it is declared.

At the year end, the Period Closing Voucher tells which periods of the year have no declared
return. It does not block: the return of the last period is often filed after the closing.
"""

import frappe
from frappe import _
from frappe.utils import add_days, add_months, formatdate, get_first_day, getdate

from erpnext.regional.doctype.france_tax_settings.france_tax_settings import get_settings
from erpnext.regional.france.vat_accounts import REGIME_NORMAL
from erpnext.regional.france.vat_takeover import get_opening_cutoff

LOCK_SOFT = "Soft"
LOCK_HARD = "Hard"

DECLARATION = "France Tax Declaration Preparation"

PERIOD_MONTHS = {"Monthly": 1, "Quarterly": 3, "Annual": 12}


def freeze_declared_period(declaration) -> None:
	"""Hard lock: freeze the accounts of the company up to the end of the declared period.

	The freeze only moves forward. A rectificative return never moves it: its period is over.
	"""
	if declaration.get("is_rectificative"):
		return
	if get_settings(declaration.company).vat_lock_policy != LOCK_HARD:
		return

	period_end = getdate(declaration.period_end)
	frozen_until = frappe.db.get_value("Company", declaration.company, "accounts_frozen_till_date")
	if frozen_until and getdate(frozen_until) >= period_end:
		return

	from erpnext.stock.utils import check_pending_reposting

	if check_pending_reposting(period_end, declaration.company, throw_error=False):
		# the company form refuses a freeze over a stock reposting in progress
		frappe.msgprint(
			_(
				"The accounts are not frozen up to {0}: backdated stock entries are still processed. Freeze them on the company once the processing is over."
			).format(frappe.bold(formatdate(period_end))),
			title=_("VAT period not locked"),
			indicator="orange",
		)
		return

	frappe.db.set_value("Company", declaration.company, "accounts_frozen_till_date", period_end)
	frappe.msgprint(
		_("The VAT of this period is declared: the accounts are frozen up to {0}.").format(
			frappe.bold(formatdate(period_end))
		),
		title=_("VAT period locked"),
		indicator="blue",
		alert=True,
	)


def get_expected_periods(start, end, months: int) -> list[tuple]:
	"""The return periods of ``months`` months between two dates, as ``(start, end)``."""
	periods = []
	period_start, end = get_first_day(getdate(start)), getdate(end)
	while period_start <= end:
		next_start = getdate(add_months(period_start, months))
		periods.append((period_start, getdate(add_days(next_start, -1))))
		period_start = next_start
	return periods


def get_undeclared_periods(company: str, start, end) -> list[tuple]:
	"""The periods between two dates that no declared return covers.

	Nothing for a company outside the régime réel normal: it files no periodic return. A period
	declared outside Dokos (the opening return of the VAT take-over) is declared.
	"""
	settings = get_settings(company)
	if settings.vat_regime != REGIME_NORMAL:
		return []

	declared_until = get_opening_cutoff(company)
	declared = frappe.get_all(
		DECLARATION,
		filters={
			"company": company,
			"docstatus": 1,
			"period_start": ("<=", end),
			"period_end": (">=", start),
		},
		fields=["period_start", "period_end"],
	)
	months = PERIOD_MONTHS.get(settings.vat_periodicity) or 1
	return [
		(period_start, period_end)
		for period_start, period_end in get_expected_periods(start, end, months)
		if not (declared_until and period_end <= declared_until)
		and not any(
			getdate(row.period_start) <= period_start and getdate(row.period_end) >= period_end
			for row in declared
		)
	]


def warn_undeclared_periods(doc, method=None) -> None:
	"""``Period Closing Voucher.validate`` hook: the periods of the year without a return."""
	if not (doc.company and doc.period_start_date and doc.period_end_date):
		return
	if frappe.get_cached_value("Company", doc.company, "country") != "France":
		return

	periods = get_undeclared_periods(doc.company, doc.period_start_date, doc.period_end_date)
	if not periods:
		return
	frappe.msgprint(
		_("No VAT return is declared for: {0}. Check the VAT of these periods before the closing.").format(
			", ".join(
				formatdate(period_start, "MM-yyyy")
				if period_start.month == period_end.month
				else f"{formatdate(period_start, 'MM-yyyy')} – {formatdate(period_end, 'MM-yyyy')}"
				for period_start, period_end in periods
			)
		),
		title=_("VAT periods without a return"),
		indicator="orange",
	)
