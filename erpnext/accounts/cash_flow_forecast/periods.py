# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

import math

import frappe
from frappe.utils import add_days, add_months, cint, format_date, get_first_day, getdate, nowdate

from erpnext.accounts.report.financial_statements import get_months

MONTHS_PER_PERIOD = {"Yearly": 12, "Half-Yearly": 6, "Quarterly": 3, "Monthly": 1}


def get_period_list(period_end_date, granularity="Monthly", period_start_date=None):
	"""Build the forecast period grid, from today (or ``period_start_date``) to
	``period_end_date``.

	Each period is a ``frappe._dict`` with ``from_date``, ``to_date``, ``key``
	(safe to use as a fieldname) and ``label``.

	``granularity`` can be Weekly, Monthly, Quarterly, Half-Yearly or Yearly.
	The first period always starts on the start date; the following periods are
	aligned on calendar weeks / months.
	"""
	start_date = getdate(period_start_date or nowdate())
	end_date = getdate(period_end_date)

	if end_date < start_date:
		frappe.throw(frappe._("The forecast end date must be in the future"))

	if granularity == "Weekly":
		periods = _get_weekly_periods(start_date, end_date)
	else:
		periods = _get_monthly_periods(start_date, end_date, granularity)

	for period in periods:
		period.key = _period_key(period, granularity)
		period.label = _period_label(period, granularity)

	return periods


def _get_weekly_periods(start_date, end_date):
	periods = []
	from_date = start_date
	while from_date <= end_date:
		# end of ISO week (Sunday); date.weekday() is 0 for Monday
		to_date = min(add_days(from_date, 6 - from_date.weekday()), end_date)
		periods.append(frappe._dict(from_date=from_date, to_date=to_date))
		from_date = add_days(to_date, 1)
	return periods


def _get_monthly_periods(start_date, end_date, granularity):
	months_to_add = MONTHS_PER_PERIOD.get(granularity, 1)
	periods = []

	from_date = start_date
	months = get_months(start_date, end_date)

	for i in range(cint(math.ceil(months / months_to_add))):
		if i == 0:
			to_date = add_months(get_first_day(from_date), months_to_add)
		else:
			to_date = add_months(from_date, months_to_add)

		next_from_date = to_date
		to_date = min(add_days(to_date, -1), end_date)

		periods.append(frappe._dict(from_date=from_date, to_date=to_date))
		from_date = next_from_date

		if to_date >= end_date:
			break

	return periods


def _period_key(period, granularity):
	if granularity == "Weekly":
		return period.from_date.strftime("wk_%Y_%m_%d")
	return period.to_date.strftime("%b_%Y").lower().replace(" ", "_").replace("-", "_")


def _period_label(period, granularity):
	if granularity == "Monthly":
		return format_date(period.to_date, "MMM YYYY")
	return f"{format_date(period.from_date, 'dd MMM')} - {format_date(period.to_date, 'dd MMM YYYY')}"


def get_period_key_for_date(date, period_list, include_overdue_in_first=True):
	"""Return the key of the period containing ``date``.

	Dates earlier than the grid are bucketed in the first period when
	``include_overdue_in_first`` is set (overdue amounts are expected
	immediately); dates after the grid return None.
	"""
	date = getdate(date)
	if include_overdue_in_first and date < period_list[0].from_date:
		return period_list[0].key

	for period in period_list:
		if period.from_date <= date <= period.to_date:
			return period.key

	return None
