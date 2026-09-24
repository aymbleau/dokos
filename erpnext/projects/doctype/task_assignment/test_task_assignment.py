# Copyright (c) 2023, Dokos SAS and Contributors
# For license information, please see license.txt

import frappe

from erpnext.projects.doctype.project.test_project import make_project
from erpnext.setup.doctype.employee.test_employee import make_employee
from erpnext.tests.utils import ERPNextTestSuite


def ensure_activity_type(name: str, color: str | None = None) -> str:  # @dokos
	if not frappe.db.exists("Activity Type", name):
		frappe.get_doc({"doctype": "Activity Type", "activity_type": name, "color": color}).insert()
	elif color:
		frappe.db.set_value("Activity Type", name, "color", color)
	return name


class TestTaskAssignment(ERPNextTestSuite):  # @dokos
	def _make(self, **kwargs):
		employee = make_employee("dokos-ta-emp@example.com", company="_Test Company")
		project = make_project({"project_name": "_Test TA Project"})
		values = {
			"doctype": "Task Assignment",
			"project": project.name,
			"assigned_to": [{"employee": employee}],
			"start_date": "2026-09-21",
			"end_date": "2026-09-23",
			"duration": 2 * 3600 + 20,  # rounded down to the minute
		}
		values.update(kwargs)
		return frappe.get_doc(values).insert()

	def test_total_duration_is_computed(self):
		ta = self._make()
		self.assertEqual(ta.duration, 2 * 3600)
		self.assertEqual(ta.total_duration, 3 * 2 * 3600)
		self.assertEqual(str(ta.end_time or ""), "")

	def test_duration_from_start_and_end_time(self):
		ta = self._make(duration=0, start_time="09:00:00", end_time="12:30:00")
		self.assertEqual(ta.duration, 3.5 * 3600)
		self.assertEqual(ta.total_duration, 3 * 3.5 * 3600)

	def test_activity_type_is_saved(self):
		activity = ensure_activity_type("_Test PM Design", "#3b82f6")
		ta = self._make(activity_type=activity)
		self.assertEqual(frappe.db.get_value("Task Assignment", ta.name, "activity_type"), activity)

	def test_end_before_start_is_refused(self):
		with self.assertRaises(frappe.ValidationError):
			self._make(start_date="2026-09-23", end_date="2026-09-21")
