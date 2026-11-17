# Copyright (c) 2026, Dokos SAS and Contributors
# See license.txt

from unittest.mock import patch

import frappe
from frappe.utils import add_days, now_datetime

from erpnext.manufacturing.doctype.engineering_change.services.bom_revisions import BOMRevisionService
from erpnext.manufacturing.doctype.production_plan.test_production_plan import make_bom
from erpnext.manufacturing.doctype.work_order.test_work_order import make_wo_order_test_record
from erpnext.stock.doctype.item.test_item import make_item
from erpnext.tests.permission_test_utils import as_user, make_fenced_user
from erpnext.tests.utils import ERPNextTestSuite


class TestEngineeringChange(ERPNextTestSuite):
	"""Tree: top -> middle -> sub, where sub uses `old_part`. Replacing `old_part`
	revises sub, then middle, then top."""

	def setUp(self):
		for code in ("old_part", "new_part", "sub", "middle", "top"):
			make_item(f"EC {code}", {"valuation_rate": 10})
		self.old_part, self.new_part, self.sub, self.middle, self.top = (
			f"EC {code}" for code in ("old_part", "new_part", "sub", "middle", "top")
		)
		self.sub_bom = make_bom(item=self.sub, raw_materials=[self.old_part]).name
		self.middle_bom = make_bom(item=self.middle, raw_materials=[self.sub]).name
		self.top_bom = make_bom(item=self.top, raw_materials=[self.middle]).name

	def make_change(self, **values):
		doc = frappe.new_doc("Engineering Change")
		doc.update(
			{
				"change_type": "Replace Component",
				"reason": "Supplier discontinued the part",
				"requested_by": "Administrator",
				"current_bom": self.sub_bom,
				"component": self.old_part,
				"new_component": self.new_part,
				**values,
			}
		)
		return doc.insert()

	def test_preview_lists_all_ancestors_children_first(self):
		doc = self.make_change()
		self.assertEqual([row.bom for row in doc.affected_parents], [self.middle_bom, self.top_bom])
		self.assertFalse(any(row.new_bom for row in doc.affected_parents))

	def test_validation_creates_nothing(self):
		boms_before = frappe.db.count("BOM")
		self.make_change()
		self.assertEqual(frappe.db.count("BOM"), boms_before)

	def test_replace_component_revises_the_whole_chain(self):
		doc = self.make_change()
		doc.submit()
		doc.reload()

		self.assertEqual(doc.execution_status, "Applied")
		new_sub = frappe.get_doc("BOM", doc.new_bom)
		self.assertEqual([row.item_code for row in new_sub.items], [self.new_part])

		new_middle, new_top = (frappe.get_doc("BOM", row.new_bom) for row in doc.affected_parents)
		self.assertEqual(new_middle.items[0].bom_no, new_sub.name)
		self.assertEqual(new_top.items[0].bom_no, new_middle.name)
		self.assertTrue(all(bom.docstatus == 1 for bom in (new_sub, new_middle, new_top)))

	def test_old_boms_are_untouched(self):
		doc = self.make_change()
		doc.submit()

		self.assertEqual(frappe.get_doc("BOM", self.sub_bom).items[0].item_code, self.old_part)
		self.assertEqual(frappe.get_doc("BOM", self.middle_bom).items[0].bom_no, self.sub_bom)
		self.assertEqual(frappe.get_doc("BOM", self.top_bom).items[0].bom_no, self.middle_bom)
		for bom in (self.sub_bom, self.middle_bom, self.top_bom):
			self.assertEqual(frappe.db.get_value("BOM", bom, ["docstatus", "is_active"]), (1, 1))

	def test_new_boms_become_default_by_option(self):
		doc = self.make_change(make_new_boms_default=1)
		doc.submit()
		doc.reload()
		self.assertEqual(
			frappe.db.get_value("Item", self.top, "default_bom"), doc.affected_parents[1].new_bom
		)
		self.assertEqual(frappe.db.get_value("BOM", self.top_bom, "is_default"), 0)

	def test_new_boms_stay_secondary_without_the_option(self):
		doc = self.make_change(make_new_boms_default=0)
		doc.submit()
		doc.reload()
		self.assertEqual(frappe.db.get_value("Item", self.top, "default_bom"), self.top_bom)
		self.assertEqual(frappe.db.get_value("BOM", doc.affected_parents[1].new_bom, "is_default"), 0)

	def test_replace_bom_revises_parents(self):
		new_sub = make_bom(item=self.sub, raw_materials=[self.new_part], do_not_submit=True)
		new_sub.is_default = 0
		new_sub.submit()

		doc = self.make_change(
			change_type="Replace BOM", new_bom=new_sub.name, component=None, new_component=None
		)
		doc.submit()
		doc.reload()

		new_middle = frappe.get_doc("BOM", doc.affected_parents[0].new_bom)
		self.assertEqual(new_middle.items[0].bom_no, new_sub.name)
		self.assertEqual(doc.new_bom, new_sub.name)

	def test_replace_bom_rejects_another_item(self):
		other = make_bom(item=self.middle, raw_materials=[self.new_part])
		with self.assertRaises(frappe.ValidationError):
			self.make_change(
				change_type="Replace BOM", new_bom=other.name, component=None, new_component=None
			)

	def test_component_must_be_in_the_bom(self):
		with self.assertRaises(frappe.ValidationError):
			self.make_change(component=self.sub)

	def test_draft_work_orders_are_updated_on_request(self):
		draft = make_wo_order_test_record(
			production_item=self.middle, bom_no=self.middle_bom, do_not_submit=True
		)
		doc = self.make_change(update_draft_work_orders=1)
		self.assertEqual([row.work_order for row in doc.affected_work_orders], [draft.name])

		doc.submit()
		doc.reload()
		new_middle = doc.affected_parents[0].new_bom
		self.assertEqual(doc.affected_work_orders[0].outcome, "Updated")
		self.assertEqual(frappe.db.get_value("Work Order", draft.name, "bom_no"), new_middle)

	def test_work_orders_are_left_alone_by_default(self):
		draft = make_wo_order_test_record(
			production_item=self.middle, bom_no=self.middle_bom, do_not_submit=True
		)
		doc = self.make_change()
		doc.submit()
		doc.reload()
		self.assertEqual(doc.affected_work_orders[0].outcome, "Left Unchanged")
		self.assertEqual(frappe.db.get_value("Work Order", draft.name, "bom_no"), self.middle_bom)

	def test_submitted_work_orders_are_listed_but_never_changed(self):
		submitted = make_wo_order_test_record(production_item=self.middle, bom_no=self.middle_bom)
		doc = self.make_change(update_draft_work_orders=1)
		doc.submit()
		doc.reload()
		self.assertEqual(doc.affected_work_orders[0].work_order, submitted.name)
		self.assertEqual(doc.affected_work_orders[0].outcome, "Left Unchanged")
		self.assertEqual(frappe.db.get_value("Work Order", submitted.name, "bom_no"), self.middle_bom)

	def test_work_orders_before_the_effective_date_are_left_alone(self):
		draft = make_wo_order_test_record(
			production_item=self.middle,
			bom_no=self.middle_bom,
			do_not_submit=True,
			planned_start_date=now_datetime(),
		)
		doc = self.make_change(update_draft_work_orders=1, effective_date=add_days(now_datetime(), 10))
		doc.submit()
		doc.reload()
		self.assertEqual(doc.affected_work_orders[0].outcome, "Left Unchanged")
		self.assertEqual(frappe.db.get_value("Work Order", draft.name, "bom_no"), self.middle_bom)

	def test_approval_is_refused_without_manager_role(self):
		doc = self.make_change()
		user = make_fenced_user("ec_requester@example.com", ["Manufacturing User"])
		with as_user(user), self.assertRaises(frappe.PermissionError):
			frappe.get_doc("Engineering Change", doc.name).submit()

		self.assertEqual(frappe.db.get_value("Engineering Change", doc.name, "docstatus"), 0)
		self.assertEqual(frappe.db.count("BOM", {"item": self.middle}), 1)

	def test_failed_change_resumes_without_duplicating_boms(self):
		doc = self.make_change()
		real_revise_parent = BOMRevisionService.revise_parent
		calls = []

		def fail_on_second_parent(service, bom, new_by_old):
			calls.append(bom)
			if len(calls) == 2:
				frappe.throw("boom")
			return real_revise_parent(service, bom, new_by_old)

		with patch.object(BOMRevisionService, "revise_parent", fail_on_second_parent):
			doc.submit()
		doc.reload()
		self.assertEqual(doc.execution_status, "Failed")
		self.assertTrue(doc.affected_parents[0].new_bom)
		self.assertFalse(doc.affected_parents[1].new_bom)

		doc.retry()
		doc.reload()
		self.assertEqual(doc.execution_status, "Applied")
		self.assertTrue(all(row.new_bom for row in doc.affected_parents))
		self.assertEqual(frappe.db.count("BOM", {"item": self.middle, "docstatus": 1}), 2)
		self.assertEqual(frappe.db.count("BOM", {"item": self.top, "docstatus": 1}), 2)

	def test_applied_change_cannot_be_cancelled(self):
		doc = self.make_change()
		doc.submit()
		with self.assertRaises(frappe.ValidationError):
			doc.reload().cancel()
