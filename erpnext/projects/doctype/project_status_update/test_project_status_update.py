# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
# @dokos

import frappe
from frappe.utils import add_days

from erpnext.projects import project_health as ph
from erpnext.projects.doctype.project_status_update import project_status_update as psu
from erpnext.projects.doctype.timesheet.timesheet import add_time_log
from erpnext.projects.test_project_management import TestProjectManagementBase

MONDAY = "2027-03-08"
WEDNESDAY = "2027-03-10"


class TestProjectStatusUpdate(TestProjectManagementBase):
	def update(self, week_start=MONDAY):
		name = frappe.db.exists(
			"Project Status Update", {"project": self.project.name, "week_start": week_start}
		)
		return frappe.get_doc("Project Status Update", name) if name else None

	def test_record_week_stores_the_computed_health_once(self):
		psu.record_week(WEDNESDAY)
		psu.record_week(MONDAY)  # same week: updated, not duplicated
		doc = self.update()
		self.assertEqual(doc.name, f"{self.project.name}-{MONDAY}")
		self.assertEqual((doc.health, doc.computed_health), (ph.NOT_STARTED, ph.NOT_STARTED))
		self.assertFalse(doc.is_overridden)
		self.assertEqual(frappe.db.count("Project Status Update", {"project": self.project.name}), 1)

	def test_override_is_kept_for_the_week_only(self):
		result = psu.set_project_status(self.project.name, ph.AT_RISK, "Client paused", WEDNESDAY)
		self.assertEqual(result["health"], ph.AT_RISK)
		self.assertEqual(result["computed_health"], ph.NOT_STARTED)
		self.assertTrue(result["overridden"])
		self.assertEqual(result["note"], "Client paused")
		self.assertEqual(result["overridden_by"], frappe.session.user)

		psu.record_week(MONDAY)  # the Monday job does not erase the override
		self.assertEqual(self.update().health, ph.AT_RISK)

		next_week = psu.get_projects_status([self.project.name], add_days(MONDAY, 7))
		self.assertEqual(next_week[self.project.name]["health"], ph.NOT_STARTED)
		self.assertFalse(next_week[self.project.name]["overridden"])

	def test_setting_the_computed_health_removes_the_override(self):
		psu.set_project_status(self.project.name, ph.AT_RISK, None, WEDNESDAY)
		result = psu.set_project_status(self.project.name, ph.NOT_STARTED, None, WEDNESDAY)
		self.assertFalse(result["overridden"])
		self.assertIsNone(result["overridden_by"])

	def test_override_needs_project_write(self):
		frappe.get_doc("User", "dokos-pm-alice@example.com").add_roles("Employee")
		with self.set_user("dokos-pm-alice@example.com"):
			with self.assertRaises(frappe.PermissionError):
				psu.set_project_status(self.project.name, ph.AT_RISK, None, WEDNESDAY)

	def test_projects_user_cannot_write_the_doctype_directly(self):
		user = frappe.get_doc("User", "dokos-pm-alice@example.com")
		user.add_roles("Projects User")
		with self.set_user(user.name):
			self.assertFalse(frappe.has_permission("Project Status Update", "create"))
			self.assertFalse(frappe.has_permission("Project Status Update", "write"))

	def test_overridden_by_cannot_be_forged(self):
		psu.record_week(WEDNESDAY)
		doc = self.update()
		doc.health = ph.AT_RISK
		doc.overridden_by = "Guest"
		doc.save()
		self.assertEqual(doc.overridden_by, frappe.session.user)

	def log(self, day):
		add_time_log(
			frappe._dict(
				employee=self.employee,
				project=self.project.name,
				activity_type=self.design,
				hours=1,
				from_time=f"{day} 10:00:00",
			)
		)

	def test_the_week_shows_the_monday_value(self):
		psu.record_week(MONDAY)
		self.log(add_days(MONDAY, 1))  # live health is now Active
		self.assertEqual(
			ph.ProjectHealth([self.project.name], WEDNESDAY).compute()[self.project.name]["health"], ph.ACTIVE
		)

		result = psu.get_projects_status([self.project.name], WEDNESDAY)[self.project.name]
		self.assertEqual((result["health"], result["computed_health"]), (ph.NOT_STARTED, ph.NOT_STARTED))
		self.assertTrue(result["weekly"])
		self.assertEqual(result["week_start"], MONDAY)
		self.assertEqual(result["hours"], 1)  # activity figures stay live

	def test_override_keeps_the_monday_values(self):
		psu.record_week(MONDAY)
		self.log(add_days(MONDAY, 1))
		result = psu.set_project_status(self.project.name, ph.SLOWING, None, WEDNESDAY)
		self.assertEqual((result["health"], result["computed_health"]), (ph.SLOWING, ph.NOT_STARTED))
		self.assertEqual(self.update().computed_health, ph.NOT_STARTED)

	def test_without_a_record_the_live_value_is_shown(self):
		self.log(add_days(MONDAY, 1))
		result = psu.get_projects_status([self.project.name], WEDNESDAY)[self.project.name]
		self.assertEqual(result["health"], ph.ACTIVE)
		self.assertFalse(result["weekly"])
