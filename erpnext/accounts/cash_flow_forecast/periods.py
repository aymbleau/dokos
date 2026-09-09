# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

import math

import frappe
from frappe.utils import (
	add_days,
	add_months,
	cint,
	format_date,
	get_first_day,
	get_last_day,
	getdate,
	nowdate,
)

from erpnext.accounts.report.financial_statements import get_months

MONTHS_PER_PERIOD = {"Yearly": 12, "Half-Yearly": 6, "Quarterly": 3, "Monthly": 1}
GRANULARITIES = ("Daily", "Weekly", "Monthly", "Quarterly")


def get_period_list(period_end_date, granularity="Monthly", period_start_date=None):
	"""Build the forecast period grid, from today (or ``period_start_date``) to
	``period_end_date``.

	Each period is a ``frappe._dict`` with ``from_date``, ``to_date``, ``key``
	(safe to use as a fieldname) and ``label``.

	``granularity`` can be Daily, Weekly, Monthly, Quarterly, Half-Yearly or
	Yearly. The first period always starts on the start date; the following
	periods are aligned on calendar days / weeks / months.
	"""
	start_date = getdate(period_start_date or nowdate())
	end_date = getdate(period_end_date)

	if end_date < start_date:
		frappe.throw(frappe._("The forecast end date must be in the future"))

	if granularity == "Daily":
		periods = _get_daily_periods(start_date, end_date)
	elif granularity == "Weekly":
		periods = _get_weekly_periods(start_date, end_date)
	elif granularity == "Quarterly":
		periods = _get_quarterly_periods(start_date, end_date)
	else:
		periods = _get_monthly_periods(start_date, end_date, granularity)

	for period in periods:
		period.key = _period_key(period, granularity)
		period.label = _period_label(period, granularity)

	return periods


def get_forecast_bounds(history_months=0, horizon_months=6, today=None):
	"""Start and end dates of a grid showing ``history_months`` full months of
	actuals before today's month and ``horizon_months`` months after today."""
	today = getdate(today or nowdate())
	start = get_first_day(add_months(today, -cint(history_months))) if cint(history_months) else today
	end = add_days(get_first_day(add_months(today, cint(horizon_months) + 1)), -1)
	return start, end


def _get_daily_periods(start_date, end_date):
	periods = []
	from_date = start_date
	while from_date <= end_date:
		periods.append(frappe._dict(from_date=from_date, to_date=from_date))
		from_date = add_days(from_date, 1)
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


def _get_quarterly_periods(start_date, end_date):
	"""Calendar quarters: the first and last periods are cut at the grid bounds."""
	periods = []
	from_date = start_date
	while from_date <= end_date:
		quarter_end_month = ((from_date.month - 1) // 3 + 1) * 3
		to_date = min(get_last_day(from_date.replace(month=quarter_end_month, day=1)), end_date)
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
	if granularity == "Daily":
		return period.from_date.strftime("d_%Y_%m_%d")
	if granularity == "Weekly":
		return period.from_date.strftime("wk_%Y_%m_%d")
	if granularity == "Quarterly":
		return period.from_date.strftime("q_%Y_%m")
	return period.to_date.strftime("%b_%Y").lower().replace(" ", "_").replace("-", "_")


def _period_label(period, granularity):
	if granularity == "Daily":
		return format_date(period.from_date, "dd MMM")
	if granularity == "Monthly":
		return format_date(period.to_date, "MMM YYYY")
	if granularity == "Quarterly":
		quarter = (period.from_date.month - 1) // 3 + 1
		return f"Q{quarter} {period.from_date.year}"
	return f"{format_date(period.from_date, 'dd MMM')} - {format_date(period.to_date, 'dd MMM YYYY')}"


def split_periods(period_list, today=None):
	"""Tag every period with ``band``: past, current or future relative to today."""
	today = getdate(today or nowdate())
	for period in period_list:
		if period.to_date < today:
			period.band = "past"
		elif period.from_date > today:
			period.band = "future"
		else:
			period.band = "current"
	return period_list


def get_current_period(period_list, today=None):
	today = getdate(today or nowdate())
	for period in period_list:
		if period.from_date <= today <= period.to_date:
			return period
	return None


def spread_overdue(item, period_list, periods=2, today=None):  # @dokos
	"""Spread an overdue amount over ``periods`` consecutive periods.

	An overdue invoice is not cash that lands today: it is cash that lands
	*soon*, and putting the whole ageing balance in the current period is what
	made the current month of the reference ledger carry 140 k€ of payments
	that had been due since May. The amount is therefore split into equal
	shares over the current period and the ones that follow.

	Returns ``(period_key, share)`` pairs whose shares sum to 1. Falls back to
	a single share on the period containing ``item.date`` when the item is not
	overdue, or when the grid holds no period to spread over.
	"""
	today = getdate(today or nowdate())
	date = getdate(getattr(item, "date", item))
	periods = cint(periods) or 1

	if date >= today or periods <= 1:
		key = get_period_key_for_date(date, period_list, today=today)
		return [(key, 1.0)] if key else []

	current = get_current_period(period_list, today)
	start = period_list.index(current) if current else 0
	if not current and date >= period_list[0].from_date:
		# today is outside the grid: overdue money still lands in the first period
		start = 0

	keys = [period.key for period in period_list[start : start + periods]]
	if not keys:
		return []

	share = 1.0 / len(keys)
	return [(key, share) for key in keys]


def get_period_key_for_date(date, period_list, include_overdue_in_first=True, today=None):
	"""Return the key of the period containing ``date``.

	Dates earlier than today are bucketed in the period containing today when
	``include_overdue_in_first`` is set (overdue amounts are expected
	immediately); if today is outside the grid they land in the first period.
	Dates after the grid return None.
	"""
	date = getdate(date)
	today = getdate(today or nowdate())
	if include_overdue_in_first and date < today:
		current = get_current_period(period_list, today)
		if current:
			return current.key
		if date < period_list[0].from_date:
			return period_list[0].key

	for period in period_list:
		if period.from_date <= date <= period.to_date:
			return period.key

	return None
