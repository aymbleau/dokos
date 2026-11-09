# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
# @dokos: tests of the standard notification "Draft Timesheet Reminder".

from unittest.mock import patch

import frappe
from frappe.email.doctype.notification.notification import evaluate_alert
from frappe.utils import add_days, now_datetime

from erpnext.projects.doctype.timesheet.test_timesheet import make_timesheet
from erpnext.setup.doctype.employee.test_employee import make_employee
from erpnext.tests.utils import ERPNextTestSuite

NOTIFICATION_PATH = "erpnext/projects/notification/draft_timesheet_reminder/draft_timesheet_reminder.json"


class TestDraftTimesheetReminder(ERPNextTestSuite):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		# the fixture as it ships, without depending on the copy synced in the site
		cls.notification = frappe.get_doc(
			frappe.get_file_json(frappe.get_app_path("erpnext", "..", NOTIFICATION_PATH))
		)

	def setUp(self):
		suffix = frappe.generate_hash(length=6)
		self.user = f"draft_reminder_{suffix}@example.com"
		self.employee = make_employee(self.user, company="_Test Company")

	def make_draft(self, age_in_days):
		timesheet = make_timesheet(self.employee, simulate=True, do_not_submit=True)
		frappe.db.set_value(
			"Timesheet",
			timesheet.name,
			"creation",
			add_days(now_datetime(), -age_in_days),
			update_modified=False,
		)
		return timesheet

	def get_documents_for_today(self):
		return [doc.name for doc in self.notification.get_documents_for_today()]

	def test_fixture_settings(self):
		self.assertEqual(self.notification.event, "Days After")
		self.assertEqual(self.notification.date_changed, "creation")
		self.assertEqual(self.notification.channel, "System Notification")
		self.assertTrue(self.notification.enabled)

	def test_draft_created_8_days_ago_is_selected(self):
		timesheet = self.make_draft(age_in_days=8)
		self.assertIn(timesheet.name, self.get_documents_for_today())

	def test_other_days_are_not_selected(self):
		recent = self.make_draft(age_in_days=3)
		older = self.make_draft(age_in_days=9)
		selected = self.get_documents_for_today()
		self.assertNotIn(recent.name, selected)
		self.assertNotIn(older.name, selected)

	def test_submitted_timesheet_is_not_selected(self):
		timesheet = self.make_draft(age_in_days=8)
		timesheet.reload()
		timesheet.submit()
		self.assertNotIn(timesheet.name, self.get_documents_for_today())

	def test_notification_reaches_the_employee_user(self):
		timesheet = self.make_draft(age_in_days=8)
		# some sites mute the notifications in their config
		with patch.dict(frappe.conf, {"mute_notifications": 0}):
			evaluate_alert(frappe.get_doc("Timesheet", timesheet.name), self.notification, "Days After")

		logs = frappe.get_all(
			"Notification Log",
			filters={"document_type": "Timesheet", "document_name": timesheet.name},
			fields=["for_user", "subject", "email_content"],
		)
		self.assertEqual(len(logs), 1)
		self.assertEqual(logs[0].for_user, self.user)
		self.assertIn(timesheet.name, logs[0].subject)
		self.assertIn(timesheet.name, logs[0].email_content)
