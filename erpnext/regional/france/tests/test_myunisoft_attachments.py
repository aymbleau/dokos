# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""Attachment tests — no database, no network."""

import unittest
from types import SimpleNamespace

from erpnext.regional.france.integrations.myunisoft.attachments import (
	MAX_FILE_BYTES,
	is_supported,
)
from erpnext.regional.france.integrations.myunisoft.tasks import FREQUENCY_DAYS, is_due


class TestSupportedFiles(unittest.TestCase):
	def test_accepts_the_documented_types(self):
		for filename in ["invoice.pdf", "scan.JPG", "sheet.xlsx", "note.txt", "photo.tiff"]:
			with self.subTest(filename=filename):
				self.assertTrue(is_supported(filename))

	def test_rejects_archives_and_anything_else(self):
		"""MyUnisoft documents no archive support, so a .zip would be a wasted call."""
		for filename in ["bundle.zip", "backup.tar", "data.csv", "video.mp4", "noextension"]:
			with self.subTest(filename=filename):
				self.assertFalse(is_supported(filename))

	def test_handles_missing_names(self):
		self.assertFalse(is_supported(""))
		self.assertFalse(is_supported(None))

	def test_size_limit_matches_the_documented_fifty_megabytes(self):
		self.assertEqual(MAX_FILE_BYTES, 50 * 1024 * 1024)


class TestReconciliationSchedule(unittest.TestCase):
	def connection(self, frequency, last):
		return SimpleNamespace(reconciliation_frequency=frequency, last_reconciliation_at=last)

	def test_a_connection_never_reconciled_is_due(self):
		self.assertTrue(is_due(self.connection("Monthly", None)))

	def test_a_recent_run_is_not_due(self):
		import frappe.utils

		self.assertFalse(is_due(self.connection("Monthly", frappe.utils.today())))

	def test_an_old_run_is_due(self):
		import frappe.utils

		stale = frappe.utils.add_days(frappe.utils.today(), -40)
		self.assertTrue(is_due(self.connection("Monthly", stale)))

	def test_daily_becomes_due_sooner_than_monthly(self):
		import frappe.utils

		two_days_ago = frappe.utils.add_days(frappe.utils.today(), -2)
		self.assertTrue(is_due(self.connection("Daily", two_days_ago)))
		self.assertFalse(is_due(self.connection("Monthly", two_days_ago)))

	def test_every_frequency_option_is_known(self):
		"""A frequency the doctype offers but the scheduler does not know would never run."""
		self.assertEqual(set(FREQUENCY_DAYS), {"Daily", "Weekly", "Monthly"})


if __name__ == "__main__":
	unittest.main()
