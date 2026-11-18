# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

from unittest.mock import patch

import frappe
from frappe.utils.logging import get_log_db

from erpnext.manufacturing.bom_history.api import get_bom_history
from erpnext.manufacturing.bom_history.test_bom_history import make_assembly_with_two_child_boms
from erpnext.manufacturing.doctype.bom_creator.test_bom_creator import (
	BICYCLE_LINKS,
	BICYCLE_PRODUCTS,
	make_boms,
	make_mapped_design,
	make_step_file,
)
from erpnext.manufacturing.doctype.bom_engineering_change import tracker
from erpnext.manufacturing.doctype.bom_update_tool.bom_update_tool import enqueue_replace_bom
from erpnext.tests.utils import ERPNextTestSuite


class TestBOMEngineeringChange(ERPNextTestSuite):
	def test_new_revision_opens_a_change_and_logs_each_real_part_change(self):
		design = make_mapped_design()
		revision = frappe.get_doc("BOM Creator", design.make_new_revision())
		change = get_change(revision.name)

		self.assertEqual(change.status, "Open")
		self.assertEqual(change.from_bom_creator, design.name)
		self.assertEqual(get_event_types(change), ["Revision Created"])

		revision.design_file = make_step_file(BICYCLE_PRODUCTS, get_links_with_six_bolts())
		revision.save()
		revision.save()

		change = get_change(revision.name)
		self.assertEqual(get_event_types(change).count("Parts Changed"), 1)
		self.assertEqual(
			[(row.change_type, row.part_number, row.qty_before, row.qty_after) for row in change.parts],
			[("Quantity Changed", "BOLT-M6", 4, 6)],
		)

	def test_submit_and_bom_creation_are_logged(self):
		design = make_mapped_design()
		revision = frappe.get_doc("BOM Creator", design.make_new_revision())
		revision.remarks = "Stronger bolts"
		revision.submit()

		change = get_change(revision.name)
		self.assertEqual(change.status, "Approved")
		self.assertEqual(change.reason, "Stronger bolts")
		self.assertIn("Previous Revision Superseded", get_event_types(change))
		self.assertNotIn("Workflow Transition", get_event_types(change))

		boms = make_boms(revision)

		change = get_change(revision.name)
		self.assertEqual(change.status, "BOM Created")
		self.assertEqual(change.to_bom, boms[revision.item_code])
		self.assertEqual(get_event_types(change).count("BOM Created"), len(boms))
		self.assertIn("Default BOM Changed", get_event_types(change))

	def test_replacement_without_design_is_tracked_with_its_impacts(self):
		old_child, new_child, parent = make_assembly_with_two_child_boms()

		log = enqueue_replace_bom(boms=frappe._dict(current_bom=old_child, new_bom=new_child))

		change = frappe.get_doc("BOM Engineering Change", {"to_bom": new_child})
		self.assertEqual(change.status, "Rolled Out")
		self.assertEqual(change.from_bom, old_child)
		self.assertEqual(change.bom_update_log, log.name)
		self.assertEqual(change.open_work_orders, 0)
		self.assertEqual(
			[(row.parent_bom, row.old_child_bom, row.new_child_bom) for row in change.impacts],
			[(parent, old_child, new_child)],
		)
		self.assertIn("Replacement Completed", get_event_types(change))
		self.assertIn(change.name, [row.name for row in get_bom_history(parent)["changes"]])

	def test_a_tracking_error_never_stops_the_design(self):
		design = make_mapped_design()
		with patch.object(tracker, "get_design_change", side_effect=Exception("tracking failed")):
			revision = frappe.get_doc("BOM Creator", design.make_new_revision())
			revision.submit()

		self.assertEqual(revision.docstatus, 1)
		self.assertTrue(get_log_db().exists("Error Log", {"method": "BOM Engineering Change"}))


def get_links_with_six_bolts() -> list[tuple]:
	return [
		("FRAME-ASM", "BOLT-M6", 6) if link == ("FRAME-ASM", "BOLT-M6", 4) else link for link in BICYCLE_LINKS
	]


def get_change(design: str):
	return frappe.get_doc("BOM Engineering Change", {"to_bom_creator": design})


def get_event_types(change) -> list[str]:
	return [row.event_type for row in change.events]
