# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
# @dokos
"""Health of a project, derived from its activity rather than from its status.

Project status is a lifecycle field and "% complete" is rarely kept up to date, so the
health reads what the team actually does: time logged, Task Assignments and task dates.
The first matching rule wins:

- At Risk: an overdue task, an end date in the past, an assignment that ended with no
  time logged by its assignees, or an assignee over capacity in the coming days;
- Active: time logged within the project type's "active" delay, or work assigned this week;
- Slowing: last time logged within the "idle" delay;
- Idle: last time logged before that;
- Not Started: no time ever logged.

The delays come from the Project Type, so support contracts can log less often."""

import datetime

import frappe
from frappe import _
from frappe.query_builder.functions import Count, Max, Sum
from frappe.utils import add_days, cint, flt, get_first_day_of_week, getdate

from erpnext.projects.capacity import date_range, get_capacity, get_load

AT_RISK = "At Risk"
ACTIVE = "Active"
SLOWING = "Slowing"
IDLE = "Idle"
NOT_STARTED = "Not Started"

DEFAULT_ACTIVE_DAYS = 14
DEFAULT_IDLE_DAYS = 30
CAPACITY_LOOKAHEAD_DAYS = 14  # over-capacity is checked from today on, for this many days
CLOSED_TASK_STATUSES = ("Completed", "Cancelled", "Template")


@frappe.whitelist()
def get_projects_health(projects: str | list, date: str | None = None) -> dict[str, dict]:
	"""Health of the readable ``projects``. See ``ProjectHealth.compute``."""
	names = frappe.parse_json(projects) if isinstance(projects, str) else projects
	readable = frappe.get_list("Project", filters={"name": ["in", names or []]}, pluck="name")
	return ProjectHealth(readable, date).compute()


class ProjectHealth:
	"""Health of several projects at once: every query covers the whole list."""

	def __init__(self, projects: list[str], date=None):
		self.projects = list(dict.fromkeys(projects))
		self.today = getdate(date)

	def compute(self) -> dict[str, dict]:
		"""``{project: {health, reasons: [{code, message}], last_log, hours, tasks}}``.

		``tasks`` counts the tasks per status; ``last_log`` is an ISO date or None."""
		if not self.projects:
			return {}
		self.load()
		return {name: self.health_of(name) for name in self.projects}

	def health_of(self, name: str) -> dict:
		project = self.project_rows[name]
		active_days, idle_days = self.delays(project.project_type)
		log = self.logs.get(name)
		last_log = getdate(log.last_log) if log else None
		reasons = self.risks(name, project)

		if reasons:
			health = AT_RISK
		elif (last_log and last_log >= add_days(self.today, -active_days)) or name in self.planned_this_week:
			health = ACTIVE
		elif last_log and last_log >= add_days(self.today, -idle_days):
			health = SLOWING
		elif last_log:
			health = IDLE
		else:
			health = NOT_STARTED

		return {
			"health": health,
			"reasons": reasons,
			"last_log": last_log.isoformat() if last_log else None,
			"hours": flt(log.hours, 2) if log else 0,
			"tasks": self.task_counts.get(name, {}),
		}

	def risks(self, name: str, project) -> list[dict]:
		reasons = []
		if overdue := self.overdue_tasks.get(name):
			text = _("1 overdue task") if overdue == 1 else _("{0} overdue tasks").format(overdue)
			reasons.append(reason("overdue_tasks", text))
		if project.expected_end_date and getdate(project.expected_end_date) < self.today:
			reasons.append(
				reason(
					"past_end_date",
					_("Expected end date passed on {0}").format(
						frappe.format(project.expected_end_date, "Date")
					),
				)
			)
		if missed := self.missed_assignments.get(name):
			text = (
				_("1 past assignment without time logged")
				if missed == 1
				else _("{0} past assignments without time logged").format(missed)
			)
			reasons.append(reason("no_time_logged", text))
		for employee, day in self.over_capacity.get(name, []):
			reasons.append(
				reason(
					"over_capacity",
					_("{0} is over capacity on {1}").format(
						self.employee_names.get(employee, employee), frappe.format(day, "Date")
					),
				)
			)
		return reasons

	def active_delay(self, project: str) -> int:
		return self.delays(self.project_rows[project].project_type)[0]

	def delays(self, project_type: str | None) -> tuple[int, int]:
		row = self.type_rows.get(project_type) or {}
		active = cint(row.get("health_active_days")) or DEFAULT_ACTIVE_DAYS
		idle = cint(row.get("health_idle_days")) or DEFAULT_IDLE_DAYS
		return active, max(active, idle)

	# Data loading: one query per source for the whole project list

	def load(self):
		self.project_rows = {
			p.name: p
			for p in frappe.get_all(
				"Project",
				filters={"name": ["in", self.projects]},
				fields=["name", "project_type", "expected_end_date"],
			)
		}
		self.projects = [p for p in self.projects if p in self.project_rows]
		self.type_rows = {
			t.name: t
			for t in frappe.get_all("Project Type", fields=["name", "health_active_days", "health_idle_days"])
		}
		self.logs = self.load_logs()
		self.load_tasks()
		self.load_assignments()

	def load_logs(self) -> dict:
		ts, td = frappe.qb.DocType("Timesheet"), frappe.qb.DocType("Timesheet Detail")
		rows = (
			frappe.qb.from_(td)
			.join(ts)
			.on(td.parent == ts.name)
			.select(td.project, Max(td.from_time).as_("last_log"), Sum(td.hours).as_("hours"))
			.where((td.parenttype == "Timesheet") & (ts.docstatus < 2) & td.project.isin(self.projects))
			.groupby(td.project)
		).run(as_dict=True)
		return {r.project: r for r in rows}

	def load_tasks(self):
		task = frappe.qb.DocType("Task")
		self.task_counts, self.overdue_tasks = {}, {}
		rows = (
			frappe.qb.from_(task)
			.select(task.project, task.status, task.exp_end_date, Count(task.name).as_("count"))
			.where(task.project.isin(self.projects))
			.groupby(task.project, task.status, task.exp_end_date)
		).run(as_dict=True)
		for r in rows:
			counts = self.task_counts.setdefault(r.project, {})
			counts[r.status] = counts.get(r.status, 0) + r.count
			late = r.exp_end_date and getdate(r.exp_end_date) < self.today
			if r.status == "Overdue" or (late and r.status not in CLOSED_TASK_STATUSES):
				self.overdue_tasks[r.project] = self.overdue_tasks.get(r.project, 0) + r.count

	def load_assignments(self):
		"""Assignments of the past idle delay up to the capacity window."""
		longest_idle = max([DEFAULT_IDLE_DAYS] + [cint(t.health_idle_days) for t in self.type_rows.values()])
		first = add_days(self.today, -longest_idle)
		last = add_days(self.today, CAPACITY_LOOKAHEAD_DAYS - 1)
		ta, row = frappe.qb.DocType("Task Assignment"), frappe.qb.DocType("Task Assignment Row")
		rows = (
			frappe.qb.from_(ta)
			.join(row)
			.on((row.parent == ta.name) & (row.parenttype == "Task Assignment"))
			.select(ta.name, ta.project, ta.start_date, ta.end_date, ta.duration, row.employee)
			.where(
				(row.parentfield == "assigned_to")
				& ta.project.isin(self.projects)
				& (ta.start_date <= last)
				& (ta.end_date >= first)
			)
		).run(as_dict=True)
		for r in rows:
			r.start_date, r.end_date = getdate(r.start_date), getdate(r.end_date)

		week_start = get_first_day_of_week(self.today)
		week_end = add_days(week_start, 6)
		self.planned_this_week = {
			r.project for r in rows if r.start_date <= week_end and r.end_date >= week_start
		}
		self.missed_assignments = self.find_missed(rows)
		self.over_capacity = self.find_over_capacity(rows, last)
		employees = {r.employee for r in rows}
		self.employee_names = (
			dict(
				frappe.get_all(
					"Employee",
					filters={"name": ["in", list(employees)]},
					fields=["name", "employee_name"],
					as_list=True,
				)
			)
			if employees
			else {}
		)

	def find_missed(self, rows) -> dict[str, int]:
		"""Number of assignments per project ended within the active delay, with work planned
		and no time logged by any assignee. An older one is history: the lack of activity
		already shows as Slowing or Idle."""
		ended = {}
		for r in rows:
			since = add_days(self.today, -self.active_delay(r.project))
			if flt(r.duration) > 0 and since <= r.end_date < self.today:
				ended.setdefault(r.name, []).append(r)
		if not ended:
			return {}
		logged = self.logged_days(min(r.start_date for group in ended.values() for r in group))
		missed = {}
		for group in ended.values():
			project, start, end = group[0].project, group[0].start_date, group[0].end_date
			if not any((project, r.employee, day) in logged for r in group for day in date_range(start, end)):
				missed[project] = missed.get(project, 0) + 1
		return missed

	def logged_days(self, since: datetime.date) -> set[tuple]:
		"""``(project, employee, date)`` of every time log since ``since``."""
		ts, td = frappe.qb.DocType("Timesheet"), frappe.qb.DocType("Timesheet Detail")
		rows = (
			frappe.qb.from_(td)
			.join(ts)
			.on(td.parent == ts.name)
			.select(td.project, ts.employee, td.from_time)
			.where(
				(td.parenttype == "Timesheet")
				& (ts.docstatus < 2)
				& td.project.isin(self.projects)
				& (td.from_time >= since)
			)
		).run(as_dict=True)
		return {(r.project, r.employee, getdate(r.from_time)) for r in rows}

	def find_over_capacity(self, rows, last: datetime.date) -> dict[str, list[tuple]]:
		"""``{project: [(employee, first day over capacity)]}`` from today to ``last``."""
		coming = [r for r in rows if r.end_date >= self.today]
		employees = list({r.employee for r in coming})
		if not employees:
			return {}
		capacity = get_capacity(employees, self.today, last)
		load = get_load(employees, self.today, last)
		found = {}
		for r in coming:
			for day in date_range(max(r.start_date, self.today), min(r.end_date, last)):
				key = day.isoformat()
				if load[r.employee].get(key, 0) > capacity[r.employee].get(key, 0):
					pairs = found.setdefault(r.project, [])
					if r.employee not in {e for e, _day in pairs}:
						pairs.append((r.employee, day))
					break
		return found


def reason(code: str, message: str) -> dict:
	return {"code": code, "message": message}
