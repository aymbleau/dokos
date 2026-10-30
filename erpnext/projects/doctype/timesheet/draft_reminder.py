# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""@dokos: the daily reminder of the draft timesheets.

When a timesheet is still a draft more than ``REMINDER_DELAY_DAYS`` days after it was created, the
user of its employee gets one system notification that links to it. The age counts from the
creation of the draft, not from its start date: the start date follows the first time log and can
be in the past (time entered late) or in the future, so it does not tell how long the draft has
been open.

The reminder is sent once per timesheet: a draft that stays open does not notify again every day.
Employees that are not active or that have no user are skipped.
"""

import frappe
from frappe import _
from frappe.desk.doctype.notification_log.notification_log import enqueue_create_notification
from frappe.utils import add_days, formatdate, getdate, nowdate

REMINDER_DELAY_DAYS = 7


def send_draft_timesheet_reminders(today=None) -> list[str]:
	"""Scheduled daily: notify the employees of their old draft timesheets.

	Returns the names of the timesheets for which a notification was sent."""
	reminded = []
	for timesheet in get_old_draft_timesheets(today):
		if already_reminded(timesheet):
			continue
		notify(timesheet)
		reminded.append(timesheet.name)
	return reminded


def get_old_draft_timesheets(today=None) -> list[frappe._dict]:
	"""The draft timesheets created before the reminder delay, with the user of their employee."""
	timesheet = frappe.qb.DocType("Timesheet")
	employee = frappe.qb.DocType("Employee")
	limit = add_days(getdate(today or nowdate()), -REMINDER_DELAY_DAYS)
	return (
		frappe.qb.from_(timesheet)
		.join(employee)
		.on(employee.name == timesheet.employee)
		.select(timesheet.name, timesheet.creation, employee.user_id.as_("user"))
		.where(timesheet.docstatus == 0)
		.where(timesheet.creation < limit)
		.where(employee.status == "Active")
		.where(employee.user_id.isnotnull())
		.where(employee.user_id != "")
		.orderby(timesheet.creation)
		.run(as_dict=True)
	)


def get_subject(timesheet) -> str:
	return _("Your timesheet {0} is still a draft").format(timesheet.name)


def already_reminded(timesheet) -> bool:
	return bool(
		frappe.db.exists(
			"Notification Log",
			{
				"for_user": timesheet.user,
				"document_type": "Timesheet",
				"document_name": timesheet.name,
				"subject": get_subject(timesheet),
			},
		)
	)


def notify(timesheet) -> None:
	enqueue_create_notification(
		timesheet.user,
		{
			"type": "Alert",
			"document_type": "Timesheet",
			"document_name": timesheet.name,
			"subject": get_subject(timesheet),
			"email_content": _(
				"Your timesheet {0} has been a draft since {1}. Complete it and submit it."
			).format(timesheet.name, formatdate(timesheet.creation)),
		},
	)
