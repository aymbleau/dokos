# Copyright (c) 2023, Dokos SAS and Contributors
# For license information, please see license.txt

from unittest.mock import patch

import frappe

from erpnext.patches.dokos.v6_0.set_fec_import_status import execute as set_fec_import_status
from erpnext.regional.doctype.fec_import.fec_import import FECImport, FECImportDocumentCreator
from erpnext.regional.doctype.fec_import.fec_import_summary import error_summary, status_from_counts
from erpnext.regional.doctype.fec_import_document.fec_import_document import FECImportDocument
from erpnext.tests.utils import ERPNextTestSuite

TRACEBACK = (
	"Traceback (most recent call last):\n"
	'  File "fec_import_document.py", line 268, in create_references\n'
	"frappe.exceptions.ValidationError: Account 411000 - Clients is a group account.\n"
)


class TestFECImport(ERPNextTestSuite):
	def make_import(self, **values):
		doc = frappe.get_doc(
			{
				"doctype": "FEC Import",
				"company": "_Test Company",
				"import_settings": "_Test FEC Import Settings",
				**values,
			}
		)
		doc.flags.ignore_links = True
		return doc.insert()

	def make_document(self, fec_import, status="Pending", reference="VE | 1", error=None):
		doc = frappe.get_doc(
			{
				"doctype": "FEC Import Document",
				"name": frappe.generate_hash(length=12),
				"fec_import": fec_import,
				"status": status,
				"import_type": "Transaction",
				"gl_entries_date": "2025-01-15",
				"gl_entry_reference": reference,
				"error": error,
			}
		)
		doc.db_insert()
		return doc.name

	def test_processing_an_import_leaves_other_imports_pending(self):
		"""@dokos: only the documents of the running import are processed."""
		mine = self.make_document("_Test FEC Import A")
		other = self.make_document("_Test FEC Import B")

		creator = FECImportDocumentCreator(
			settings=frappe._dict(name="_Test FEC Import A", import_settings="_Test FEC Import Settings"),
			data=[],
		)
		processed = []
		with patch.object(
			FECImportDocument,
			"process_document_in_background",
			autospec=True,
			side_effect=lambda doc, *args, **kwargs: processed.append(doc.name),
		):
			creator.process_fec_import_documents()

		self.assertIn(mine, processed)
		self.assertNotIn(other, processed)

	def test_status_follows_the_documents(self):
		self.assertEqual(status_from_counts({"Pending": 1, "Completed": 3}, "Queued"), "In Progress")
		self.assertEqual(
			status_from_counts({"Error": 1, "Completed": 3}, "In Progress"), "Partially Completed"
		)
		self.assertEqual(status_from_counts({"Completed": 3}, "In Progress"), "Completed")
		# every voucher was already imported
		self.assertEqual(status_from_counts({}, "In Progress"), "Completed")
		self.assertEqual(status_from_counts({}, "Failed"), "Failed")
		self.assertEqual(status_from_counts({}, "Draft"), "Draft")

	def test_error_summary_keeps_the_message(self):
		self.assertEqual(error_summary(TRACEBACK), "Account 411000 - Clients is a group account.")
		self.assertEqual(error_summary("Something broke"), "Something broke")
		self.assertEqual(
			error_summary("frappe.exceptions.ValidationError: Account <strong>641</strong> is a group"),
			"Account 641 is a group",
		)
		self.assertIsNone(error_summary(None))

	def test_upload_queues_the_import(self):
		fec_import = self.make_import()
		with patch("frappe.enqueue_doc") as enqueue_doc:
			fec_import.upload_fec()

		self.assertEqual(fec_import.status, "Queued")
		self.assertEqual(enqueue_doc.call_args.args[2], "run_import")
		self.assertEqual(enqueue_doc.call_args.kwargs["job_id"], f"fec_import::{fec_import.name}")

	def test_a_running_import_cannot_be_queued_again(self):
		fec_import = self.make_import()
		fec_import.db_set("status", "In Progress")
		with patch("frappe.enqueue_doc"), self.assertRaises(frappe.ValidationError):
			fec_import.upload_fec()

	def test_an_unreadable_file_fails_the_import(self):
		fec_import = self.make_import()
		with patch.object(FECImport, "get_data", side_effect=KeyError("EcritureDate")):
			fec_import.run_import()

		fec_import.reload()
		self.assertEqual(fec_import.status, "Failed")
		self.assertIn("EcritureDate", fec_import.error)

	def test_a_processed_document_updates_the_import(self):
		fec_import = self.make_import(status="In Progress")
		name = self.make_document(fec_import.name, status="Pending")
		self.make_document(fec_import.name, status="Completed")

		document = frappe.get_doc("FEC Import Document", name)
		document.db_set("status", "Error")
		document.notify_import()

		self.assertEqual(frappe.db.get_value("FEC Import", fec_import.name, "status"), "Partially Completed")

	def test_summary_counts_filters_and_searches(self):
		fec_import = self.make_import(status="Partially Completed")
		self.make_document(fec_import.name, status="Completed", reference="VE | 1")
		self.make_document(fec_import.name, status="Completed", reference="AC | 2")
		self.make_document(fec_import.name, status="Error", reference="OD | 3", error=TRACEBACK)

		summary = fec_import.get_import_summary()
		self.assertEqual(summary["documents"], 3)
		self.assertEqual(summary["counts"], {"Pending": 0, "Completed": 2, "Error": 1})
		self.assertIsNone(summary["progress"])

		errors = fec_import.get_import_summary(status="Error")["logs"]
		self.assertEqual([log.reference for log in errors], ["OD | 3"])
		self.assertEqual(errors[0].error_summary, "Account 411000 - Clients is a group account.")

		found = fec_import.get_import_summary(search="AC |")["logs"]
		self.assertEqual([log.reference for log in found], ["AC | 2"])

	def test_retry_requeues_only_this_import_errors(self):
		fec_import = self.make_import(status="Partially Completed")
		failed = self.make_document(fec_import.name, status="Error")
		self.make_document(fec_import.name, status="Completed")
		self.make_document("_Test FEC Import Other", status="Error")

		processed = []
		with patch.object(
			FECImportDocument,
			"process_document_in_background",
			autospec=True,
			side_effect=lambda doc, *args, **kwargs: processed.append(doc.name),
		):
			count = fec_import.retry_documents()

		self.assertEqual((count, processed), (1, [failed]))
		self.assertEqual(fec_import.status, "In Progress")

	def test_a_retry_runs_until_its_last_document_is_processed(self):
		fec_import = self.make_import(status="Partially Completed")
		documents = [self.make_document(fec_import.name, status="Error") for _ in range(2)]
		with patch.object(FECImportDocument, "process_document_in_background"):
			fec_import.retry_documents()

		statuses = []
		for name in documents:
			document = frappe.get_doc("FEC Import Document", name)
			document.db_set("status", "Completed")
			document.notify_import()
			statuses.append(frappe.db.get_value("FEC Import", fec_import.name, "status"))

		self.assertEqual(statuses, ["In Progress", "Completed"])

	def test_patch_sets_the_status_of_existing_imports(self):
		done = self.make_import()
		self.make_document(done.name, status="Completed")
		failed = self.make_import()
		failed.db_set("error", TRACEBACK)
		untouched = self.make_import()

		set_fec_import_status()

		status = lambda doc: frappe.db.get_value("FEC Import", doc.name, "status")  # noqa: E731
		self.assertEqual(status(done), "Completed")
		self.assertEqual(status(failed), "Failed")
		self.assertEqual(status(untouched), "Draft")
