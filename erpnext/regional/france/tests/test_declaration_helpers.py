# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""The helpers shared by the French declarations: control results and archived files."""

import hashlib

import frappe

from erpnext.regional.france.archive import attach_file, get_attached_file_hash, sha256_bytes
from erpnext.regional.france.controls import (
	LEVEL_BLOCKING,
	LEVEL_INFO,
	LEVEL_WARNING,
	control,
	sort_controls,
)
from erpnext.tests.utils import ERPNextTestSuite


class TestSortControls(ERPNextTestSuite):
	def test_failed_first_by_level_then_passed(self):
		controls = [
			control("passed_warning", LEVEL_WARNING, "A"),
			control("info", LEVEL_INFO, "B", failed=True),
			control("warning", LEVEL_WARNING, "C", failed=True),
			control("passed_info", LEVEL_INFO, "D"),
			control("blocking", LEVEL_BLOCKING, "E", failed=True),
			control("passed_blocking", LEVEL_BLOCKING, "F"),
		]
		self.assertEqual(
			[row["code"] for row in sort_controls(controls)],
			["blocking", "warning", "info", "passed_warning", "passed_info", "passed_blocking"],
		)

	def test_order_of_blocking_and_warning_is_kept(self):
		"""Without info, the order is the one of the VAT return: blocking, warning, the rest, stable."""
		controls = [
			control("w1", LEVEL_WARNING, "A", failed=True),
			control("p1", LEVEL_BLOCKING, "B"),
			control("b1", LEVEL_BLOCKING, "C", failed=True),
			control("w2", LEVEL_WARNING, "D", failed=True),
			control("b2", LEVEL_BLOCKING, "E", failed=True),
			control("p2", LEVEL_WARNING, "F"),
		]
		self.assertEqual(
			[row["code"] for row in sort_controls(controls)], ["b1", "b2", "w1", "w2", "p1", "p2"]
		)

	def test_vat_controls_re_exports_the_shared_helpers(self):
		from erpnext.regional.france import controls, vat_controls

		for name in ("LEVEL_BLOCKING", "LEVEL_WARNING", "STATUS_PASSED", "STATUS_FAILED"):
			self.assertEqual(getattr(vat_controls, name), getattr(controls, name))
		for name in ("control", "get_blocking", "euros", "sort_controls"):
			self.assertIs(getattr(vat_controls, name), getattr(controls, name))


class TestArchive(ERPNextTestSuite):
	def test_sha256_bytes(self):
		self.assertEqual(sha256_bytes(b"abc"), hashlib.sha256(b"abc").hexdigest())
		self.assertEqual(sha256_bytes("déclaration"), hashlib.sha256("déclaration".encode()).hexdigest())
		self.assertEqual(len(sha256_bytes(b"")), 64)

	def test_get_attached_file_hash(self):
		todo = frappe.get_doc({"doctype": "ToDo", "description": "French declaration archive"}).insert()
		# the stored bytes are hashed as they are: a byte order mark is not stripped
		content = b"\xef\xbb\xbfUNB+UNOC:3\nUNZ+1'"
		file_url = attach_file(todo, "declaration-helpers-test.edi", content)
		self.addCleanup(self._delete_files, todo)

		self.assertEqual(get_attached_file_hash(file_url), hashlib.sha256(content).hexdigest())

		# attaching again under the same name replaces the file, and its hash
		file_url = attach_file(todo, "declaration-helpers-test.edi", b"other")
		self.assertEqual(get_attached_file_hash(file_url), sha256_bytes(b"other"))

	def test_get_attached_file_hash_without_file(self):
		self.assertIsNone(get_attached_file_hash("/private/files/no-such-declaration-file.edi"))
		self.assertIsNone(get_attached_file_hash(None))

	def _delete_files(self, doc):
		for name in frappe.get_all(
			"File", filters={"attached_to_doctype": doc.doctype, "attached_to_name": doc.name}, pluck="name"
		):
			frappe.delete_doc("File", name, ignore_permissions=True)
