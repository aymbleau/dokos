# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
# @dokos
"""Employee capacity and assigned load, per day, for the Project Management view.

Capacity (minutes available per employee per ISO date) is computed as:

1. the base minutes of the day:
   - the employee's Employment Contract (hrms) covering the date — the contract is not
     submittable, so "active" means ``date_of_joining <= date <= relieving_date`` (or no
     relieving date); the most recent one wins. Per-weekday hours are used; when they are
     all 0 but ``weekly_working_hours`` is set, weekly / 5 is spread over Monday-Friday;
   - otherwise HR Settings ``standard_working_hours`` (when > 0) on Monday-Friday;
   - otherwise 8 hours on Monday-Friday.
   Without a contract, weekends are always 0: holiday lists often lack weekly-off rows,
   so relying on them would give an 8h Saturday. Working weekends require a contract.
2. minus the employee's holidays (``get_holiday_list_for_employee``, resolved as on the
   range start): a full holiday gives 0, a half-day holiday halves the day. A
   ``weekly_off`` row is ignored when the day's base comes from a contract that explicitly
   plans hours on that weekday (the contract is more specific than a company list).
3. minus approved leave (hrms ``Leave Application``, submitted and Approved): a half-day
   leave removes half of the day's base, a full leave removes the whole day.

Nothing is cached across requests; every source is read in one batched query.
"""

import datetime

import frappe
from frappe.query_builder.functions import IfNull
from frappe.utils import cint, flt, getdate

DEFAULT_DAY_HOURS = 8  # @dokos
WEEKDAY_FIELDS = (  # @dokos: index = date.weekday()
	"monday",
	"tuesday",
	"wednesday",
	"thursday",
	"friday",
	"saturday",
	"sunday",
)


def date_range(start, end) -> list[datetime.date]:  # @dokos
	"""Every date between ``start`` and ``end`` (inclusive)."""
	start, end = getdate(start), getdate(end)
	return [start + datetime.timedelta(days=i) for i in range((end - start).days + 1)]


def _clean_employees(employees) -> list[str]:  # @dokos
	if isinstance(employees, str):
		employees = frappe.parse_json(employees) if employees.startswith("[") else [employees]
	return list(dict.fromkeys(e for e in (employees or []) if e))


def _hrms_doctype(doctype: str) -> bool:  # @dokos
	return "hrms" in frappe.get_installed_apps() and bool(frappe.db.exists("DocType", doctype))


def _default_day_minutes() -> int:  # @dokos
	hours = 0.0
	if frappe.db.exists("DocType", "HR Settings"):
		hours = flt(frappe.db.get_single_value("HR Settings", "standard_working_hours"))
	return round((hours if hours > 0 else DEFAULT_DAY_HOURS) * 60)


def _get_contracts(employees: list[str], start, end) -> dict[str, list]:  # @dokos
	if not _hrms_doctype("Employment Contract"):
		return {}

	ec = frappe.qb.DocType("Employment Contract")
	rows = (
		frappe.qb.from_(ec)
		.select(
			ec.employee,
			ec.date_of_joining,
			ec.relieving_date,
			ec.weekly_working_hours,
			*(ec[f] for f in WEEKDAY_FIELDS),
		)
		.where(
			ec.employee.isin(employees)
			& (ec.date_of_joining <= end)
			& (ec.relieving_date.isnull() | (ec.relieving_date >= start))
		)
		.orderby(ec.date_of_joining)
	).run(as_dict=True)

	contracts = {}
	for row in rows:
		contracts.setdefault(row.employee, []).append(row)
	return contracts


def _contract_minutes(contract, day: datetime.date) -> int:  # @dokos
	hours = [flt(contract.get(f)) for f in WEEKDAY_FIELDS]
	if not any(hours) and flt(contract.weekly_working_hours) > 0:
		weekly = flt(contract.weekly_working_hours) / 5
		hours = [weekly] * 5 + [0, 0]
	return round(hours[day.weekday()] * 60)


def _contract_for(contracts: list, day: datetime.date):  # @dokos
	match = None
	for c in contracts:  # ordered by date_of_joining: the latest covering one wins
		if getdate(c.date_of_joining) <= day and (not c.relieving_date or getdate(c.relieving_date) >= day):
			match = c
	return match


def _get_holidays(employees: list[str], start, end) -> dict[str, dict]:  # @dokos
	"""``{employee: {date: Holiday row}}`` for the employees' holiday lists."""
	from erpnext.setup.doctype.employee.employee import get_holiday_list_for_employee

	list_by_employee = {}
	for emp in employees:
		try:
			list_by_employee[emp] = get_holiday_list_for_employee(emp, raise_exception=False, as_on=start)
		except frappe.ValidationError:
			list_by_employee[emp] = None

	lists = {hl for hl in list_by_employee.values() if hl}
	if not lists:
		return {}

	holiday = frappe.qb.DocType("Holiday")
	rows = (
		frappe.qb.from_(holiday)
		.select(holiday.parent, holiday.holiday_date, holiday.weekly_off, holiday.is_half_day)
		.where(
			(holiday.parenttype == "Holiday List")
			& holiday.parent.isin(list(lists))
			& (holiday.holiday_date >= start)
			& (holiday.holiday_date <= end)
		)
	).run(as_dict=True)

	by_list = {}
	for row in rows:
		by_list.setdefault(row.parent, {})[getdate(row.holiday_date)] = row

	return {emp: by_list.get(hl, {}) for emp, hl in list_by_employee.items() if hl}


def _get_leaves(employees: list[str], start, end) -> dict[str, dict[datetime.date, float]]:  # @dokos
	"""``{employee: {date: fraction of the day on leave (0.5 or 1)}}``."""
	if not _hrms_doctype("Leave Application"):
		return {}

	la = frappe.qb.DocType("Leave Application")
	rows = (
		frappe.qb.from_(la)
		.select(la.employee, la.from_date, la.to_date, la.half_day, la.half_day_date)
		.where(
			la.employee.isin(employees)
			& (la.docstatus == 1)
			& (la.status == "Approved")
			& (la.from_date <= end)
			& (la.to_date >= start)
		)
	).run(as_dict=True)

	leaves = {}
	start, end = getdate(start), getdate(end)
	for row in rows:
		from_date, to_date = getdate(row.from_date), getdate(row.to_date)
		half_day_date = getdate(row.half_day_date) if row.half_day_date else None
		if cint(row.half_day) and not half_day_date and from_date == to_date:
			half_day_date = from_date
		for day in date_range(max(from_date, start), min(to_date, end)):
			fraction = 0.5 if (cint(row.half_day) and day == half_day_date) else 1.0
			per_day = leaves.setdefault(row.employee, {})
			per_day[day] = min(1.0, per_day.get(day, 0) + fraction)
	return leaves


def get_capacity(employees: list[str], start: str, end: str) -> dict[str, dict[str, int]]:  # @dokos
	"""Minutes available per employee per ISO date (inclusive range). See module docstring."""
	employees = _clean_employees(employees)
	start, end = getdate(start), getdate(end)
	if not employees or start > end:
		return {emp: {} for emp in employees}

	days = date_range(start, end)
	default_minutes = _default_day_minutes()
	contracts = _get_contracts(employees, start, end)
	holidays = _get_holidays(employees, start, end)
	leaves = _get_leaves(employees, start, end)

	capacity = {}
	for emp in employees:
		per_day = {}
		for day in days:
			contract = _contract_for(contracts.get(emp, []), day)
			if contract:
				base = _contract_minutes(contract, day)
			else:
				base = default_minutes if day.weekday() < 5 else 0

			factor = 1.0
			if hol := holidays.get(emp, {}).get(day):
				if not (cint(hol.weekly_off) and contract and base):
					factor = 0.5 if cint(hol.is_half_day) else 0.0
			factor = max(0.0, factor - leaves.get(emp, {}).get(day, 0))

			per_day[day.isoformat()] = round(base * factor)
		capacity[emp] = per_day
	return capacity


def get_load(employees: list[str], start: str, end: str) -> dict[str, dict[str, int]]:  # @dokos
	"""Assigned minutes per employee per ISO date, from Task Assignments overlapping the
	range (``duration`` is seconds per day, applied to every day of start_date..end_date)."""
	employees = _clean_employees(employees)
	start, end = getdate(start), getdate(end)
	load = {emp: {} for emp in employees}
	if not employees or start > end:
		return load

	ta = frappe.qb.DocType("Task Assignment")
	row = frappe.qb.DocType("Task Assignment Row")
	rows = (
		frappe.qb.from_(ta)
		.join(row)
		.on((row.parent == ta.name) & (row.parenttype == "Task Assignment"))
		.select(row.employee, ta.start_date, ta.end_date, IfNull(ta.duration, 0).as_("duration"))
		.where(
			(row.parentfield == "assigned_to")
			& row.employee.isin(employees)
			& (ta.start_date <= end)
			& (ta.end_date >= start)
		)
	).run(as_dict=True)

	for r in rows:
		minutes = round(flt(r.duration) / 60)
		if not minutes:
			continue
		per_day = load[r.employee]
		for day in date_range(max(getdate(r.start_date), start), min(getdate(r.end_date), end)):
			key = day.isoformat()
			per_day[key] = per_day.get(key, 0) + minutes
	return load


@frappe.whitelist()
def get_availability(employees: str | list, start: str, end: str) -> dict:  # @dokos
	"""``{"capacity": {emp: {date: minutes}}, "load": {emp: {date: minutes}}}``.

	Capacity reveals holidays/leave; it is gated on Task Assignment read, like the
	planning view that consumes it."""
	frappe.has_permission("Task Assignment", "read", throw=True)
	employees = _clean_employees(employees)
	return {"capacity": get_capacity(employees, start, end), "load": get_load(employees, start, end)}
