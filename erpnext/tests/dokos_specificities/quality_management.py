# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""Dokos regression guards — Quality Management.

See ``erpnext/tests/test_dokos_specificities.py`` for the full coverage catalog.
"""

import frappe
from frappe.tests.classes.context_managers import freeze_time

from erpnext.quality_management.doctype.quality_review.quality_review import review
from erpnext.tests.utils import ERPNextTestSuite


class TestDokosQualityManagement(ERPNextTestSuite):
	"""@dokos: the Quality Management fork surface survives upstream ports.

	Porting upstream PR #59872 (MR !12376) dropped three dokos specificities:

	- ``QualityProcedure.on_trash`` lost its ``allow_root_deletion`` parameter while the
	  ``super().on_trash(allow_root_deletion=...)`` call stayed: every delete raised ``NameError``.
	- upstream's ``review()`` renamed ``day`` to ``today``; the dokos-only ``Annually`` branch
	  still read ``day``: the daily scheduler raised ``NameError`` as soon as one yearly goal existed.
	- the ``weekday`` options hunk of ``quality_goal.json`` landed one field too low and replaced
	  the hidden ``procedure`` Link (used by the dokos procedure builder) with a second ``weekday``.
	"""

	def test_root_procedure_can_be_deleted(self):
		procedure = frappe.get_doc(
			doctype="Quality Procedure", quality_procedure_name="_Test Dokos Root Procedure"
		).insert()

		procedure.delete()

		self.assertFalse(frappe.db.exists("Quality Procedure", procedure.name))

	def test_annual_goal_reviewed_on_january_first(self):
		goal = frappe.get_doc(
			doctype="Quality Goal",
			goal="_Test Dokos Annual Goal",
			frequency="Annually",
			objectives=[dict(objective="Check test cases")],
		).insert()

		for day in ("2027-01-01", "2027-02-01"):
			with freeze_time(day):
				review()

		self.assertEqual(
			frappe.get_all("Quality Review", {"goal": goal.name}, pluck="date"),
			[frappe.utils.getdate("2027-01-01")],
		)

	def test_quality_goal_keeps_procedure_link(self):
		# read the shipped JSON, not the migrated meta: the clobber is in the file
		doctype = frappe.get_file_json(
			frappe.get_module_path("Quality Management", "doctype", "quality_goal", "quality_goal.json")
		)
		fields = {df["fieldname"]: df for df in doctype["fields"]}

		self.assertEqual(fields.get("procedure", {}).get("options"), "Quality Procedure")
		self.assertEqual(len(fields), len(doctype["fields"]))
