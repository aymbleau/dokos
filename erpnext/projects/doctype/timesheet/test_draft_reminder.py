# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
# @dokos: tests of the daily reminder of the draft timesheets.

import frappe
from frappe.utils import add_days, now_datetime

from erpnext.projects.doctype.timesheet.draft_reminder import send_draft_timesheet_reminders
from erpnext.projects.doctype.timesheet.test_timesheet import make_timesheet
from erpnext.setup.doctype.employee.test_employee import make_employee
from erpnext.tests.utils import ERPNextTestSuite


class TestDraftTimesheetReminder(ERPNextTestSuite):
	def setUp(self):
		suffix = frappe.generate_hash(length=6)
		self.user = f"draft_reminder_{suffix}@example.com"
		self.employee = make_employee(self.user, company="_Test Company")

	def make_draft(self, employee=None, age_in_days=10):
		timesheet = make_timesheet(employee or self.employee, simulate=True, do_not_submit=True)
		frappe.db.set_value(
			"Timesheet",
			timesheet.name,
			"creation",
			add_days(now_datetime(), -age_in_days),
			update_modified=False,
		)
		return timesheet

	def get_notifications(self, timesheet):
		return frappe.get_all(
			"Notification Log",
			filters={"document_type": "Timesheet", "document_name": timesheet.name},
			fields=["for_user", "type", "subject"],
		)

	def test_old_draft_notifies_the_employee_once(self):
		timesheet = self.make_draft()

		self.assertIn(timesheet.name, send_draft_timesheet_reminders())
		notifications = self.get_notifications(timesheet)
		self.assertEqual(len(notifications), 1)
		self.assertEqual(notifications[0].for_user, self.user)
		self.assertEqual(notifications[0].type, "Alert")
		self.assertIn(timesheet.name, notifications[0].subject)

		self.assertNotIn(timesheet.name, send_draft_timesheet_reminders())
		self.assertEqual(len(self.get_notifications(timesheet)), 1)

	def test_recent_draft_is_not_reminded(self):
		timesheet = self.make_draft(age_in_days=3)

		self.assertNotIn(timesheet.name, send_draft_timesheet_reminders())
		self.assertFalse(self.get_notifications(timesheet))

	def test_submitted_timesheet_is_not_reminded(self):
		timesheet = self.make_draft()
		timesheet.reload()
		timesheet.submit()

		self.assertNotIn(timesheet.name, send_draft_timesheet_reminders())
		self.assertFalse(self.get_notifications(timesheet))

	def test_employee_without_user_is_skipped(self):
		timesheet = self.make_draft()
		frappe.db.set_value("Employee", self.employee, "user_id", None)

		self.assertNotIn(timesheet.name, send_draft_timesheet_reminders())
		self.assertFalse(self.get_notifications(timesheet))
