# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
# @dokos
"""Tests of the Project Management view backend (capacity.py, project_management.py) and
of the weekly bucketing of ``timesheet.add_time_log``."""

import datetime
import unittest
from unittest.mock import patch

import frappe
from frappe.utils import add_days, getdate

from erpnext.projects import capacity
from erpnext.projects import project_management as pm
from erpnext.projects.doctype.project.test_project import make_project
from erpnext.projects.doctype.task_assignment.test_task_assignment import ensure_activity_type
from erpnext.setup.doctype.employee.test_employee import make_employee
from erpnext.tests.utils import ERPNextTestSuite

HAS_HRMS = "hrms" in frappe.get_installed_apps()
MONDAY = "2027-03-01"  # a Monday
HOLIDAY_LIST_HOOK = "erpnext.setup.doctype.employee.employee.get_holiday_list_for_employee"


def _no_holiday_list(*args, **kwargs):
	return None


def make_assignment(project, employee, start, end, hours, activity_type=None, task=None):  # @dokos
	return frappe.get_doc(
		{
			"doctype": "Task Assignment",
			"project": project,
			"task": task,
			"activity_type": activity_type,
			"assigned_to": [{"employee": employee}],
			"start_date": start,
			"end_date": end,
			"duration": int(hours * 3600),
		}
	).insert()


def make_leave(employee, from_date, to_date, status="Approved", half_day_date=None, docstatus=1):  # @dokos
	# db_insert: a real submit needs a leave type, an allocation and a leave
	# approver; only the stored fields matter to the capacity computation.
	frappe.get_doc(
		{
			"doctype": "Leave Application",
			"name": frappe.generate_hash(length=12),
			"employee": employee,
			"leave_type": "_Test PM Leave",
			"company": "_Test Company",
			"posting_date": from_date,
			"from_date": from_date,
			"to_date": to_date,
			"half_day": 1 if half_day_date else 0,
			"half_day_date": half_day_date,
			"status": status,
			"docstatus": docstatus,
		}
	).db_insert()


class TestProjectManagementBase(ERPNextTestSuite):  # @dokos
	def setUp(self):
		self.design = ensure_activity_type("_Test PM Design", "#3b82f6")
		self.review = ensure_activity_type("PM Review")
		self.employee = make_employee("dokos-pm-alice@example.com", company="_Test Company")
		self.other = make_employee("dokos-pm-bob@example.com", company="_Test Company")
		self.project = make_project({"project_name": "_Test PM Project", "start_date": MONDAY})
		# Deterministic capacity: no holiday list unless a test provides one
		patcher = patch(HOLIDAY_LIST_HOOK, _no_holiday_list)
		patcher.start()
		self.addCleanup(patcher.stop)

	def day(self, offset: int) -> str:
		return add_days(MONDAY, offset)


class TestParseQuickTask(TestProjectManagementBase):  # @dokos
	def test_full_syntax(self):
		parsed = pm.parse_quick_task(
			'Design mockups @dokos-pm-alice #"_Test PM Design" 12h 22/09/2027→25/09/2027'
		)
		self.assertEqual(parsed["subject"], "Design mockups")
		self.assertEqual(parsed["employee"], self.employee)
		self.assertEqual(parsed["activity_type"], self.design)
		self.assertEqual(parsed["expected_time"], 12)
		self.assertEqual(parsed["exp_start_date"], "2027-09-22")
		self.assertEqual(parsed["exp_end_date"], "2027-09-25")

	def test_kebab_activity_hours_minutes_and_arrow_variants(self):
		parsed = pm.parse_quick_task("Review #pm-review 1h30 01/03/2027 -> 02/03/2027")
		self.assertEqual(parsed["activity_type"], self.review)
		self.assertEqual(parsed["expected_time"], 1.5)
		self.assertEqual((parsed["exp_start_date"], parsed["exp_end_date"]), ("2027-03-01", "2027-03-02"))
		self.assertEqual(parsed["subject"], "Review")

		parsed = pm.parse_quick_task("Call 90m 01/03/27-03/03")
		self.assertEqual(parsed["expected_time"], 1.5)
		self.assertEqual((parsed["exp_start_date"], parsed["exp_end_date"]), ("2027-03-01", "2027-03-03"))

		parsed = pm.parse_quick_task("Call 2,5h")
		self.assertEqual(parsed["expected_time"], 2.5)

	def test_single_date_and_default_year(self):
		parsed = pm.parse_quick_task("Kick-off 05/03/2027")
		self.assertEqual(parsed["exp_start_date"], "2027-03-05")
		self.assertEqual(parsed["exp_end_date"], "2027-03-05")
		self.assertEqual(parsed["subject"], "Kick-off")

		today = getdate()
		soon = add_days(today, 10)
		parsed = pm.parse_quick_task(f"Soon {soon.day:02d}/{soon.month:02d}")
		self.assertEqual(parsed["exp_start_date"], soon.isoformat())

		# a year-less date ~8 months ago is read as next year
		past = add_days(today, -240)
		parsed = pm.parse_quick_task(f"Later {past.day:02d}/{past.month:02d}")
		self.assertEqual(getdate(parsed["exp_start_date"]).year, past.year + 1)

	def test_unresolved_employee_and_activity(self):
		make_employee("dokos-pm-amb-a@example.com", company="_Test Company")
		make_employee("dokos-pm-amb-b@example.com", company="_Test Company")

		parsed = pm.parse_quick_task("Something @dokos-pm-amb #Nope")
		self.assertIsNone(parsed["employee"])
		self.assertEqual(parsed["employee_unresolved"], "dokos-pm-amb")
		self.assertEqual(len(parsed["employee_candidates"]), 2)
		self.assertIsNone(parsed["activity_type"])
		self.assertEqual(parsed["activity_type_unresolved"], "Nope")
		self.assertEqual(parsed["subject"], "Something")

		parsed = pm.parse_quick_task("Something @nobody-at-all")
		self.assertIsNone(parsed["employee"])
		self.assertEqual(parsed["employee_candidates"], [])

	def test_email_like_words_stay_in_subject(self):
		parsed = pm.parse_quick_task("Mail foo@bar.com about issue#12")
		self.assertEqual(parsed["subject"], "Mail foo@bar.com about issue#12")
		self.assertIsNone(parsed["employee_unresolved"])


class TestQuickCreation(TestProjectManagementBase):  # @dokos
	def test_create_task_quick(self):
		out = pm.create_task_quick(
			self.project.name, 'Build API @dokos-pm-alice #"_Test PM Design" 6h 01/03/2027→03/03/2027'
		)
		task = frappe.get_doc("Task", out["task"])
		self.assertEqual(task.subject, "Build API")
		self.assertEqual(task.project, self.project.name)
		self.assertEqual(task.expected_time, 6)
		self.assertEqual(getdate(task.exp_start_date), getdate("2027-03-01"))
		self.assertTrue(
			frappe.db.exists(
				"ToDo",
				{
					"reference_type": "Task",
					"reference_name": task.name,
					"allocated_to": "dokos-pm-alice@example.com",
					"status": "Open",
				},
			)
		)
		ta = frappe.get_doc("Task Assignment", out["task_assignment"])
		self.assertEqual(ta.task, task.name)
		self.assertEqual(ta.activity_type, self.design)
		self.assertEqual([r.employee for r in ta.assigned_to], [self.employee])
		self.assertEqual(ta.duration, 2 * 3600)  # 6h over 3 days
		self.assertEqual(out["warnings"], [])

	def test_create_task_quick_without_assignee(self):
		out = pm.create_task_quick(self.project.name, "Plain task @nobody-at-all")
		self.assertTrue(frappe.db.exists("Task", out["task"]))
		self.assertIsNone(out["task_assignment"])
		self.assertEqual(len(out["warnings"]), 1)

	def test_create_project_with_plan(self):
		out = pm.create_project_with_plan(
			{
				"project_name": "_Test PM Quick Project",
				"company": "_Test Company",
				"expected_start_date": MONDAY,
				"expected_end_date": self.day(4),
			},
			team=[
				{"employee": self.employee, "activity_type": self.design, "hours": 4},
				{"employee": self.other, "duration": 3600},
			],
			tasks=[
				{
					"subject": "Spec",
					"assigned_to": self.employee,
					"activity_type": self.review,
					"expected_time": 4,
					"exp_start_date": MONDAY,
					"exp_end_date": self.day(1),
				},
				{"subject": "Unplanned"},
			],
		)
		self.assertEqual(len(out["tasks"]), 2)
		self.assertEqual(len(out["task_assignments"]), 3)
		self.assertEqual(
			frappe.db.count("Task Assignment", {"project": out["project"]}),
			3,
		)
		durations = sorted(frappe.get_all("Task Assignment", {"project": out["project"]}, pluck="duration"))
		self.assertEqual(durations, [3600, 2 * 3600, 4 * 3600])

	def _assignments_of(self, names):
		return [
			(str(ta.start_date), str(ta.end_date), ta.duration)
			for ta in sorted(
				(frappe.get_doc("Task Assignment", n) for n in names), key=lambda ta: ta.start_date
			)
		]

	def test_create_task_quick_skips_non_working_days(self):
		# Friday → Monday: 4h over the 2 working days, one assignment per working stretch
		out = pm.create_task_quick(self.project.name, "Deploy @dokos-pm-alice 4h 05/03/2027→08/03/2027")
		self.assertEqual(
			self._assignments_of(out["task_assignments"]),
			[("2027-03-05", "2027-03-05", 2 * 3600), ("2027-03-08", "2027-03-08", 2 * 3600)],
		)
		self.assertEqual(out["task_assignment"], out["task_assignments"][0])
		self.assertEqual(out["warnings"], [])

	def test_create_task_quick_without_working_day_falls_back_to_range(self):
		out = pm.create_task_quick(self.project.name, "Weekend fix @dokos-pm-alice 4h 06/03/2027→07/03/2027")
		self.assertEqual(
			self._assignments_of(out["task_assignments"]),
			[("2027-03-06", "2027-03-07", 2 * 3600)],
		)
		self.assertEqual(len(out["warnings"]), 1)

	def test_create_project_with_plan_team_skips_weekends(self):
		out = pm.create_project_with_plan(
			{
				"project_name": "_Test PM Weekend Project",
				"company": "_Test Company",
				"expected_start_date": MONDAY,
				"expected_end_date": self.day(8),  # next Tuesday
			},
			team=[{"employee": self.employee, "hours": 4}],
			tasks=[
				{
					"subject": "Across the weekend",
					"assigned_to": self.other,
					"expected_time": 6,
					"exp_start_date": self.day(4),  # Friday
					"exp_end_date": self.day(8),  # Tuesday
				}
			],
		)
		team_names = frappe.get_all(
			"Task Assignment", {"project": out["project"], "task": ("is", "not set")}, pluck="name"
		)
		self.assertEqual(
			self._assignments_of(team_names),
			[(MONDAY, self.day(4), 4 * 3600), (self.day(7), self.day(8), 4 * 3600)],
		)
		task_names = frappe.get_all(
			"Task Assignment", {"project": out["project"], "task": ("is", "set")}, pluck="name"
		)
		self.assertEqual(
			self._assignments_of(task_names),
			[(self.day(4), self.day(4), 2 * 3600), (self.day(7), self.day(8), 2 * 3600)],
		)
		self.assertEqual(out["warnings"], [])

	def test_create_project_with_team_requires_dates(self):
		with self.assertRaises(frappe.ValidationError):
			pm.create_project_with_plan(
				{"project_name": "_Test PM No Dates", "company": "_Test Company"},
				team=[{"employee": self.employee, "hours": 4}],
			)
		self.assertFalse(frappe.db.exists("Project", {"project_name": "_Test PM No Dates"}))


class TestCapacity(TestProjectManagementBase):  # @dokos
	def test_default_capacity_is_8h_monday_to_friday(self):
		cap = capacity.get_capacity([self.employee], MONDAY, self.day(6))[self.employee]
		self.assertEqual(list(cap.values()), [480] * 5 + [0, 0])

	@unittest.skipUnless(HAS_HRMS, "HR Settings standard_working_hours needs hrms")
	def test_hr_settings_standard_hours(self):
		with self.change_settings("HR Settings", {"standard_working_hours": 7}):
			cap = capacity.get_capacity([self.employee], MONDAY, self.day(1))[self.employee]
		self.assertEqual(list(cap.values()), [420, 420])

	def test_holidays_full_and_half_day(self):
		holiday_list = frappe.get_doc(
			{
				"doctype": "Holiday List",
				"holiday_list_name": "_Test PM Holidays",
				"from_date": "2027-01-01",
				"to_date": "2027-12-31",
				"holidays": [
					{"holiday_date": self.day(1), "description": "Full"},
					{"holiday_date": self.day(2), "description": "Half", "is_half_day": 1},
				],
			}
		)
		holiday_list.insert()
		with patch(HOLIDAY_LIST_HOOK, lambda *a, **k: holiday_list.name):
			cap = capacity.get_capacity([self.employee], MONDAY, self.day(3))[self.employee]
		self.assertEqual(list(cap.values()), [480, 0, 240, 480])

	@unittest.skipUnless(HAS_HRMS, "Employment Contract comes with hrms")
	def test_employment_contract_hours(self):
		contract = frappe.get_doc(
			{
				"doctype": "Employment Contract",
				"employee": self.employee,
				"company": "_Test Company",
				"contract_type": "_Test PM Contract",
				"designation": "_Test PM Designation",
				"date_of_joining": "2027-01-01",
				"monday": 7,
				"tuesday": 7,
				"wednesday": 7,
				"thursday": 7,
				"friday": 3.5,
				"saturday": 2,
			}
		)
		contract.flags.ignore_links = True
		contract.insert()
		cap = capacity.get_capacity([self.employee], MONDAY, self.day(6))[self.employee]
		self.assertEqual(list(cap.values()), [420, 420, 420, 420, 210, 120, 0])

		# weekly hours only -> spread over Monday..Friday
		contract2 = frappe.get_doc(
			{
				"doctype": "Employment Contract",
				"employee": self.other,
				"company": "_Test Company",
				"contract_type": "_Test PM Contract",
				"designation": "_Test PM Designation",
				"date_of_joining": "2027-01-01",
				"weekly_working_hours": 30,
			}
		)
		contract2.flags.ignore_links = True
		contract2.insert()
		cap = capacity.get_capacity([self.other], MONDAY, self.day(6))[self.other]
		self.assertEqual(list(cap.values()), [360] * 5 + [0, 0])

	@unittest.skipUnless(HAS_HRMS, "Leave Application comes with hrms")
	def test_approved_leave_full_and_half_day(self):
		make_leave(self.employee, self.day(1), self.day(2), half_day_date=self.day(2))
		make_leave(self.employee, self.day(3), self.day(3), status="Rejected")
		make_leave(self.employee, self.day(4), self.day(4), docstatus=0)
		cap = capacity.get_capacity([self.employee], MONDAY, self.day(4))[self.employee]
		self.assertEqual(list(cap.values()), [480, 0, 240, 480, 480])

	def test_get_load_sums_overlapping_assignments(self):
		make_assignment(self.project.name, self.employee, MONDAY, self.day(2), 2)
		make_assignment(self.project.name, self.employee, self.day(1), self.day(5), 1.5)
		make_assignment(self.project.name, self.other, MONDAY, MONDAY, 8)
		load = capacity.get_load([self.employee, self.other], MONDAY, self.day(3))
		self.assertEqual(
			load[self.employee],
			{MONDAY: 120, self.day(1): 210, self.day(2): 210, self.day(3): 90},
		)
		self.assertEqual(load[self.other], {MONDAY: 480})

		availability = capacity.get_availability(frappe.as_json([self.employee]), MONDAY, MONDAY)
		self.assertEqual(availability["capacity"][self.employee][MONDAY], 480)
		self.assertEqual(availability["load"][self.employee][MONDAY], 120)


class TestGetPlan(TestProjectManagementBase):  # @dokos
	def test_plan_chips_tasks_and_filters(self):
		other_project = make_project({"project_name": "_Test PM Other Project", "start_date": MONDAY})
		task = frappe.get_doc(
			{
				"doctype": "Task",
				"subject": "_Test PM planned task",
				"project": self.project.name,
				"expected_time": 10,
				"exp_start_date": f"{MONDAY} 00:00:00",
				"exp_end_date": f"{self.day(3)} 00:00:00",
			}
		).insert()
		frappe.get_doc(
			{
				"doctype": "Task",
				"subject": "_Test PM undated task",
				"project": self.project.name,
				"expected_time": 2,
			}
		).insert()
		frappe.get_doc(
			{
				"doctype": "Task",
				"subject": "_Test PM later task",
				"project": self.project.name,
				"expected_time": 5,
				"exp_start_date": "2027-06-01 00:00:00",
				"exp_end_date": "2027-06-02 00:00:00",
			}
		).insert()
		frappe.get_doc(
			{
				"doctype": "Task",
				"subject": "_Test PM completed later task",
				"project": self.project.name,
				"status": "Completed",
				"exp_start_date": "2027-06-01 00:00:00",
				"exp_end_date": "2027-06-02 00:00:00",
			}
		).insert()
		from frappe.desk.form.assign_to import add as assign

		assign({"assign_to": ["dokos-pm-bob@example.com"], "doctype": "Task", "name": task.name})
		ta = make_assignment(self.project.name, self.employee, MONDAY, self.day(2), 6, self.design, task.name)
		make_assignment(other_project.name, self.other, MONDAY, self.day(2), 3)

		plan = pm.get_plan(MONDAY, self.day(6), [["Project", "name", "=", self.project.name]])
		self.assertEqual([p["name"] for p in plan["projects"]], [self.project.name])
		project = plan["projects"][0]

		events = [e for e in plan["events"] if e["task_assignment"] == ta.name]
		self.assertEqual([e["date"] for e in events], [MONDAY, self.day(1), self.day(2)])
		self.assertEqual({e["minutes"] for e in events}, {360})
		self.assertEqual(events[0]["activity_color"], "#3b82f6")
		self.assertEqual(events[0]["employee"], self.employee)
		self.assertFalse([e for e in plan["events"] if e["project"] == other_project.name])

		self.assertEqual({e["employee"] for e in project["employees"]}, {self.employee, self.other})
		subjects = {t["subject"] for t in project["tasks"]}
		# open tasks whatever their dates, completed ones only in the range
		self.assertEqual(subjects, {"_Test PM planned task", "_Test PM undated task", "_Test PM later task"})
		planned = next(t for t in project["tasks"] if t["name"] == task.name)
		# ToDo assignees first, then the employees planned on the task
		self.assertEqual(planned["assigned_employees"], [self.other, self.employee])
		self.assertEqual(project["planned_hours"], 17)
		self.assertEqual(project["allocated_hours"], 18)

		self.assertEqual(plan["capacity"][self.employee][MONDAY], 480)
		self.assertEqual(plan["load"][self.employee][MONDAY], 360)
		self.assertIn({"name": self.design, "color": "#3b82f6"}, plan["activity_types"])

		# JSON string filters, as sent by the list view
		plan = pm.get_plan(
			MONDAY,
			self.day(6),
			frappe.as_json([["Project", "name", "in", [self.project.name, other_project.name]]]),
		)
		self.assertEqual({p["name"] for p in plan["projects"]}, {self.project.name, other_project.name})

	def test_team_and_extra_employees(self):
		carol = make_employee("dokos-pm-carol@example.com", company="_Test Company")
		make_assignment(self.project.name, self.employee, MONDAY, self.day(1), 4)
		filters = [["Project", "name", "=", self.project.name]]

		plan = pm.get_plan(MONDAY, self.day(6), filters)
		self.assertEqual([e["employee"] for e in plan["team"]], [self.employee])
		self.assertNotIn(carol, plan["capacity"])

		# Extra Team members: capacity and load even without any assignment in the plan
		plan = pm.get_plan(MONDAY, self.day(6), filters, frappe.as_json([carol, self.employee]))
		self.assertEqual({e["employee"] for e in plan["team"]}, {self.employee, carol})
		self.assertEqual(plan["capacity"][carol][MONDAY], 480)
		self.assertEqual(plan["load"][carol], {})
		self.assertEqual(
			[e["employee"] for e in plan["projects"][0]["employees"]], [self.employee]
		)  # not a project member

		# Unknown employees are ignored
		plan = pm.get_plan(MONDAY, self.day(6), filters, ["_Test PM unknown employee"])
		self.assertEqual([e["employee"] for e in plan["team"]], [self.employee])

	def test_projects_grouped_by_type(self):
		for project_type in ("_Test PM Zeta", "_Test PM Alpha"):
			if not frappe.db.exists("Project Type", project_type):
				frappe.get_doc({"doctype": "Project Type", "project_type": project_type}).insert()
		zeta = make_project({"project_name": "_Test PM Zeta Project", "start_date": MONDAY})
		zeta.db_set("project_type", "_Test PM Zeta")
		alpha = make_project({"project_name": "_Test PM Alpha Project", "start_date": MONDAY})
		alpha.db_set("project_type", "_Test PM Alpha")
		self.project.db_set("project_type", None)

		names = [self.project.name, zeta.name, alpha.name]
		plan = pm.get_plan(MONDAY, self.day(6), [["Project", "name", "in", names]])
		# types in alphabetical order (they are user-defined), projects without a type last
		self.assertEqual([p["name"] for p in plan["projects"]], [alpha.name, zeta.name, self.project.name])
		self.assertEqual(
			[p["project_type"] for p in plan["projects"]], ["_Test PM Alpha", "_Test PM Zeta", None]
		)

	def test_subtasks_keep_their_parent(self):
		def task(subject, **values):
			return frappe.get_doc(
				{"doctype": "Task", "subject": subject, "project": self.project.name, **values}
			).insert()

		# the parent is planned after the range, only its first subtask overlaps it; all completed
		# (an open task is listed whatever its dates)
		parent = task(
			"_Test PM parent task",
			is_group=1,
			expected_time=8,
			exp_start_date=f"{self.day(10)} 00:00:00",
			exp_end_date=f"{self.day(20)} 00:00:00",
		)
		child = task(
			"_Test PM subtask",
			parent_task=parent.name,
			status="Completed",
			expected_time=3,
			exp_start_date=f"{self.day(1)} 00:00:00",
			exp_end_date=f"{self.day(2)} 00:00:00",
		)
		task(
			"_Test PM later subtask",
			parent_task=parent.name,
			status="Completed",
			expected_time=5,
			exp_start_date=f"{self.day(12)} 00:00:00",
			exp_end_date=f"{self.day(14)} 00:00:00",
		)
		parent.db_set("status", "Completed")

		plan = pm.get_plan(MONDAY, self.day(6), [["Project", "name", "=", self.project.name]])
		project = plan["projects"][0]
		tasks = {t["name"]: t for t in project["tasks"]}
		self.assertEqual(set(tasks), {parent.name, child.name})
		self.assertEqual(tasks[child.name]["parent_task"], parent.name)
		# the parent's expected time sums its subtasks': only the subtasks are counted
		self.assertEqual(project["planned_hours"], 8)


class TestAssignTaskToEmployees(TestProjectManagementBase):  # @dokos
	def make_task(self):
		return frappe.get_doc(
			{"doctype": "Task", "subject": "_Test PM assign task", "project": self.project.name}
		).insert()

	def test_assigns_users_once(self):
		task = self.make_task()
		result = pm.assign_task_to_employees(task.name, frappe.as_json([self.employee, self.other]))
		self.assertEqual(result["assigned"], ["dokos-pm-alice@example.com", "dokos-pm-bob@example.com"])
		self.assertEqual(result["without_user"], [])
		assigned = set(pm._assign_users(frappe.db.get_value("Task", task.name, "_assign")))
		self.assertEqual(assigned, {"dokos-pm-alice@example.com", "dokos-pm-bob@example.com"})

		# Idempotent: already assigned users are skipped
		result = pm.assign_task_to_employees(task.name, [self.employee])
		self.assertEqual(result["assigned"], [])
		self.assertEqual(
			frappe.db.count(
				"ToDo",
				{
					"reference_type": "Task",
					"reference_name": task.name,
					"allocated_to": "dokos-pm-alice@example.com",
					"status": "Open",
				},
			),
			1,
		)

	def test_employee_without_user(self):
		task = self.make_task()
		carol = make_employee("dokos-pm-carol@example.com", company="_Test Company")
		frappe.db.set_value("Employee", carol, "user_id", None)
		result = pm.assign_task_to_employees(task.name, [carol, self.employee])
		self.assertEqual(result["without_user"], [carol])
		self.assertEqual(result["assigned"], ["dokos-pm-alice@example.com"])

	def test_requires_task_write_permission(self):
		task = self.make_task()
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("dokos-pm-bob@example.com")  # Employee role only
		with self.assertRaises(frappe.PermissionError):
			pm.assign_task_to_employees(task.name, [self.employee])


class TestWeekGrid(TestProjectManagementBase):  # @dokos
	def cell(self, offset, minutes, activity_type=None, project=None, task=None):
		return {
			"project": project or self.project.name,
			"task": task,
			"activity_type": activity_type or self.design,
			"date": self.day(offset),
			"minutes": minutes,
		}

	def logs(self):
		week = pm.get_week(self.employee, MONDAY)
		return week, [r for r in week["rows"] if any(r["logged"])]

	def test_create_overwrite_delete(self):
		week = pm.save_week(self.employee, MONDAY, [self.cell(0, 60)])
		self.assertEqual(week["status"], "Draft")
		row = next(r for r in week["rows"] if r["activity_type"] == self.design)
		self.assertEqual(row["logged"], [60, 0, 0, 0, 0, 0, 0])
		detail = row["details"][0][0]
		self.assertEqual(frappe.db.get_value("Timesheet Detail", detail, "hours"), 1)
		timesheet = frappe.db.get_value("Timesheet Detail", detail, "parent")
		self.assertEqual(frappe.db.get_value("Timesheet", timesheet, "company"), "_Test Company")

		week = pm.save_week(self.employee, MONDAY, [self.cell(0, 90)])
		row = next(r for r in week["rows"] if r["activity_type"] == self.design)
		self.assertEqual(row["logged"][0], 90)
		self.assertEqual(row["details"][0], [detail])  # updated in place

		week = pm.save_week(self.employee, MONDAY, [self.cell(0, 0)])
		self.assertEqual(week["status"], "Empty")
		self.assertFalse(frappe.db.exists("Timesheet Detail", detail))
		self.assertFalse(frappe.db.exists("Timesheet", timesheet))

	def test_same_day_cells_are_stacked(self):
		week = pm.save_week(
			self.employee,
			MONDAY,
			[self.cell(1, 120), self.cell(1, 45, activity_type=self.review), self.cell(1, 30)],
		)
		rows = {r["activity_type"]: r for r in week["rows"]}
		self.assertEqual(rows[self.design]["logged"][1], 30)
		self.assertEqual(rows[self.review]["logged"][1], 45)
		times = sorted(
			frappe.get_all(
				"Timesheet Detail",
				filters={"name": ["in", rows[self.design]["details"][1] + rows[self.review]["details"][1]]},
				fields=["from_time", "to_time"],
			),
			key=lambda r: r.from_time,
		)
		self.assertEqual(times[0].from_time, datetime.datetime.fromisoformat(f"{self.day(1)} 09:00:00"))
		self.assertLessEqual(times[0].to_time, times[1].from_time)

	def test_duplicates_are_merged(self):
		from erpnext.projects.doctype.timesheet.timesheet import add_time_log

		for hour in (8, 14):
			add_time_log(
				frappe._dict(
					employee=self.employee,
					project=self.project.name,
					activity_type=self.design,
					hours=1,
					from_time=f"{self.day(2)} {hour:02d}:00:00",
				)
			)
		_week, rows = self.logs()
		self.assertEqual(len(rows[0]["details"][2]), 2)
		week = pm.save_week(self.employee, MONDAY, [self.cell(2, 30)])
		row = next(r for r in week["rows"] if any(r["logged"]))
		self.assertEqual(row["logged"][2], 30)
		self.assertEqual(len(row["details"][2]), 1)

	def test_planned_minutes_from_assignments(self):
		make_assignment(self.project.name, self.employee, self.day(-2), self.day(1), 3, self.design)
		week = pm.get_week(self.employee, self.day(3))  # normalized to the Monday
		self.assertEqual(week["week_start"], MONDAY)
		self.assertEqual(week["days"][0], MONDAY)
		row = next(r for r in week["rows"] if r["activity_type"] == self.design)
		self.assertEqual(row["planned"], [180, 180, 0, 0, 0, 0, 0])
		self.assertEqual(row["logged"], [0] * 7)
		self.assertEqual(row["project_name"], "_Test PM Project")
		self.assertEqual(week["capacity"], [480] * 5 + [0, 0])

	@unittest.skipUnless(HAS_HRMS, "Leave Application comes with hrms")
	def test_week_reports_leave_approved_after_the_assignment(self):
		make_assignment(self.project.name, self.employee, MONDAY, self.day(4), 8, self.design)
		make_leave(self.employee, self.day(1), self.day(1))
		make_leave(self.employee, self.day(3), self.day(3), half_day_date=self.day(3))
		week = pm.get_week(self.employee, MONDAY)
		row = next(r for r in week["rows"] if r["activity_type"] == self.design)
		# the assignment still plans the leave days: the grid relies on capacity and leave
		self.assertEqual(row["planned"][1], 480)
		self.assertEqual(week["capacity"][:5], [480, 0, 480, 240, 480])
		self.assertEqual(week["leave"], [0, 1, 0, 0.5, 0, 0, 0])

	def test_week_without_hrms_has_no_leave(self):
		with patch.object(capacity, "_hrms_doctype", return_value=False):
			week = pm.get_week(self.employee, MONDAY)
		self.assertEqual(week["leave"], [0] * 7)

	@unittest.skipUnless(HAS_HRMS, "Leave Application comes with hrms")
	def test_submit_warns_on_leave_day_without_blocking(self):
		make_leave(self.employee, self.day(1), self.day(1))
		pm.save_week(self.employee, MONDAY, [self.cell(0, 60), self.cell(1, 60)])
		frappe.clear_messages()
		self.assertEqual(len(pm.submit_week(self.employee, MONDAY)), 1)
		messages = [m.get("message") for m in frappe.get_message_log()]
		self.assertEqual(len(messages), 1)
		self.assertIn(frappe.utils.formatdate(self.day(1)), messages[0])
		self.assertNotIn(frappe.utils.formatdate(self.day(0)), messages[0])

	def test_submit_without_leave_does_not_warn(self):
		pm.save_week(self.employee, MONDAY, [self.cell(0, 60)])
		frappe.clear_messages()
		pm.submit_week(self.employee, MONDAY)
		self.assertEqual(frappe.get_message_log(), [])

	def test_logs_in_two_weeks_go_to_two_timesheets(self):
		pm.save_week(self.employee, MONDAY, [self.cell(0, 60)])
		pm.save_week(self.employee, self.day(7), [self.cell(7, 60)])
		pm.save_week(self.employee, MONDAY, [self.cell(3, 60, activity_type=self.review)])
		first = pm.get_week(self.employee, MONDAY)["timesheets"]
		second = pm.get_week(self.employee, self.day(7))["timesheets"]
		self.assertEqual(len(first), 1)
		self.assertEqual(len(second), 1)
		self.assertNotEqual(first[0]["name"], second[0]["name"])

	def test_submitted_week_is_locked(self):
		pm.save_week(self.employee, MONDAY, [self.cell(0, 60)])
		self.assertEqual(len(pm.submit_week(self.employee, MONDAY)), 1)
		self.assertEqual(pm.get_week(self.employee, MONDAY)["status"], "Submitted")
		with self.assertRaises(frappe.ValidationError):
			pm.save_week(self.employee, MONDAY, [self.cell(0, 120)])

		self.assertEqual(len(pm.cancel_week(self.employee, MONDAY)), 1)
		week = pm.save_week(self.employee, MONDAY, [self.cell(0, 120)])
		self.assertEqual(week["status"], "Draft")

	def test_set_activity_type_of_a_row(self):
		untyped = [{**self.cell(0, 60), "activity_type": None}, {**self.cell(2, 30), "activity_type": None}]
		pm.save_week(self.employee, MONDAY, untyped)
		pm.save_week(self.employee, self.day(7), [{**self.cell(7, 45), "activity_type": None}])

		week = pm.set_week_activity_type(self.employee, MONDAY, self.project.name, None, None, self.review)
		rows = {r["activity_type"]: r for r in week["rows"]}
		self.assertNotIn(None, rows)
		self.assertEqual(rows[self.review]["logged"], [60, 0, 30, 0, 0, 0, 0])
		# the next week keeps its own logs
		next_week = pm.get_week(self.employee, self.day(7))
		self.assertEqual([r["activity_type"] for r in next_week["rows"]], [None])

		# a submitted week cannot change
		pm.submit_week(self.employee, MONDAY)
		with self.assertRaises(frappe.ValidationError):
			pm.set_week_activity_type(
				self.employee, MONDAY, self.project.name, None, self.review, self.design
			)

	def test_set_activity_type_requires_an_existing_one(self):
		with self.assertRaises(frappe.DoesNotExistError):
			pm.set_week_activity_type(self.employee, MONDAY, self.project.name, None, None, "_Missing")

	def test_week_access(self):
		frappe.get_doc("User", "dokos-pm-alice@example.com").add_roles("Employee")
		with self.set_user("dokos-pm-alice@example.com"):
			self.assertEqual(pm.get_week(None, MONDAY)["employee"], self.employee)
			with self.assertRaises(frappe.PermissionError):
				pm.get_week(self.other, MONDAY)
			with self.assertRaises(frappe.PermissionError):
				pm.save_week(self.other, MONDAY, [self.cell(0, 60)])


class TestAssignmentActions(TestProjectManagementBase):  # @dokos
	def make_task(self, subject="_Test PM action task", **values):
		return frappe.get_doc(
			{"doctype": "Task", "subject": subject, "project": self.project.name, **values}
		).insert()

	def make_shared(self, task, start, end):
		ta = make_assignment(self.project.name, self.employee, start, end, 2, task=task)
		ta.append("assigned_to", {"employee": self.other})
		ta.save()
		return ta

	def ranges(self, names):
		out = []
		for name in names:
			ta = frappe.get_doc("Task Assignment", name)
			out.append((str(ta.start_date), str(ta.end_date), sorted(row.employee for row in ta.assigned_to)))
		return sorted(out)

	def test_remove_one_day_in_the_middle(self):
		task = self.make_task()
		ta = make_assignment(self.project.name, self.employee, self.day(0), self.day(4), 2, task=task.name)
		result = pm.remove_assignment_days(ta.name, self.employee, self.day(2))
		self.assertFalse(result["deleted"])
		self.assertEqual(
			self.ranges(result["task_assignments"]),
			[(self.day(0), self.day(1), [self.employee]), (self.day(3), self.day(4), [self.employee])],
		)
		# the copy keeps the daily duration and recomputes its total
		copy = frappe.get_doc("Task Assignment", result["task_assignments"][1])
		self.assertEqual((copy.duration, copy.total_duration), (7200, 2 * 7200))

	def test_other_assignees_keep_the_removed_days(self):
		task = self.make_task()
		ta = self.make_shared(task.name, self.day(0), self.day(2))
		result = pm.remove_assignment_days(ta.name, self.employee, self.day(0), self.day(1))
		self.assertEqual(
			self.ranges(result["task_assignments"]),
			[
				(self.day(0), self.day(1), [self.other]),
				(self.day(2), self.day(2), sorted([self.employee, self.other])),
			],
		)

	def test_remove_every_day_deletes(self):
		ta = make_assignment(self.project.name, self.employee, self.day(0), self.day(0), 2)
		result = pm.remove_assignment_days(ta.name, self.employee, self.day(0))
		self.assertTrue(result["deleted"])
		self.assertFalse(frappe.db.exists("Task Assignment", ta.name))

	def test_delete_and_restore(self):
		task = self.make_task()
		ta = self.make_shared(task.name, self.day(0), self.day(2))
		values = pm.delete_task_assignment(ta.name)
		self.assertFalse(frappe.db.exists("Task Assignment", ta.name))
		restored = frappe.get_doc("Task Assignment", pm.restore_task_assignment(frappe.as_json(values)))
		self.assertEqual(
			(restored.task, str(restored.start_date), str(restored.end_date), restored.duration),
			(task.name, self.day(0), self.day(2), 7200),
		)
		self.assertEqual([row.employee for row in restored.assigned_to], [self.employee, self.other])

	def test_remove_employee_from_task_and_subtasks(self):
		parent = self.make_task("_Test PM action parent", is_group=1)
		child = self.make_task("_Test PM action child", parent_task=parent.name)
		alone = make_assignment(
			self.project.name, self.employee, self.day(0), self.day(1), 2, task=parent.name
		)
		shared = self.make_shared(child.name, self.day(2), self.day(3))
		pm.assign_task_to_employees(child.name, [self.employee])

		self.assertEqual(
			pm.remove_employee_from_task(parent.name, self.employee), {"updated": 1, "deleted": 1}
		)
		self.assertFalse(frappe.db.exists("Task Assignment", alone.name))
		self.assertEqual(self.ranges([shared.name]), [(self.day(2), self.day(3), [self.other])])
		self.assertNotIn(
			"dokos-pm-alice@example.com", pm._assign_users(frappe.db.get_value("Task", child.name, "_assign"))
		)

	def test_replace_employee_on_task(self):
		task = self.make_task()
		ta = make_assignment(self.project.name, self.employee, self.day(0), self.day(1), 2, task=task.name)
		shared = self.make_shared(task.name, self.day(2), self.day(3))
		pm.assign_task_to_employees(task.name, [self.employee])

		self.assertEqual(pm.replace_employee_on_task(task.name, self.employee, self.other), {"updated": 2})
		# a Task Assignment where the new employee already was keeps them once
		self.assertEqual(
			self.ranges([ta.name, shared.name]),
			[(self.day(0), self.day(1), [self.other]), (self.day(2), self.day(3), [self.other])],
		)
		self.assertEqual(
			set(pm._assign_users(frappe.db.get_value("Task", task.name, "_assign"))),
			{"dokos-pm-bob@example.com"},
		)

	def test_task_dates_from_assignments(self):
		parent = self.make_task("_Test PM dated parent", is_group=1)
		child = self.make_task("_Test PM dated child", parent_task=parent.name)
		make_assignment(self.project.name, self.employee, self.day(1), self.day(2), 2, task=parent.name)
		make_assignment(self.project.name, self.other, self.day(3), self.day(8), 2, task=child.name)
		dates = pm.set_task_dates_from_assignments(parent.name)
		self.assertEqual(
			(getdate(dates["exp_start_date"]), getdate(dates["exp_end_date"])),
			(getdate(self.day(1)), getdate(self.day(8))),
		)

		with self.assertRaises(frappe.ValidationError):
			pm.set_task_dates_from_assignments(self.make_task("_Test PM undated").name)

	def test_actions_require_write_permission(self):
		task = self.make_task()
		ta = make_assignment(self.project.name, self.employee, self.day(0), self.day(1), 2, task=task.name)
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("dokos-pm-bob@example.com")  # Employee role only
		with self.assertRaises(frappe.PermissionError):
			pm.remove_assignment_days(ta.name, self.employee, self.day(0))
		with self.assertRaises(frappe.PermissionError):
			pm.delete_task_assignment(ta.name)
		with self.assertRaises(frappe.PermissionError):
			pm.remove_employee_from_task(task.name, self.employee)
