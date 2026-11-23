# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
# @dokos
"""Backend of the Project Management view (``/desk/project/view/pm``): Plan mode data,
quick task / project creation and the Log Time weekly grid."""

import datetime
import re

import frappe
from frappe import _
from frappe.query_builder.functions import CalendarDate, IfNull, Sum
from frappe.utils import add_days, add_to_date, cint, flt, get_datetime, get_first_day_of_week, getdate

from erpnext.projects.capacity import _clean_employees, _get_leaves, date_range, get_capacity, get_load

PLAN_PROJECT_LIMIT = 200  # @dokos
PLAN_TASK_LIMIT = 5000  # @dokos
DAY_START = datetime.time(9, 0)  # @dokos: first slot used to stack the week grid time logs
# @dokos: roles allowed to read/write another employee's week in the Log Time grid
WEEK_MANAGER_ROLES = {"Projects Manager", "Projects User", "HR Manager", "HR User", "System Manager"}
KEY_SEPARATOR = "|"  # @dokos: week grid row key = project|task|activity_type


def _parse(value, default=None):  # @dokos
	if value in (None, ""):
		return default
	return frappe.parse_json(value) if isinstance(value, str) else value


# ---------------------------------------------------------------------------------------
# Plan mode
# ---------------------------------------------------------------------------------------


def _assign_users(assign: str | None) -> list[str]:  # @dokos
	try:
		users = frappe.parse_json(assign) if assign else []
	except ValueError:
		return []
	return [u for u in (users or []) if isinstance(u, str)]


def _employees_by_user(users) -> dict[str, str]:  # @dokos
	users = list({u for u in users if u})
	if not users:
		return {}
	emp = frappe.qb.DocType("Employee")
	rows = (
		frappe.qb.from_(emp)
		.select(emp.name, emp.user_id)
		.where(emp.user_id.isin(users) & (emp.status == "Active"))
	).run(as_dict=True)
	return {r.user_id: r.name for r in rows}


def _overlaps(start, end, range_start, range_end) -> bool:  # @dokos
	"""Missing bounds are open-ended (a task without dates is always shown)."""
	start = getdate(start) if start else None
	end = getdate(end) if end else None
	return (start is None or start <= range_end) and (end is None or end >= range_start)


@frappe.whitelist()
def get_plan(
	start: str, end: str, filters: str | list | dict | None = None, employees: str | list | None = None
) -> dict:  # @dokos
	"""Data of the Plan mode for the projects matching the Project list ``filters``.

	``employees`` are extra members of the Team section (added by the planner, readable
	Employees only). Returns ``{projects, events, team, capacity, load, activity_types}`` —
	see the docstring of each part below; every date is an ISO string."""
	start, end = getdate(start), getdate(end)
	if start > end:
		frappe.throw(_("The end date must be after the start date"))

	projects = frappe.get_list(
		"Project",
		filters=_parse(filters, {}),
		fields=[
			"name",
			"project_name",
			"status",
			"customer",
			"project_type",
			"expected_start_date",
			"expected_end_date",
			"percent_complete",
		],
		order_by="expected_start_date asc, modified desc",
		limit=PLAN_PROJECT_LIMIT,
	)
	# @dokos: grouped by project type (alphabetical, types are user-defined), untyped last
	projects.sort(key=lambda p: (not p.project_type, (p.project_type or "").lower()))
	project_names = [p.name for p in projects]

	activity_types = frappe.get_list(
		"Activity Type", filters={"disabled": 0}, fields=["name", "color"], order_by="name asc"
	)
	colors = {a.name: a.color for a in activity_types}

	assignments, assignees = [], {}
	tasks = []
	if project_names:
		assignments = frappe.get_list(
			"Task Assignment",
			filters=[
				["project", "in", project_names],
				["start_date", "<=", end],
				["end_date", ">=", start],
			],
			fields=["name", "project", "task", "activity_type", "duration", "start_date", "end_date"],
			limit=0,
		)
		if assignments:
			# The parent Task Assignments were read with permissions above; their child rows
			# carry no permission of their own.
			for row in frappe.get_all(
				"Task Assignment Row",
				filters={
					"parent": ["in", [a.name for a in assignments]],
					"parenttype": "Task Assignment",
					"parentfield": "assigned_to",
				},
				fields=["parent", "employee"],
				order_by="idx asc",
			):
				assignees.setdefault(row.parent, []).append(row.employee)

		tasks = frappe.get_list(
			"Task",
			filters=[
				["project", "in", project_names],
				["status", "not in", ["Cancelled", "Template"]],
				["is_template", "=", 0],
			],
			fields=[
				"name",
				"subject",
				"project",
				"status",
				"exp_start_date",
				"exp_end_date",
				"expected_time",
				"progress",
				"_assign",
				"parent_task",
				"is_group",
			],
			order_by="exp_start_date asc, creation asc",
			limit=PLAN_TASK_LIMIT,
		)

	# Events: one chip per employee and day of each assignment, within [start, end]
	events = []
	project_employees = {name: [] for name in project_names}
	allocated_minutes = dict.fromkeys(project_names, 0)
	for ta in assignments:
		minutes = round(flt(ta.duration) / 60)
		days = date_range(max(getdate(ta.start_date), start), min(getdate(ta.end_date), end))
		for employee in assignees.get(ta.name, []):
			if employee not in project_employees[ta.project]:
				project_employees[ta.project].append(employee)
			for day in days:
				iso = day.isoformat()
				events.append(
					{
						"id": f"{ta.name}:{employee}:{iso}",
						"project": ta.project,
						"employee": employee,
						"date": iso,
						"minutes": minutes,
						"activity_type": ta.activity_type,
						"activity_color": colors.get(ta.activity_type),
						"task": ta.task,
						"task_assignment": ta.name,
						# @dokos: the whole assignment, for the chip actions (remove a day, delete)
						"assignment_start": getdate(ta.start_date).isoformat(),
						"assignment_end": getdate(ta.end_date).isoformat(),
						"assignees": assignees.get(ta.name, []),
					}
				)
				allocated_minutes[ta.project] += minutes

	# @dokos: employees planned on a task through a Task Assignment are its assignees too
	planned_on_task = {}
	for ta in assignments:
		if ta.task:
			planned_on_task.setdefault(ta.task, []).extend(assignees.get(ta.name, []))

	# Tasks: planned budget on every task, rows for open tasks and tasks overlapping the range
	employee_of_user = _employees_by_user(u for t in tasks for u in _assign_users(t._assign))
	planned_hours = dict.fromkeys(project_names, 0.0)
	tasks_by_project = {name: [] for name in project_names}
	# @dokos: a parent's expected time sums its subtasks; only leaves count in the budget.
	# A parent is shown whenever one of its subtasks is, so the tree is never broken.
	task_by_name = {t.name: t for t in tasks}
	parents = {t.parent_task for t in tasks if t.parent_task}
	shown = set()
	for t in tasks:
		# @dokos: an open task is listed whatever its dates, a completed one only in its range
		if t.status == "Completed" and not _overlaps(t.exp_start_date, t.exp_end_date, start, end):
			continue
		node = t
		while node and node.name not in shown:
			shown.add(node.name)
			node = task_by_name.get(node.parent_task)
	for t in tasks:
		if t.name not in parents:
			planned_hours[t.project] += flt(t.expected_time)
		if t.name not in shown:
			continue
		users = _assign_users(t._assign)
		task_employees = [employee_of_user[u] for u in users if u in employee_of_user]
		task_employees = list(dict.fromkeys(task_employees + planned_on_task.get(t.name, [])))
		for employee in task_employees:
			if employee not in project_employees[t.project]:
				project_employees[t.project].append(employee)
		tasks_by_project[t.project].append(
			{
				"name": t.name,
				"subject": t.subject,
				"project": t.project,
				"status": t.status,
				"exp_start_date": t.exp_start_date and str(t.exp_start_date),
				"exp_end_date": t.exp_end_date and str(t.exp_end_date),
				"expected_time": flt(t.expected_time),
				"progress": flt(t.progress),
				"parent_task": t.parent_task,
				"is_group": cint(t.is_group),
				"assigned_users": users,
				"assigned_employees": task_employees,
			}
		)

	all_employees = list(dict.fromkeys(e for emps in project_employees.values() for e in emps))
	extra_employees = [e for e in _clean_employees(employees) if e not in all_employees]
	if extra_employees:
		# @dokos: extra Team members must be readable by the planner (picked from a Link field)
		readable = set(
			frappe.get_list("Employee", filters={"name": ["in", extra_employees]}, pluck="name", limit=0)
		)
		all_employees += [e for e in extra_employees if e in readable]
	employee_info = {}
	if all_employees:
		# Only employees already visible through a readable assignment/task are exposed,
		# and only their display fields: planners do not need Employee read permission.
		for e in frappe.get_all(
			"Employee",
			filters={"name": ["in", all_employees]},
			fields=["name", "employee_name", "image", "user_id"],
		):
			employee_info[e.name] = e

	def _employee(emp):
		info = employee_info.get(emp) or {}
		return {
			"employee": emp,
			"employee_name": info.get("employee_name") or emp,
			"image": info.get("image"),
			"user_id": info.get("user_id"),
		}

	health = _plan_health(projects)
	logged = _logged_minutes(project_names, start, min(end, getdate()))
	result_projects = []
	for p in projects:
		result_projects.append(
			{
				"name": p.name,
				"project_name": p.project_name,
				"status": p.status,
				"customer": p.customer,
				"project_type": p.project_type,
				"expected_start_date": p.expected_start_date and str(p.expected_start_date),
				"expected_end_date": p.expected_end_date and str(p.expected_end_date),
				"percent_complete": flt(p.percent_complete),
				"planned_hours": flt(planned_hours[p.name], 2),
				"allocated_hours": flt(allocated_minutes[p.name] / 60, 2),
				"employees": [_employee(e) for e in project_employees[p.name]],
				"tasks": tasks_by_project[p.name],
				"logged": logged.get(p.name, {}),
				**health.get(p.name, {}),
			}
		)

	team = sorted((_employee(e) for e in all_employees), key=lambda e: (e["employee_name"] or "").lower())

	return {
		"start": start.isoformat(),
		"end": end.isoformat(),
		"projects": result_projects,
		"events": events,
		"team": team,
		"capacity": get_capacity(all_employees, start, end),
		"load": get_load(all_employees, start, end),
		"activity_types": [{"name": a.name, "color": a.color} for a in activity_types],
	}


# ---------------------------------------------------------------------------------------
# Quick task entry
# ---------------------------------------------------------------------------------------

_ACTIVITY_RE = re.compile(r"(?<!\S)#(?:\"([^\"]+)\"|'([^']+)'|(\S+))")  # @dokos
_EMPLOYEE_RE = re.compile(r"(?<!\S)@(\S+)")  # @dokos
_DATE = r"(\d{1,2})/(\d{1,2})(?:/(\d{2}|\d{4}))?"  # @dokos
_DATE_RANGE_RE = re.compile(rf"(?<!\S){_DATE}(?:\s*(?:→|->|-)\s*{_DATE})?(?!\S)")  # @dokos
_HOURS_RE = re.compile(r"(?<!\S)(\d+(?:[.,]\d+)?)h(\d{1,2})?(?!\S)", re.IGNORECASE)  # @dokos
_MINUTES_RE = re.compile(r"(?<!\S)(\d+)(?:m|min)(?!\S)", re.IGNORECASE)  # @dokos


def _resolve_activity_type(token: str) -> str | None:  # @dokos
	names = frappe.get_all("Activity Type", filters={"disabled": 0}, pluck="name")
	by_lower = {n.lower(): n for n in names}
	candidates = [token, re.sub(r"[-_]+", " ", token)]
	for candidate in candidates:
		if match := by_lower.get(candidate.strip().lower()):
			return match
	return None


def _resolve_employee(token: str) -> tuple[str | None, list[str]]:  # @dokos
	"""Employee by id (exact), else by employee name prefix (case-insensitive).
	Returns ``(employee, candidates)``; ``employee`` is None when unknown or ambiguous."""
	if frappe.db.exists("Employee", token):
		return frappe.db.get_value("Employee", token, "name"), []

	emp = frappe.qb.DocType("Employee")
	prefix = token.lower().replace("_", " ").replace("%", "")
	rows = (
		frappe.qb.from_(emp)
		.select(emp.name, emp.employee_name)
		.where((emp.status == "Active") & emp.employee_name.like(f"{prefix}%"))
		.limit(10)
	).run(as_dict=True)
	# LIKE is case-insensitive on MariaDB but not on Postgres: filter again in Python
	matches = [r.name for r in rows if (r.employee_name or "").lower().startswith(prefix)]
	if len(matches) == 1:
		return matches[0], []
	return None, matches


def _make_date(day: str, month: str, year: str | None, today: datetime.date) -> datetime.date:  # @dokos
	if year:
		y = cint(year)
		y = y + 2000 if y < 100 else y
		return datetime.date(y, cint(month), cint(day))
	value = datetime.date(today.year, cint(month), cint(day))
	# A year-less date more than ~6 months in the past means next year (planning ahead)
	if value < add_days(today, -183):
		value = datetime.date(today.year + 1, cint(month), cint(day))
	return value


def parse_quick_task(text: str, project: str | None = None) -> dict:  # @dokos
	"""Parse ``Subject words @Name #Activity 12h 22/09→25/09`` into Task values.

	- ``@token``: Employee id, or unique active employee whose name starts with the token;
	- ``#token`` / ``#"Multi word"``: Activity Type (case-insensitive; ``-``/``_`` = space);
	- ``12h`` / ``1h30`` / ``1.5h`` / ``90m``: expected time (hours);
	- ``dd/mm[/yy[yy]]`` optionally followed by ``→``, ``->`` or ``-`` and a second date:
	  expected dates. A year-less date defaults to the current year, or next year when it
	  would be more than ~6 months in the past; a year-less end date before its start date
	  rolls over to the next year.
	The remaining words are the subject. ``project`` is accepted for future scoping.
	"""
	text = text or ""
	result = {
		"subject": "",
		"project": project,
		"employee": None,
		"employee_unresolved": None,
		"employee_candidates": [],
		"activity_type": None,
		"activity_type_unresolved": None,
		"expected_time": None,
		"exp_start_date": None,
		"exp_end_date": None,
	}

	if m := _ACTIVITY_RE.search(text):
		token = m.group(1) or m.group(2) or m.group(3)
		result["activity_type"] = _resolve_activity_type(token)
		if not result["activity_type"]:
			result["activity_type_unresolved"] = token
		text = text[: m.start()] + " " + text[m.end() :]

	if m := _EMPLOYEE_RE.search(text):
		token = m.group(1)
		employee, candidates = _resolve_employee(token)
		result["employee"] = employee
		if not employee:
			result["employee_unresolved"] = token
			result["employee_candidates"] = candidates
		text = text[: m.start()] + " " + text[m.end() :]

	if m := _DATE_RANGE_RE.search(text):
		today = getdate()
		try:
			start = _make_date(m.group(1), m.group(2), m.group(3), today)
			end = start
			if m.group(4) and m.group(6):
				end = _make_date(m.group(4), m.group(5), m.group(6), today)
			elif m.group(4):
				end = datetime.date(start.year, cint(m.group(5)), cint(m.group(4)))
				if end < start:
					end = end.replace(year=start.year + 1)
		except ValueError:
			start = end = None
		if start:
			result["exp_start_date"] = start.isoformat()
			result["exp_end_date"] = max(start, end).isoformat()
			text = text[: m.start()] + " " + text[m.end() :]

	if m := _HOURS_RE.search(text):
		hours = flt(m.group(1).replace(",", ".")) + cint(m.group(2)) / 60
		result["expected_time"] = flt(hours, 4)
		text = text[: m.start()] + " " + text[m.end() :]
	elif m := _MINUTES_RE.search(text):
		result["expected_time"] = flt(cint(m.group(1)) / 60, 4)
		text = text[: m.start()] + " " + text[m.end() :]

	result["subject"] = " ".join(text.split())
	return result


def _session_employee() -> str | None:  # @dokos
	return frappe.db.get_value("Employee", {"user_id": frappe.session.user, "status": "Active"}, "name")


def _assign_task_to_employee(task: str, employee: str | None) -> bool:  # @dokos
	"""Create the ToDo assignment of ``task`` for the employee's user, if any."""
	if not employee:
		return False
	user = frappe.db.get_value("Employee", employee, "user_id")
	if not user:
		return False
	from frappe.desk.form.assign_to import add as add_assignment

	add_assignment({"assign_to": [user], "doctype": "Task", "name": task})
	return True


@frappe.whitelist()
def assign_task_to_employees(task: str, employees: str | list) -> dict:  # @dokos
	"""ToDo-assign ``task`` to the users of ``employees`` (Plan mode "Add to the task's
	Assigned To"). Users already assigned are skipped. Returns ``{assigned, without_user}``:
	the users added and the employees that have no user."""
	frappe.has_permission("Task", "write", task, throw=True)
	employees = _clean_employees(employees)
	already = set(_assign_users(frappe.db.get_value("Task", task, "_assign")))
	assigned, without_user = [], []
	for employee in employees:
		user = frappe.db.get_value("Employee", employee, "user_id")
		if not user:
			without_user.append(employee)
		elif user not in already and _assign_task_to_employee(task, employee):
			already.add(user)
			assigned.append(user)
	return {"assigned": assigned, "without_user": without_user}


def _working_stretches(employee: str, start, end) -> list[tuple[datetime.date, datetime.date]]:  # @dokos
	"""Contiguous runs of days of [start, end] where ``employee`` has a capacity > 0
	(contract, holidays and leaves applied, see ``capacity.get_capacity``)."""
	per_day = get_capacity([employee], start, end).get(employee, {})
	stretches = []
	for day in date_range(start, end):
		if not per_day.get(day.isoformat()):
			continue
		if stretches and stretches[-1][1] == day - datetime.timedelta(days=1):
			stretches[-1] = (stretches[-1][0], day)
		else:
			stretches.append((day, day))
	return stretches


def _make_task_assignment(project, task, activity_type, employee, start, end, duration) -> str:  # @dokos
	ta = frappe.get_doc(
		{
			"doctype": "Task Assignment",
			"project": project,
			"task": task,
			"activity_type": activity_type,
			"assigned_by": _session_employee(),
			"assigned_to": [{"employee": employee}],
			"start_date": getdate(start),
			"end_date": getdate(end),
			"duration": duration,
		}
	).insert()
	return ta.name


def _plan_assignments(
	project,
	task,
	activity_type,
	employee,
	start,
	end,
	*,
	total_hours: float | None = None,
	daily_seconds: int | None = None,
	warnings: list | None = None,
) -> list[str]:  # @dokos
	"""Create the Task Assignments of ``employee`` over [start, end], skipping the days
	without capacity (weekends, holidays, leaves): one assignment per contiguous working
	stretch, since an assignment applies its duration to every day it covers.

	The daily duration is either ``daily_seconds`` or ``total_hours`` spread over the
	working days (rounded to minutes). Without any working day in the range, the whole
	range is used and a warning is appended to ``warnings``."""
	start, end = getdate(start), getdate(end or start)
	if end < start:
		start, end = end, start
	stretches = _working_stretches(employee, start, end)
	no_working_day = not stretches
	if no_working_day:
		stretches = [(start, end)]

	if daily_seconds is None:
		days = sum((last - first).days + 1 for first, last in stretches)
		daily_seconds = 60 * round(flt(total_hours) * 60 / days) if flt(total_hours) > 0 else 0
	if daily_seconds <= 0:
		return []

	if no_working_day and warnings is not None:
		warnings.append(
			_("{0} has no working day between {1} and {2}: the assignment covers the whole period").format(
				frappe.bold(frappe.db.get_value("Employee", employee, "employee_name") or employee),
				frappe.format(start, "Date"),
				frappe.format(end, "Date"),
			)
		)

	return [
		_make_task_assignment(project, task, activity_type, employee, first, last, daily_seconds)
		for first, last in stretches
	]


@frappe.whitelist()
def create_task_quick(project: str, text: str) -> dict:  # @dokos
	"""Create a Task from a one-line entry (see ``parse_quick_task``), assign it to the
	parsed employee and, with dates and a duration, create the Task Assignments (one per
	working stretch of the employee, see ``_plan_assignments``).

	Returns ``{"task", "task_assignment" (first one), "task_assignments", "parsed", "warnings"}``."""
	frappe.has_permission("Task", "create", throw=True)
	frappe.has_permission("Project", "read", doc=project, throw=True)

	parsed = parse_quick_task(text, project)
	if not parsed["subject"]:
		frappe.throw(_("Please enter a subject for the task"))

	warnings = []
	if parsed["employee_unresolved"]:
		if parsed["employee_candidates"]:
			warnings.append(
				_("Several employees match {0}: {1}").format(
					frappe.bold(parsed["employee_unresolved"]), ", ".join(parsed["employee_candidates"])
				)
			)
		else:
			warnings.append(_("No employee matches {0}").format(frappe.bold(parsed["employee_unresolved"])))
	if parsed["activity_type_unresolved"]:
		warnings.append(
			_("No activity type matches {0}").format(frappe.bold(parsed["activity_type_unresolved"]))
		)

	task = frappe.get_doc(
		{
			"doctype": "Task",
			"subject": parsed["subject"],
			"project": project,
			"expected_time": parsed["expected_time"] or 0,
			"exp_start_date": parsed["exp_start_date"] and get_datetime(parsed["exp_start_date"]),
			"exp_end_date": parsed["exp_end_date"] and get_datetime(parsed["exp_end_date"]),
		}
	).insert()

	employee = parsed["employee"]
	if employee and not _assign_task_to_employee(task.name, employee):
		warnings.append(_("Employee {0} has no user: the task was not assigned").format(employee))

	task_assignments = []
	if employee and parsed["exp_start_date"]:
		task_assignments = _plan_assignments(
			project,
			task.name,
			parsed["activity_type"],
			employee,
			parsed["exp_start_date"],
			parsed["exp_end_date"],
			total_hours=parsed["expected_time"],
			warnings=warnings,
		)
		if not task_assignments:
			warnings.append(_("No duration given: no assignment was planned"))

	return {
		"task": task.name,
		"task_assignment": task_assignments[0] if task_assignments else None,
		"task_assignments": task_assignments,
		"parsed": parsed,
		"warnings": warnings,
	}


# ---------------------------------------------------------------------------------------
# Plan mode: contextual actions on the assignments
# ---------------------------------------------------------------------------------------

# @dokos: what `delete_task_assignment` returns and `restore_task_assignment` takes back
RESTORED_FIELDS = (
	"project",
	"task",
	"activity_type",
	"duration",
	"assigned_by",
	"start_date",
	"start_time",
	"end_date",
	"end_time",
)


def _task_and_subtasks(task: str) -> list[str]:  # @dokos
	"""``task`` and every task under it (``parent_task`` tree)."""
	names, level = [task], [task]
	while level:
		level = [
			t
			for t in frappe.get_all("Task", filters={"parent_task": ["in", level]}, pluck="name")
			if t not in names
		]
		names += level
	return names


def _assignments_of(tasks: list[str], employee: str) -> list[str]:  # @dokos
	"""Task Assignments of ``tasks`` where ``employee`` is one of the assignees, oldest first."""
	parents = frappe.get_all(
		"Task Assignment Row",
		filters={"parenttype": "Task Assignment", "parentfield": "assigned_to", "employee": employee},
		pluck="parent",
	)
	if not parents:
		return []
	return frappe.get_all(
		"Task Assignment",
		filters={"name": ["in", parents], "task": ["in", tasks]},
		pluck="name",
		order_by="start_date asc",
	)


def _set_assignees(ta, employees: list[str]) -> None:  # @dokos
	ta.set("assigned_to", [{"employee": e} for e in dict.fromkeys(employees)])


@frappe.whitelist()
def remove_assignment_days(
	task_assignment: str, employee: str, start_date: str, end_date: str | None = None
) -> dict:  # @dokos
	"""Take ``employee`` off ``task_assignment`` from ``start_date`` to ``end_date`` (one day
	by default). The days before and after are kept and the other assignees keep the removed
	days, so the assignment is cut in up to three Task Assignments.

	Returns ``{deleted, task_assignments}``: whether nothing is left, and the names kept."""
	ta = frappe.get_doc("Task Assignment", task_assignment)
	ta.check_permission("write")
	employees = [row.employee for row in ta.assigned_to]
	if employee not in employees:
		frappe.throw(_("{0} is not assigned to {1}").format(employee, task_assignment))

	first, last = getdate(ta.start_date), getdate(ta.end_date)
	start = max(getdate(start_date), first)
	end = min(getdate(end_date or start_date), last)
	if start > end:
		return {"deleted": False, "task_assignments": [ta.name]}

	others = [e for e in employees if e != employee]
	pieces = []
	if start > first:
		pieces.append((first, add_days(start, -1), employees))
	if others:
		pieces.append((start, end, others))
	if end < last:
		pieces.append((add_days(end, 1), last, employees))
	if not pieces:
		frappe.delete_doc("Task Assignment", ta.name)
		return {"deleted": True, "task_assignments": []}

	names = []
	for index, (piece_start, piece_end, piece_employees) in enumerate(pieces):
		doc = ta if index == 0 else frappe.copy_doc(ta)
		doc.start_date, doc.end_date = getdate(piece_start), getdate(piece_end)
		_set_assignees(doc, piece_employees)
		doc.save() if index == 0 else doc.insert()
		names.append(doc.name)
	return {"deleted": False, "task_assignments": names}


@frappe.whitelist()
def delete_task_assignment(task_assignment: str) -> dict:  # @dokos
	"""Delete ``task_assignment``. Returns its values, which ``restore_task_assignment``
	takes back to undo the deletion."""
	ta = frappe.get_doc("Task Assignment", task_assignment)
	ta.check_permission("delete")
	values = {field: ta.get(field) for field in RESTORED_FIELDS}
	values["assigned_to"] = [row.employee for row in ta.assigned_to]
	frappe.delete_doc("Task Assignment", ta.name)
	return values


@frappe.whitelist()
def restore_task_assignment(values: str | dict) -> str:  # @dokos
	"""Create again a Task Assignment deleted by ``delete_task_assignment`` (undo)."""
	values = _parse(values, {})
	ta = frappe.get_doc(
		{"doctype": "Task Assignment", **{field: values.get(field) for field in RESTORED_FIELDS}}
	)
	_set_assignees(ta, [e for e in values.get("assigned_to") or [] if e])
	ta.insert()
	return ta.name


def _unassign_task_user(tasks: list[str], employee: str) -> list[str]:  # @dokos
	"""Close the ToDo assignments of the employee's user on ``tasks``; returns the tasks
	that had one."""
	user = frappe.db.get_value("Employee", employee, "user_id")
	if not user:
		return []
	from frappe.desk.form.assign_to import remove

	unassigned = []
	for task in tasks:
		if user in _assign_users(frappe.db.get_value("Task", task, "_assign")):
			remove("Task", task, user)
			unassigned.append(task)
	return unassigned


@frappe.whitelist()
def remove_employee_from_task(task: str, employee: str) -> dict:  # @dokos
	"""Take ``employee`` off ``task`` and its subtasks: off every Task Assignment (deleted
	when nobody is left on it) and off the ToDo assignment of the tasks.

	Returns ``{updated, deleted}``: the number of Task Assignments changed and deleted."""
	frappe.has_permission("Task", "write", task, throw=True)
	tasks = _task_and_subtasks(task)
	counts = {"updated": 0, "deleted": 0}
	for name in _assignments_of(tasks, employee):
		ta = frappe.get_doc("Task Assignment", name)
		others = [row.employee for row in ta.assigned_to if row.employee != employee]
		if others:
			_set_assignees(ta, others)
			ta.save()
			counts["updated"] += 1
		else:
			frappe.delete_doc("Task Assignment", name)
			counts["deleted"] += 1
	_unassign_task_user(tasks, employee)
	return counts


@frappe.whitelist()
def replace_employee_on_task(task: str, employee: str, new_employee: str) -> dict:  # @dokos
	"""Give the work of ``employee`` on ``task`` and its subtasks to ``new_employee``: in
	every Task Assignment, and in the ToDo assignment of the tasks.

	Returns ``{updated}``: the number of Task Assignments changed."""
	frappe.has_permission("Task", "write", task, throw=True)
	if employee == new_employee:
		return {"updated": 0}
	tasks = _task_and_subtasks(task)
	names = _assignments_of(tasks, employee)
	for name in names:
		ta = frappe.get_doc("Task Assignment", name)
		_set_assignees(
			ta, [new_employee if row.employee == employee else row.employee for row in ta.assigned_to]
		)
		ta.save()
	for name in _unassign_task_user(tasks, employee):
		new_user = frappe.db.get_value("Employee", new_employee, "user_id")
		if new_user and new_user not in _assign_users(frappe.db.get_value("Task", name, "_assign")):
			_assign_task_to_employee(name, new_employee)
	return {"updated": len(names)}


@frappe.whitelist()
def set_task_dates_from_assignments(task: str) -> dict:  # @dokos
	"""Set the expected dates of ``task`` to the first and last day of the Task Assignments
	of the task and its subtasks. Returns ``{exp_start_date, exp_end_date}``."""
	doc = frappe.get_doc("Task", task)
	doc.check_permission("write")
	from frappe.query_builder.functions import Max, Min

	ta = frappe.qb.DocType("Task Assignment")
	first, last = (
		frappe.qb.from_(ta)
		.select(Min(ta.start_date), Max(ta.end_date))
		.where(ta.task.isin(_task_and_subtasks(task)))
		.run()[0]
	)
	if not first:
		frappe.throw(_("{0} has no Task Assignment").format(task))
	doc.exp_start_date, doc.exp_end_date = getdate(first), getdate(last)
	doc.save()
	return {"exp_start_date": str(doc.exp_start_date), "exp_end_date": str(doc.exp_end_date)}


# ---------------------------------------------------------------------------------------
# Project quick entry with team and tasks
# ---------------------------------------------------------------------------------------


@frappe.whitelist()
def create_project_with_plan(
	project: str | dict, team: str | list | None = None, tasks: str | list | None = None
) -> dict:  # @dokos
	"""Create a Project, its Tasks and one Task Assignment per team member, all in the
	request transaction (any error rolls everything back).

	- ``project``: {project_name, customer?, project_template?, expected_start_date?,
	  expected_end_date?, company?}
	- ``team``: [{employee, activity_type?, duration? (seconds per day) | hours? (per day)}]
	  — requires the project expected dates;
	- ``tasks``: [{subject, assigned_to? (employee), activity_type?, expected_time?,
	  exp_start_date?, exp_end_date?}]; with an employee, dates and expected time a Task
	  Assignment is created for the task too.

	Task Assignments only cover the working days of each employee (one per contiguous
	working stretch, see ``_plan_assignments``).

	Returns ``{"project", "tasks": [names], "task_assignments": [names], "warnings"}``."""
	frappe.has_permission("Project", "create", throw=True)
	values = frappe._dict(_parse(project, {}))
	team = [frappe._dict(r) for r in _parse(team, []) if r and r.get("employee")]
	tasks = [frappe._dict(r) for r in _parse(tasks, []) if r and r.get("subject")]
	if tasks:
		frappe.has_permission("Task", "create", throw=True)
	if team:
		frappe.has_permission("Task Assignment", "create", throw=True)
		if not (values.expected_start_date and values.expected_end_date):
			frappe.throw(_("Please set the expected start and end dates of the project to plan its team"))

	project_doc = frappe.get_doc(
		{
			"doctype": "Project",
			"project_name": values.project_name,
			"customer": values.customer,
			"project_template": values.project_template,
			"expected_start_date": values.expected_start_date,
			"expected_end_date": values.expected_end_date,
			"company": values.company or frappe.defaults.get_user_default("Company"),
		}
	).insert()

	task_names, assignment_names, warnings = [], [], []
	for row in tasks:
		task = frappe.get_doc(
			{
				"doctype": "Task",
				"subject": row.subject,
				"project": project_doc.name,
				"expected_time": flt(row.expected_time),
				"exp_start_date": row.exp_start_date and get_datetime(row.exp_start_date),
				"exp_end_date": row.exp_end_date and get_datetime(row.exp_end_date),
			}
		).insert()
		task_names.append(task.name)
		_assign_task_to_employee(task.name, row.assigned_to)
		if row.assigned_to and row.exp_start_date and flt(row.expected_time):
			assignment_names += _plan_assignments(
				project_doc.name,
				task.name,
				row.activity_type,
				row.assigned_to,
				row.exp_start_date,
				row.exp_end_date or row.exp_start_date,
				total_hours=row.expected_time,
				warnings=warnings,
			)

	for row in team:
		duration = cint(row.duration) or round(flt(row.hours) * 3600)
		if duration <= 0:
			frappe.throw(_("Please set a daily duration for {0}").format(frappe.bold(row.employee)))
		assignment_names += _plan_assignments(
			project_doc.name,
			None,
			row.activity_type,
			row.employee,
			values.expected_start_date,
			values.expected_end_date,
			daily_seconds=duration,
			warnings=warnings,
		)

	return {
		"project": project_doc.name,
		"tasks": task_names,
		"task_assignments": assignment_names,
		"warnings": warnings,
	}


# ---------------------------------------------------------------------------------------
# Portfolio mode
# ---------------------------------------------------------------------------------------


def _logged_minutes(projects: list[str], start, end) -> dict[str, dict[str, int]]:  # @dokos
	"""Minutes logged per project and day (``{project: {date: minutes}}``) on draft and
	submitted timesheets, from ``start`` to ``end``. Daily totals of readable projects only:
	the Plan shows them on the project row, like the health shows the hours."""
	if not projects or start > end:
		return {}
	detail, timesheet = frappe.qb.DocType("Timesheet Detail"), frappe.qb.DocType("Timesheet")
	day = CalendarDate(detail.from_time)
	rows = (
		frappe.qb.from_(detail)
		.join(timesheet)
		.on(timesheet.name == detail.parent)
		.select(detail.project, day.as_("day"), Sum(detail.hours).as_("hours"))
		.where(detail.parenttype == "Timesheet")
		.where(timesheet.docstatus < 2)
		.where(detail.project.isin(projects))
		.where(day.between(start, end))
		.groupby(detail.project, day)
	).run(as_dict=True)
	result = {}
	for row in rows:
		result.setdefault(row.project, {})[str(row.day)] = round(flt(row.hours) * 60)
	return result


def _plan_health(projects: list) -> dict[str, dict]:  # @dokos
	"""Health of the week of the open projects of the Plan: ``health``, the first reason
	(``health_reason``) and ``overridden``. Other statuses keep their status pill."""
	from erpnext.projects.doctype.project_status_update.project_status_update import get_projects_status

	names = [p.name for p in projects if p.status == "Open"]
	if not names:
		return {}
	result = {}
	for name, status in get_projects_status(names).items():
		reason = status["note"] if status["overridden"] and status["note"] else None
		reason = reason or next((r["message"] for r in status["reasons"]), None)
		result[name] = {
			"health": status["health"],
			"health_reason": reason,
			"overridden": status["overridden"],
		}
	return result


@frappe.whitelist()
def get_portfolio(filters: str | list | dict | None = None, date: str | None = None) -> dict:  # @dokos
	"""Projects matching the Project list ``filters`` with their health of the week (see
	``project_status_update.get_projects_status``). Returns ``{"projects": [...]}``."""
	from erpnext.projects.doctype.project_status_update.project_status_update import get_projects_status

	projects = frappe.get_list(
		"Project",
		filters=_parse(filters, {}),
		fields=["name", "project_name", "project_type", "customer", "status", "expected_end_date"],
		order_by="modified desc",
		limit=PLAN_PROJECT_LIMIT,
	)
	status = get_projects_status([p.name for p in projects], date)
	return {"projects": [{**p, **status[p.name]} for p in projects if p.name in status]}


# ---------------------------------------------------------------------------------------
# Log Time weekly grid
# ---------------------------------------------------------------------------------------


def _week_employee(employee: str | None) -> str:  # @dokos
	if employee:
		if not frappe.db.exists("Employee", employee):
			frappe.throw(_("Employee {0} not found").format(employee), frappe.DoesNotExistError)
		return employee
	if own := _session_employee():
		return own
	frappe.throw(_("No active employee is linked to your user"))


def _check_week_access(employee: str, ptype: str = "read") -> None:  # @dokos
	"""Own week: always allowed (with the doctype-level Timesheet permission). Another
	employee's week: only for the roles in ``WEEK_MANAGER_ROLES`` — Timesheet user
	permissions alone would not stop a plain Employee from reading a colleague's logs
	through this aggregated endpoint."""
	frappe.has_permission("Timesheet", ptype, throw=True)
	if frappe.db.get_value("Employee", employee, "user_id") == frappe.session.user:
		return
	if not WEEK_MANAGER_ROLES.intersection(frappe.get_roles()):
		frappe.throw(
			_("You are not allowed to access the timesheets of employee {0}").format(employee),
			frappe.PermissionError,
		)


def _row_key(project, task, activity_type) -> str:  # @dokos
	return KEY_SEPARATOR.join([project or "", task or "", activity_type or ""])


def _week_logs(employee: str, first: datetime.date, last: datetime.date, key=None):  # @dokos
	"""Timesheet Details of the employee's non-cancelled Timesheets starting between
	``first`` and ``last`` (inclusive), optionally restricted to one row key
	(project, task, activity_type)."""
	ts = frappe.qb.DocType("Timesheet")
	td = frappe.qb.DocType("Timesheet Detail")
	query = (
		frappe.qb.from_(ts)
		.join(td)
		.on((td.parent == ts.name) & (td.parenttype == "Timesheet") & (td.parentfield == "time_logs"))
		.select(
			ts.name.as_("timesheet"),
			ts.docstatus,
			ts.status,
			td.name,
			td.project,
			td.task,
			td.activity_type,
			td.hours,
			td.from_time,
			td.to_time,
		)
		.where(
			(ts.employee == employee)
			& (ts.docstatus < 2)
			& (td.from_time >= get_datetime(first))
			& (td.from_time < get_datetime(add_days(last, 1)))
		)
		.orderby(td.from_time)
	)
	if key is not None:
		project, task, activity_type = key
		query = query.where(
			(IfNull(td.project, "") == (project or ""))
			& (IfNull(td.task, "") == (task or ""))
			& (IfNull(td.activity_type, "") == (activity_type or ""))
		)
	return query.run(as_dict=True)


def _week_bounds(week_start: str) -> tuple[datetime.date, datetime.date]:  # @dokos
	start = get_first_day_of_week(week_start)
	return start, add_days(start, 6)


@frappe.whitelist()
def get_week(employee: str | None = None, week_start: str | None = None) -> dict:  # @dokos
	"""Weekly Log Time grid of an employee (defaults to the session user's employee).

	``week_start`` is normalized to the first day of its week (System Settings). Each row is
	a (project, task, activity_type) key with ``planned`` minutes (Task Assignments) and
	``logged`` minutes (Timesheet Details), one value per day."""
	employee = _week_employee(employee)
	_check_week_access(employee, "read")
	start, end = _week_bounds(week_start or getdate())
	days = [d.isoformat() for d in date_range(start, end)]
	index = {d: i for i, d in enumerate(days)}

	rows = {}

	def _row(project, task, activity_type):
		key = _row_key(project, task, activity_type)
		if key not in rows:
			rows[key] = {
				"key": key,
				"project": project or None,
				"task": task or None,
				"activity_type": activity_type or None,
				"planned": [0] * 7,
				"logged": [0] * 7,
				"details": [[] for _ in range(7)],
				"docstatus": [None] * 7,
			}
		return rows[key]

	# Planned: the employee's Task Assignments (access checked above for this employee)
	ta = frappe.qb.DocType("Task Assignment")
	tar = frappe.qb.DocType("Task Assignment Row")
	for a in (
		frappe.qb.from_(ta)
		.join(tar)
		.on((tar.parent == ta.name) & (tar.parenttype == "Task Assignment"))
		.select(ta.project, ta.task, ta.activity_type, ta.duration, ta.start_date, ta.end_date)
		.where(
			(tar.parentfield == "assigned_to")
			& (tar.employee == employee)
			& (ta.start_date <= end)
			& (ta.end_date >= start)
		)
	).run(as_dict=True):
		row = _row(a.project, a.task, a.activity_type)
		for day in date_range(max(getdate(a.start_date), start), min(getdate(a.end_date), end)):
			row["planned"][index[day.isoformat()]] += round(flt(a.duration) / 60)

	# Logged: Timesheet Details of the week
	timesheets = {}
	for log in _week_logs(employee, start, end):
		row = _row(log.project, log.task, log.activity_type)
		i = index[getdate(log.from_time).isoformat()]
		row["logged"][i] += round(flt(log.hours) * 60)
		row["details"][i].append(log.name)
		row["docstatus"][i] = max(row["docstatus"][i] or 0, cint(log.docstatus))
		timesheets[log.timesheet] = {"name": log.timesheet, "docstatus": log.docstatus, "status": log.status}

	projects = {r["project"] for r in rows.values() if r["project"]}
	tasks = {r["task"] for r in rows.values() if r["task"]}
	project_names = (
		dict(
			frappe.get_all(
				"Project",
				filters={"name": ["in", list(projects)]},
				fields=["name", "project_name"],
				as_list=True,
			)
		)
		if projects
		else {}
	)
	task_subjects = (
		dict(
			frappe.get_all(
				"Task", filters={"name": ["in", list(tasks)]}, fields=["name", "subject"], as_list=True
			)
		)
		if tasks
		else {}
	)
	for r in rows.values():
		r["project_name"] = project_names.get(r["project"]) or r["project"]
		r["task_subject"] = task_subjects.get(r["task"]) or r["task"]

	docstatuses = {t["docstatus"] for t in timesheets.values()}
	if not docstatuses:
		status = "Empty"
	elif docstatuses == {0}:
		status = "Draft"
	elif docstatuses == {1}:
		status = "Submitted"
	else:
		status = "Mixed"

	capacity = get_capacity([employee], start, end).get(employee, {})
	# @dokos: share of each day on approved leave (empty without hrms). Assignments are not
	# re-planned when a leave is approved later, so the grid needs it to skip those days.
	leaves = _get_leaves([employee], start, end).get(employee, {})
	return {
		"employee": employee,
		"employee_name": frappe.db.get_value("Employee", employee, "employee_name"),
		"week_start": start.isoformat(),
		"days": days,
		"capacity": [capacity.get(d, 0) for d in days],
		"leave": [leaves.get(getdate(d), 0) for d in days],
		"rows": sorted(
			rows.values(),
			key=lambda r: (
				(r["project_name"] or "").lower(),
				(r["task_subject"] or "").lower(),
				r["activity_type"] or "",
			),
		),
		"timesheets": sorted(timesheets.values(), key=lambda t: t["name"]),
		"status": status,
	}


def _next_free_start(employee: str, day: datetime.date, exclude: set[str]) -> datetime.datetime:  # @dokos
	"""First start after every other log of the employee that day (09:00 at the earliest)."""
	start = datetime.datetime.combine(day, DAY_START)
	for log in _week_logs(employee, day, day):
		if log.name not in exclude and log.to_time:
			start = max(start, get_datetime(log.to_time))
	return start


def _is_free(employee: str, day, from_time, to_time, exclude: set[str]) -> bool:  # @dokos
	for log in _week_logs(employee, day, day):
		if log.name in exclude or not log.to_time:
			continue
		if from_time < get_datetime(log.to_time) and to_time > get_datetime(log.from_time):
			return False
	return True


def _delete_logs(names: list[str]) -> None:  # @dokos
	"""Remove time logs from their draft Timesheets. A sheet left empty is deleted: its
	owner may write it but the Employee role has no delete right, so the deletion of the
	(now empty) draft the user just emptied skips the permission check."""
	by_parent = {}
	for name in names:
		parent = frappe.db.get_value("Timesheet Detail", name, "parent")
		if parent:
			by_parent.setdefault(parent, set()).add(name)
	for parent, logs in by_parent.items():
		ts = frappe.get_doc("Timesheet", parent)
		ts.check_permission("write")
		if ts.docstatus != 0:
			frappe.throw(_("Timesheet {0} is submitted: cancel it to change its time logs").format(parent))
		for row in [r for r in ts.time_logs if r.name in logs]:
			ts.remove(row)
		if ts.time_logs:
			ts.save()
		else:
			ts.delete(ignore_permissions=True)


@frappe.whitelist()
def save_week(employee: str | None, week_start: str, cells: str | list) -> dict:  # @dokos
	"""Upsert the Log Time grid cells ``[{project, task, activity_type, date, minutes}]``.

	One Timesheet Detail per (key, date) in the employee's weekly draft Timesheet: 0 minutes
	deletes it, duplicates are merged into the first one. New logs are stacked after the
	day's other logs (from 09:00) to avoid ``OverlapError``. A cell whose log belongs to a
	submitted Timesheet is refused. ``activity_type`` may be empty: the Timesheet submit
	then asks for it. Returns ``get_week()`` of the saved week."""
	from erpnext.projects.doctype.timesheet.timesheet import add_time_log, update_time_log

	employee = _week_employee(employee)
	_check_week_access(employee, "write")
	start, end = _week_bounds(week_start)

	for cell in _parse(cells, []):
		cell = frappe._dict(cell)
		day = getdate(cell.date)
		if not (start <= day <= end):
			frappe.throw(_("{0} is not in the week of {1}").format(cell.date, start))
		minutes = cint(cell.minutes)
		if minutes < 0:
			frappe.throw(_("Time spent cannot be negative"))

		key = (cell.project or "", cell.task or "", cell.activity_type or "")
		logs = _week_logs(employee, day, day, key=key)
		if submitted := [log for log in logs if log.docstatus == 1]:
			frappe.throw(
				_("Timesheet {0} is submitted: cancel it to change the time of {1}").format(
					submitted[0].timesheet, frappe.format(day, {"fieldtype": "Date"})
				)
			)

		hours = flt(minutes / 60, 6)
		if not minutes:
			if logs:
				_delete_logs([log.name for log in logs])
			continue

		if logs:
			first, extra = logs[0], [log.name for log in logs[1:]]
			if extra:
				_delete_logs(extra)
			from_time = get_datetime(first.from_time)
			to_time = add_to_date(from_time, hours=hours, as_datetime=True)
			if not _is_free(employee, day, from_time, to_time, {first.name}):
				from_time = _next_free_start(employee, day, {first.name})
				to_time = add_to_date(from_time, hours=hours, as_datetime=True)
			update_time_log(frappe._dict(name=first.name, hours=hours, from_time=from_time, to_time=to_time))
		else:
			from_time = _next_free_start(employee, day, set())
			add_time_log(
				frappe._dict(
					employee=employee,
					project=cell.project or None,
					task=cell.task or None,
					activity_type=cell.activity_type or None,
					hours=hours,
					from_time=from_time,
					to_time=add_to_date(from_time, hours=hours, as_datetime=True),
				)
			)

	return get_week(employee, start.isoformat())


@frappe.whitelist()
def set_week_activity_type(
	employee: str | None,
	week_start: str,
	project: str | None,
	task: str | None,
	activity_type: str | None,
	new_activity_type: str,
) -> dict:  # @dokos
	"""Give ``new_activity_type`` to the time logs of one Log Time grid row: the employee's
	Timesheet Details of the week with this (project, task, activity_type) key. A row with a
	log in a submitted Timesheet is refused. Returns ``get_week()`` of the saved week."""
	employee = _week_employee(employee)
	_check_week_access(employee, "write")
	if not frappe.db.exists("Activity Type", new_activity_type):
		frappe.throw(
			_("Activity Type {0} not found").format(frappe.bold(new_activity_type)), frappe.DoesNotExistError
		)
	start, end = _week_bounds(week_start)
	logs = _week_logs(employee, start, end, key=(project, task, activity_type))
	if submitted := [log for log in logs if log.docstatus == 1]:
		frappe.throw(
			_("Timesheet {0} is submitted: cancel it to change its time logs").format(submitted[0].timesheet)
		)

	by_parent = {}
	for log in logs:
		by_parent.setdefault(log.timesheet, set()).add(log.name)
	for parent, names in by_parent.items():
		ts = frappe.get_doc("Timesheet", parent)
		ts.check_permission("write")
		for row in ts.time_logs:
			if row.name in names:
				row.activity_type = new_activity_type
		ts.save()

	return get_week(employee, start.isoformat())


def _week_timesheets(employee: str, week_start: str, docstatus: int) -> list[str]:  # @dokos
	start, end = _week_bounds(week_start)
	return sorted({log.timesheet for log in _week_logs(employee, start, end) if log.docstatus == docstatus})


@frappe.whitelist()
def submit_week(employee: str | None, week_start: str) -> list[str]:  # @dokos
	"""Submit the employee's draft Timesheets holding time logs in the week (regular
	Timesheet submit permission applies). Returns the submitted Timesheet names."""
	employee = _week_employee(employee)
	_check_week_access(employee, "read")
	names = _week_timesheets(employee, week_start, 0)
	for name in names:
		frappe.get_doc("Timesheet", name).submit()
	return names


@frappe.whitelist()
def cancel_week(employee: str | None, week_start: str) -> list[str]:  # @dokos
	"""Cancel the employee's submitted Timesheets holding time logs in the week (regular
	Timesheet cancel permission applies). Returns the cancelled Timesheet names."""
	employee = _week_employee(employee)
	_check_week_access(employee, "read")
	names = _week_timesheets(employee, week_start, 1)
	for name in names:
		frappe.get_doc("Timesheet", name).cancel()
	return names
