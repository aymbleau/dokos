# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

import json

import frappe

from erpnext.manufacturing.bom_history.api import get_bom_history, get_design_history
from erpnext.manufacturing.bom_history.bom_history import BOMHistory
from erpnext.manufacturing.bom_history.child_boms import ChildBOMTree
from erpnext.manufacturing.doctype.bom_creator.test_bom_creator import (
	get_part,
	make_boms,
	make_mapped_design,
	make_test_bom,
)
from erpnext.manufacturing.doctype.bom_update_log.bom_updation_utils import replace_bom
from erpnext.stock.doctype.item.test_item import make_item
from erpnext.tests.utils import ERPNextTestSuite


class TestBOMHistory(ERPNextTestSuite):
	def test_replaced_sub_assembly_bom_is_in_the_parent_version(self):
		old_child, new_child, parent = make_assembly_with_two_child_boms()

		replace_bom({"current_bom": old_child, "new_bom": new_child}, "BOM-UPDT-TEST")

		version = get_last_version("BOM", parent)
		self.assertEqual(version["updater_reference"]["docname"], "BOM-UPDT-TEST")
		self.assertIn(
			["bom_no", old_child, new_child],
			[field for row in version["row_changed"] for field in row[3]],
		)
		event = get_event(BOMHistory(parent).get_events(), "Sub-assembly BOM replaced")
		self.assertIn(f"{old_child} → {new_child}", event["detail"])

	def test_superseded_and_restored_revisions_get_a_comment(self):
		design = make_mapped_design()
		revision = frappe.get_doc("BOM Creator", design.make_new_revision())
		revision.submit()

		self.assertIn(f"Superseded by revision 2 ({revision.name})", get_comments(design.name))

		revision.cancel()
		self.assertIn(f"Revision 2 ({revision.name}) was cancelled", get_comments(design.name))

	def test_design_history_lists_revisions_part_changes_and_boms(self):
		design = make_mapped_design()
		revision = frappe.get_doc("BOM Creator", design.make_new_revision())
		get_part(revision, "BOLT-M6", parent="FRAME-ASM").qty = 6
		revision.save(ignore_version=False)
		revision.docstatus = 1
		revision.save(ignore_version=False)
		boms = make_boms(revision)

		history = get_design_history(design.name)

		self.assertEqual([row["name"] for row in history["revisions"]], [revision.name, design.name])
		self.assertEqual(
			sorted(row["name"] for row in history["revisions"][0]["boms"]), sorted(boms.values())
		)
		titles = [event["title"] for event in history["events"]]
		self.assertIn(f"Revision 2 created from {design.name}", titles)
		self.assertIn("Revision 2 submitted", titles)
		self.assertIn(f"{design.name} superseded by {revision.name}", titles)
		self.assertEqual(titles.count("BOM created"), len(boms))
		self.assertIn("Bolt M6", get_event(history["events"], "Parts changed")["detail"])

	def test_child_bom_tree_flags_a_sub_assembly_with_a_newer_default_bom(self):
		old_child, new_child, parent = make_assembly_with_two_child_boms()
		frappe.get_doc("BOM", new_child).update({"is_default": 1}).save()

		rows = ChildBOMTree(parent).get()

		self.assertEqual(len(rows), 1)
		self.assertEqual(rows[0]["bom"], old_child)
		self.assertTrue(rows[0]["outdated"])
		self.assertEqual(rows[0]["default_bom"], new_child)

	def test_history_needs_read_permission(self):
		_old_child, _new_child, parent = make_assembly_with_two_child_boms()
		frappe.set_user(make_user_without_roles())
		try:
			self.assertRaises(frappe.PermissionError, get_bom_history, parent)
		finally:
			frappe.set_user("Administrator")


def make_assembly_with_two_child_boms() -> tuple[str, str, str]:
	for item_code in ("_Test History Part", "_Test History Child", "_Test History Parent"):
		make_item(item_code, {"is_stock_item": 1})

	old_child = make_test_bom("_Test History Child", 1, {"_Test History Part": 1})
	new_child = make_test_bom("_Test History Child", 1, {"_Test History Part": 2})
	parent = make_test_bom(
		"_Test History Parent", 1, {"_Test History Child": 1}, {"_Test History Child": old_child}
	)
	return old_child, new_child, parent


def get_last_version(doctype: str, name: str) -> dict:
	data = frappe.get_all(
		"Version",
		filters={"ref_doctype": doctype, "docname": name},
		pluck="data",
		order_by="creation desc",
		limit=1,
	)
	return json.loads(data[0])


def get_comments(name: str) -> str:
	return " ".join(
		frappe.get_all(
			"Comment",
			filters={"reference_doctype": "BOM Creator", "reference_name": name, "comment_type": "Info"},
			pluck="content",
		)
	)


def get_event(events: list[dict], title: str) -> dict:
	return next(event for event in events if event["title"] == title)


def make_user_without_roles() -> str:
	user = "test_bom_history_reader@example.com"
	if not frappe.db.exists("User", user):
		frappe.get_doc(
			{"doctype": "User", "email": user, "first_name": "History", "send_welcome_email": 0}
		).insert()
	return user
