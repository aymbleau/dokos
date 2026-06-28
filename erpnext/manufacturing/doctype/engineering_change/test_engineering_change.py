# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

# @dokos
import frappe

from erpnext.manufacturing.doctype.production_plan.test_production_plan import make_bom
from erpnext.manufacturing.doctype.work_order.test_work_order import make_wo_order_test_record
from erpnext.stock.doctype.item.test_item import make_item
from erpnext.tests.utils import ERPNextTestSuite

SOURCE = "Stores - _TC"


def _component(rate=10):
	return make_item(properties={"is_stock_item": 1, "valuation_rate": rate}).name


class TestEngineeringChange(ERPNextTestSuite):
	def setUp(self):
		self.comp_a = _component()
		self.comp_b = _component()
		self.fg = make_item(properties={"is_stock_item": 1}).name
		self.bom_old = make_bom(item=self.fg, quantity=1, raw_materials=[self.comp_a], rm_qty=1)
		self.bom_new = make_bom(item=self.fg, quantity=1, raw_materials=[self.comp_b], rm_qty=1)

	def _make_ec(self, **overrides):
		doc = frappe.get_doc(
			{
				"doctype": "Engineering Change",
				"change_type": "Component Substitution",
				"item_code": self.fg,
				"bom": self.bom_old.name,
				"new_bom": self.bom_new.name,
				"current_item": self.comp_a,
				"new_item": self.comp_b,
				"reason": "Supplier change",
				"apply_to_work_orders": 1,
				**overrides,
			}
		)
		doc.insert()
		return doc

	def test_apply_replaces_bom_and_swaps_work_order_component(self):
		wo = make_wo_order_test_record(
			production_item=self.fg,
			bom_no=self.bom_old.name,
			qty=1,
			source_warehouse=SOURCE,
			skip_transfer=1,
		)
		self.assertEqual({d.item_code for d in wo.required_items}, {self.comp_a})

		ec = self._make_ec()
		ec.submit()
		self.assertEqual(ec.status, "Approved")

		log_name = ec.apply()
		ec.reload()

		self.assertEqual(ec.status, "Applied")
		self.assertEqual(ec.bom_update_log, log_name)
		self.assertTrue(frappe.db.exists("BOM Update Log", log_name))

		wo.reload()
		self.assertEqual({d.item_code for d in wo.required_items}, {self.comp_b})
		self.assertIn(wo.name, ec.patched_work_orders)

	def test_automated_bom_duplication_and_substitution(self):
		ec = frappe.get_doc(
			{
				"doctype": "Engineering Change",
				"change_type": "Component Substitution",
				"bom": self.bom_old.name,
				"current_item": self.comp_a,
				"new_item": self.comp_b,
				"reason": "Automatic replacement test",
				"apply_to_work_orders": 0,
			}
		)
		ec.insert()
		ec.reload()

		# Upon insert / validate, new_bom should be automatically created and set!
		self.assertTrue(ec.new_bom)
		self.assertNotEqual(ec.bom, ec.new_bom)

		new_bom_doc = frappe.get_doc("BOM", ec.new_bom)
		self.assertEqual(new_bom_doc.item, self.fg)
		# Verify that the old component was replaced by the new component in the new BOM items
		self.assertEqual({d.item_code for d in new_bom_doc.items}, {self.comp_b})

	def test_apply_requires_approval(self):
		ec = self._make_ec()
		self.assertRaises(frappe.ValidationError, ec.apply)

	def test_double_apply_is_blocked(self):
		ec = self._make_ec(apply_to_work_orders=0)
		ec.submit()
		ec.apply()
		ec.reload()
		self.assertRaises(frappe.ValidationError, ec.apply)

	def test_new_bom_must_belong_to_item(self):
		other_fg = make_item(properties={"is_stock_item": 1}).name
		other_bom = make_bom(item=other_fg, quantity=1, raw_materials=[self.comp_a], rm_qty=1)

		ec = frappe.get_doc(
			{
				"doctype": "Engineering Change",
				"item_code": self.fg,
				"bom": self.bom_old.name,
				"new_bom": other_bom.name,
				"current_item": self.comp_a,
				"new_item": self.comp_b,
				"reason": "Wrong BOM",
			}
		)
		self.assertRaises(frappe.ValidationError, ec.insert)
