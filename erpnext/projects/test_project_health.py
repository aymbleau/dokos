# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
# @dokos
"""Tests of the derived project health (project_health.py)."""

import frappe
from frappe.utils import add_days

from erpnext.projects import project_health as ph
from erpnext.projects.doctype.timesheet.timesheet import add_time_log
from erpnext.projects.test_project_management import TestProjectManagementBase, make_assignment

TODAY = "2027-03-10"  # a Wednesday


class TestProjectHealth(TestProjectManagementBase):
	def health(self, project=None):
		project = project or self.project.name
		return ph.ProjectHealth([project], TODAY).compute()[project]

	def log(self, offset, hours=1, employee=None, project=None):
		add_time_log(
			frappe._dict(
				employee=employee or self.employee,
				project=project or self.project.name,
				activity_type=self.design,
				hours=hours,
				from_time=f"{add_days(TODAY, offset)} 10:00:00",
			)
		)

	def codes(self, result):
		return [r["code"] for r in result["reasons"]]

	def test_not_started_without_time_logged(self):
		result = self.health()
		self.assertEqual(result["health"], ph.NOT_STARTED)
		self.assertEqual(result["hours"], 0)
		self.assertIsNone(result["last_log"])

	def test_active_slowing_idle_from_the_last_log(self):
		for offset, expected in ((-5, ph.ACTIVE), (-20, ph.SLOWING), (-40, ph.IDLE)):
			with self.subTest(offset=offset):
				frappe.db.delete("Timesheet Detail", {"project": self.project.name})
				self.log(offset, hours=2)
				result = self.health()
				self.assertEqual(result["health"], expected)
				self.assertEqual(result["last_log"], add_days(TODAY, offset))

	def test_active_with_work_assigned_this_week(self):
		make_assignment(self.project.name, self.employee, add_days(TODAY, 1), add_days(TODAY, 1), 2)
		self.assertEqual(self.health()["health"], ph.ACTIVE)

	def test_delays_come_from_the_project_type(self):
		project_type = frappe.get_doc(
			{
				"doctype": "Project Type",
				"project_type": "_Test PM Support",
				"health_active_days": 30,
				"health_idle_days": 90,
			}
		).insert(ignore_if_duplicate=True)
		frappe.db.set_value("Project", self.project.name, "project_type", project_type.name)
		self.log(-40)
		self.assertEqual(self.health()["health"], ph.SLOWING)

	def test_idle_delay_shorter_than_active_is_refused(self):
		doc = frappe.get_doc(
			{
				"doctype": "Project Type",
				"project_type": "_Test PM Wrong Delays",
				"health_active_days": 30,
				"health_idle_days": 10,
			}
		)
		self.assertRaises(frappe.ValidationError, doc.insert)

	def test_overdue_task_and_task_counts(self):
		for subject, status, end in (("Late", "Open", -2), ("Done", "Completed", -2), ("Next", "Open", 5)):
			frappe.get_doc(
				{
					"doctype": "Task",
					"subject": subject,
					"project": self.project.name,
					"status": status,
					"exp_start_date": add_days(TODAY, -6),
					"exp_end_date": add_days(TODAY, end),
				}
			).insert()
		self.log(-1)
		result = self.health()
		self.assertEqual(result["health"], ph.AT_RISK)
		self.assertEqual(self.codes(result), ["overdue_tasks"])
		self.assertEqual(result["tasks"], {"Open": 2, "Completed": 1})

	def test_past_end_date(self):
		frappe.db.set_value("Project", self.project.name, "expected_end_date", add_days(TODAY, -1))
		self.log(-1)
		self.assertEqual(self.codes(self.health()), ["past_end_date"])

	def test_ended_assignment_without_time_logged(self):
		make_assignment(self.project.name, self.employee, add_days(TODAY, -8), add_days(TODAY, -6), 2)
		result = self.health()
		self.assertEqual(result["health"], ph.AT_RISK)
		self.assertEqual(self.codes(result), ["no_time_logged"])

		self.log(-7)
		self.assertEqual(self.health()["health"], ph.ACTIVE)

	def test_assignment_without_work_or_ended_long_ago_is_not_a_risk(self):
		make_assignment(self.project.name, self.employee, add_days(TODAY, -8), add_days(TODAY, -6), 0)
		make_assignment(self.project.name, self.employee, add_days(TODAY, -22), add_days(TODAY, -20), 2)
		self.assertNotIn("no_time_logged", self.codes(self.health()))

	def test_time_logged_by_someone_else_does_not_cover_an_assignment(self):
		make_assignment(self.project.name, self.employee, add_days(TODAY, -8), add_days(TODAY, -6), 2)
		self.log(-7, employee=self.other)
		self.assertEqual(self.codes(self.health()), ["no_time_logged"])

	def test_assignee_over_capacity(self):
		other_project = frappe.get_doc(
			{"doctype": "Project", "project_name": "_Test PM Other Project", "status": "Open"}
		).insert()
		tomorrow = add_days(TODAY, 1)
		make_assignment(self.project.name, self.employee, tomorrow, tomorrow, 6)
		make_assignment(other_project.name, self.employee, tomorrow, tomorrow, 4)
		results = ph.ProjectHealth([self.project.name, other_project.name], TODAY).compute()
		for name in (self.project.name, other_project.name):
			with self.subTest(project=name):
				self.assertEqual(results[name]["health"], ph.AT_RISK)
				self.assertEqual(self.codes(results[name]), ["over_capacity"])

	def test_endpoint_skips_unknown_projects(self):
		result = ph.get_projects_health(frappe.as_json([self.project.name, "_Missing"]), TODAY)
		self.assertEqual(list(result), [self.project.name])


class TestPortfolio(TestProjectManagementBase):
	def test_portfolio_follows_the_list_filters(self):
		from erpnext.projects import project_management as pm

		other = frappe.get_doc(
			{"doctype": "Project", "project_name": "_Test PM Portfolio Closed", "status": "Completed"}
		).insert()
		result = pm.get_portfolio(frappe.as_json({"status": "Open"}), TODAY)
		names = [p["name"] for p in result["projects"]]
		self.assertIn(self.project.name, names)
		self.assertNotIn(other.name, names)
		row = next(p for p in result["projects"] if p["name"] == self.project.name)
		self.assertEqual(row["project_name"], "_Test PM Project")
		self.assertEqual((row["health"], row["computed_health"]), (ph.NOT_STARTED, ph.NOT_STARTED))
		self.assertFalse(row["overridden"])


class TestPlanHealth(TestProjectManagementBase):
	def test_plan_carries_the_health_of_open_projects(self):
		from erpnext.projects import project_management as pm
		from erpnext.projects.doctype.project_status_update import project_status_update as psu

		closed = frappe.get_doc(
			{"doctype": "Project", "project_name": "_Test PM Plan Closed", "status": "Completed"}
		).insert()
		psu.set_project_status(self.project.name, ph.SLOWING, "Waiting for the customer")
		plan = pm.get_plan(
			TODAY, add_days(TODAY, 6), [["Project", "name", "in", [self.project.name, closed.name]]]
		)
		rows = {p["name"]: p for p in plan["projects"]}
		self.assertEqual(rows[self.project.name]["health"], ph.SLOWING)
		self.assertEqual(rows[self.project.name]["health_reason"], "Waiting for the customer")
		self.assertTrue(rows[self.project.name]["overridden"])
		self.assertNotIn("health", rows[closed.name])

	def test_plan_carries_the_time_logged_per_day(self):
		from erpnext.projects import project_management as pm

		today = frappe.utils.today()
		add_time_log(
			frappe._dict(
				employee=self.employee,
				project=self.project.name,
				activity_type=self.design,
				hours=1.5,
				from_time=f"{today} 10:00:00",
			)
		)
		plan = pm.get_plan(
			add_days(today, -3), add_days(today, 3), [["Project", "name", "=", self.project.name]]
		)
		self.assertEqual(plan["projects"][0]["logged"], {today: 90})
