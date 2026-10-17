# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""@dokos: the period and the due date of a DES or an état récapitulatif TVA.

Pure. A declaration covers one calendar month, read on the posting date of the invoices.

The due date is the date of the official calendar (``codes/calendar_<year>.json``) when one is
shipped for the year. Otherwise it is the 10th working day of the following month: Monday to
Saturday, public holidays excluded. The customs page does not define "jour ouvrable"; this rule
gives the dates of the 2026 calendar.

The caller gives the holidays (:func:`get_due_date`): the company holiday list when it has one,
else :func:`french_public_holidays`.
"""

from collections.abc import Iterable
from datetime import date, timedelta

from erpnext.regional.france.intra_eu.catalogue import get_official_due_date

#: The working day of the following month the declarations are due on.
DUE_WORKING_DAY = 10
#: ``date.weekday()`` of Sunday, the only day of the week that is not a working day.
SUNDAY = 6


def month_bounds(day: date) -> tuple[date, date]:
	"""The first and the last day of the month of ``day``."""
	first = day.replace(day=1)
	return first, next_month_start(first) - timedelta(days=1)


def next_month_start(day: date) -> date:
	"""The first day of the month after the month of ``day``."""
	if day.month == 12:
		return date(day.year + 1, 1, 1)
	return date(day.year, day.month + 1, 1)


def is_calendar_month(period_start: date, period_end: date) -> bool:
	"""Whether the period is exactly one calendar month."""
	return (period_start, period_end) == month_bounds(period_start)


def period_key(period_start: date) -> str:
	"""``YYYY-MM``, the reference period of a declaration."""
	return f"{period_start.year:04d}-{period_start.month:02d}"


def tenth_working_day(year: int, month: int, holidays: Iterable[date] = ()) -> date:
	"""The :data:`DUE_WORKING_DAY`-th working day of ``month``: Monday to Saturday, ``holidays``
	excluded."""
	holidays = set(holidays)
	day, count = date(year, month, 1), 0
	while True:
		if day.weekday() != SUNDAY and day not in holidays:
			count += 1
			if count == DUE_WORKING_DAY:
				return day
		day += timedelta(days=1)


def get_due_date(period_start: date, holidays: Iterable[date] | None = None) -> date:
	"""The due date of the declaration of the month of ``period_start``.

	The official calendar wins. Without one, the 10th working day of the following month,
	``holidays`` excluded (the French public holidays when ``None``)."""
	official = get_official_due_date(period_start.year, period_start.month)
	if official:
		return official
	following = next_month_start(period_start)
	if holidays is None:
		holidays = french_public_holidays(following.year)
	return tenth_working_day(following.year, following.month, holidays)


def french_public_holidays(year: int) -> set[date]:
	"""The eleven public holidays of metropolitan France (Code du travail, art. L3133-1)."""
	easter = easter_sunday(year)
	fixed = ((1, 1), (5, 1), (5, 8), (7, 14), (8, 15), (11, 1), (11, 11), (12, 25))
	movable = (easter + timedelta(days=1), easter + timedelta(days=39), easter + timedelta(days=50))
	return {date(year, month, day) for month, day in fixed} | set(movable)


def easter_sunday(year: int) -> date:
	"""Easter Sunday of the Gregorian calendar (anonymous Gregorian algorithm)."""
	a, b, c = year % 19, year // 100, year % 100
	d, e = b // 4, b % 4
	f = (b + 8) // 25
	g = (b - f + 1) // 3
	h = (19 * a + b - d - g + 15) % 30
	i, k = c // 4, c % 4
	leap = (32 + 2 * e + 2 * i - h - k) % 7
	m = (a + 11 * h + 22 * leap) // 451
	month = (h + leap - 7 * m + 114) // 31
	day = (h + leap - 7 * m + 114) % 31 + 1
	return date(year, month, day)
