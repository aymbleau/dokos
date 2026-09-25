# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""Retention tests for the 120-day default log clearing.

``clear_old_logs`` must only ever remove a row whose fate is already settled — a still-queued
or still-failing row is exactly the data an operator needs to investigate or retry, so it must
survive regardless of age.
"""

import frappe
from frappe.utils import add_days, now

from erpnext.regional.doctype.myunisoft_entry_sync.myunisoft_entry_sync import MyUnisoftEntrySync
from erpnext.tests.utils import ERPNextTestSuite

COMPANY = "_Test Company"


class TestMyUnisoftEntrySync(ERPNextTestSuite):
	def _create_row(self, accounting_entry_number, status, days_old):
		row = frappe.get_doc(
			{
				"doctype": "MyUnisoft Entry Sync",
				"company": COMPANY,
				"accounting_entry_number": accounting_entry_number,
				"status": status,
			}
		)
		row.insert(ignore_permissions=True)
		frappe.db.set_value(
			"MyUnisoft Entry Sync", row.name, "creation", add_days(now(), -days_old), update_modified=False
		)
		return row.name

	def test_clear_old_logs_only_removes_terminal_status_rows_past_the_cutoff(self):
		old_sent = self._create_row("AEN-TEST-SENT-OLD", "Sent", days_old=200)
		old_skipped = self._create_row("AEN-TEST-SKIPPED-OLD", "Skipped", days_old=200)
		old_pending = self._create_row("AEN-TEST-PENDING-OLD", "Pending", days_old=200)
		old_failed = self._create_row("AEN-TEST-FAILED-OLD", "Failed", days_old=200)
		recent_sent = self._create_row("AEN-TEST-SENT-RECENT", "Sent", days_old=10)

		MyUnisoftEntrySync.clear_old_logs(days=120)

		self.assertFalse(frappe.db.exists("MyUnisoft Entry Sync", old_sent))
		self.assertFalse(frappe.db.exists("MyUnisoft Entry Sync", old_skipped))
		self.assertTrue(frappe.db.exists("MyUnisoft Entry Sync", old_pending))
		self.assertTrue(frappe.db.exists("MyUnisoft Entry Sync", old_failed))
		self.assertTrue(frappe.db.exists("MyUnisoft Entry Sync", recent_sent))

	def test_clear_old_logs_defaults_to_120_days(self):
		just_under = self._create_row("AEN-TEST-SENT-119", "Sent", days_old=119)
		just_over = self._create_row("AEN-TEST-SENT-121", "Sent", days_old=121)

		MyUnisoftEntrySync.clear_old_logs()

		self.assertTrue(frappe.db.exists("MyUnisoft Entry Sync", just_under))
		self.assertFalse(frappe.db.exists("MyUnisoft Entry Sync", just_over))
