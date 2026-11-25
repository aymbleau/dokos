# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""Attachment tests — no database, no network."""

import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import frappe

from erpnext.regional.france.integrations.myunisoft import attachments
from erpnext.regional.france.integrations.myunisoft.attachments import (
	MAX_FILE_BYTES,
	collect_files,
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


class TestFilesToSend(unittest.TestCase):
	def collect(self, voucher_type, attached=()):
		rows = [frappe._dict(file) for file in attached]
		with patch("frappe.get_all", return_value=rows):
			return collect_files(voucher_type, "DOC-0001")

	def test_documents_issued_by_dokos_fall_back_to_their_print(self):
		for voucher_type in ["Sales Invoice", "Expense Claim"]:
			with self.subTest(voucher_type=voucher_type):
				self.assertEqual(
					self.collect(voucher_type), [{"source": "print", "file_name": "DOC-0001.pdf"}]
				)

	def test_purchase_invoice_is_never_printed(self):
		"""The supplier's own invoice is the evidence, not our rendering of it."""
		self.assertEqual(self.collect("Purchase Invoice"), [])

	def test_attached_files_replace_the_print(self):
		files = self.collect("Expense Claim", [{"name": "f1", "file_name": "receipt.jpg"}])
		self.assertEqual(files, [{"source": "file", "name": "f1", "file_name": "receipt.jpg"}])


class TestAttachmentRunIsRecorded(unittest.TestCase):
	def test_run_is_logged_as_an_attachments_exchange(self):
		connection = MagicMock(push_attachments=1)
		with (
			patch.object(attachments, "get_connection", return_value=connection),
			patch.object(attachments, "get_client"),
			patch.object(attachments, "record_run") as record_run,
			patch("frappe.get_all", return_value=[]),
			patch("frappe.db.commit"),
		):
			result = attachments.push_attachments("_Test")

		self.assertEqual(result["entries"], 0)
		company, provider, exchange, status, _summary = record_run.call_args.args
		self.assertEqual(
			(company, provider, exchange, status), ("_Test", "MyUnisoft", "Attachments", "Success")
		)
		connection.db_set.assert_not_called()


class TestReconciliationSchedule(unittest.TestCase):
	def is_due(self, frequency, last):
		connection = SimpleNamespace(company="_Test", reconciliation_frequency=frequency)
		run = last and SimpleNamespace(started_at=last)
		with patch("erpnext.regional.france.integrations.myunisoft.tasks.last_run", return_value=run):
			return is_due(connection)

	def test_a_connection_never_reconciled_is_due(self):
		self.assertTrue(self.is_due("Monthly", None))

	def test_a_recent_run_is_not_due(self):
		import frappe.utils

		self.assertFalse(self.is_due("Monthly", frappe.utils.today()))

	def test_an_old_run_is_due(self):
		import frappe.utils

		stale = frappe.utils.add_days(frappe.utils.today(), -40)
		self.assertTrue(self.is_due("Monthly", stale))

	def test_daily_becomes_due_sooner_than_monthly(self):
		import frappe.utils

		two_days_ago = frappe.utils.add_days(frappe.utils.today(), -2)
		self.assertTrue(self.is_due("Daily", two_days_ago))
		self.assertFalse(self.is_due("Monthly", two_days_ago))

	def test_every_frequency_option_is_known(self):
		"""A frequency the doctype offers but the scheduler does not know would never run."""
		self.assertEqual(set(FREQUENCY_DAYS), {"Daily", "Weekly", "Monthly"})


if __name__ == "__main__":
	unittest.main()
