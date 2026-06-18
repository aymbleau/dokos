# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

# @dokos
import frappe

from erpnext.manufacturing.doctype.production_plan.test_production_plan import make_bom
from erpnext.manufacturing.doctype.work_order.test_work_order import make_wo_order_test_record
from erpnext.manufacturing.page.bom_definition_vs_actual.bom_definition_vs_actual import (
	get_actual_children,
	get_actual_summary,
	get_definition_children,
)
from erpnext.stock.doctype.item.test_item import make_item
from erpnext.tests.utils import ERPNextTestSuite


class TestBOMDefinitionVsActual(ERPNextTestSuite):
	def setUp(self):
		props = {"is_stock_item": 1, "stock_uom": "Nos", "valuation_rate": 100}
		self.raw1 = make_item(properties=props).name
		self.raw2 = make_item(properties=props).name
		self.raw3 = make_item(properties=props).name
		self.extra = make_item(properties=props).name
		self.sub_item = make_item(properties={"is_stock_item": 1, "stock_uom": "Nos"}).name
		self.fg_item = make_item(properties={"is_stock_item": 1, "stock_uom": "Nos"}).name

		# Two-level BOM: sub-assembly (raw1, raw2) used inside the parent alongside raw3.
		self.sub_bom = make_bom(item=self.sub_item, raw_materials=[self.raw1, self.raw2], rm_qty=2)
		self.parent_bom = make_bom(item=self.fg_item, raw_materials=[self.sub_item, self.raw3], rm_qty=1)

	# ----- definition tree (left) -------------------------------------------------

	def test_top_level_branches_and_leaves(self):
		nodes = {n["item_code"]: n for n in get_definition_children(parent=self.parent_bom.name)}

		# The sub-assembly is an expandable branch keyed by its sub-BOM name.
		self.assertTrue(nodes[self.sub_item]["expandable"])
		self.assertTrue(nodes[self.sub_item]["value"].startswith(f"{self.sub_bom.name}::"))

		# A plain raw material is a non-expandable leaf (value carries no sub-BOM).
		self.assertFalse(nodes[self.raw3]["expandable"])
		self.assertNotIn("::", nodes[self.raw3]["value"])

	def test_expanding_sub_assembly_returns_its_raw_materials(self):
		nodes = {n["item_code"]: n for n in get_definition_children(parent=self.parent_bom.name)}
		children = get_definition_children(parent=nodes[self.sub_item]["value"])

		self.assertEqual({n["item_code"] for n in children}, {self.raw1, self.raw2})
		self.assertTrue(all(not n["expandable"] for n in children))

	def test_empty_parent_returns_no_children(self):
		self.assertEqual(get_definition_children(parent=None), [])

	# ----- actual tree (right) ----------------------------------------------------

	def _engineer_wo(self, production_item, qty, consumed, extra=None):
		"""Submit a Work Order and force deterministic consumed quantities on its items."""
		wo = make_wo_order_test_record(production_item=production_item, qty=qty, stock_uom="Nos")
		frappe.db.set_value("Work Order", wo.name, {"status": "Completed", "produced_qty": qty})
		for row in wo.required_items:
			if row.item_code in consumed:
				frappe.db.set_value("Work Order Item", row.name, {"consumed_qty": consumed[row.item_code]})
		if extra:
			item_code, ext_qty = extra
			frappe.get_doc(
				{
					"doctype": "Work Order Item",
					"parent": wo.name,
					"parenttype": "Work Order",
					"parentfield": "required_items",
					"item_code": item_code,
					"item_name": item_code,
					"required_qty": 0,
					"consumed_qty": ext_qty,
					"is_additional_item": 1,
					"stock_uom": "Nos",
				}
			).insert(ignore_permissions=True)
		return wo

	def _make_production(self):
		# Parent level: everything to plan, plus one added item.
		self._engineer_wo(self.fg_item, 5, {self.sub_item: 5, self.raw3: 5}, extra=(self.extra, 2))
		# Sub-assembly level: raw1 over-consumed, raw2 not used.
		self._engineer_wo(self.sub_item, 5, {self.raw1: 12, self.raw2: 0})

	def test_actual_top_level_nodes(self):
		self._make_production()
		nodes = {
			n["item_code"]: n
			for n in get_actual_children(parent=self.parent_bom.name, company="_Test Company")
		}

		# Sub-assembly stays an expandable branch keyed by its sub-BOM.
		self.assertTrue(nodes[self.sub_item]["expandable"])
		self.assertTrue(nodes[self.sub_item]["value"].startswith(f"{self.sub_bom.name}::"))
		self.assertEqual(nodes[self.sub_item]["status"], "Match")

		self.assertEqual(nodes[self.raw3]["status"], "Match")
		self.assertEqual(nodes[self.extra]["status"], "Added (not in BOM)")

	def test_actual_drilldown_into_sub_assembly(self):
		self._make_production()
		nodes = {
			n["item_code"]: n
			for n in get_actual_children(parent=self.parent_bom.name, company="_Test Company")
		}
		children = {
			n["item_code"]: n
			for n in get_actual_children(parent=nodes[self.sub_item]["value"], company="_Test Company")
		}

		self.assertEqual(children[self.raw1]["status"], "Over-consumed")
		self.assertEqual(children[self.raw1]["deviation_qty"], 2)
		self.assertEqual(children[self.raw2]["status"], "Not used")
		self.assertTrue(all(not c["expandable"] for c in children.values()))

	def test_actual_sums_across_work_orders(self):
		# Two parent Work Orders, each requiring 5 sub-assemblies and consuming 6.
		self._engineer_wo(self.fg_item, 5, {self.sub_item: 6, self.raw3: 5})
		self._engineer_wo(self.fg_item, 5, {self.sub_item: 6, self.raw3: 5})

		nodes = {
			n["item_code"]: n
			for n in get_actual_children(parent=self.parent_bom.name, company="_Test Company")
		}

		# required 5+5=10, net consumed 6+6=12 -> over-consumed by 2 across the two work orders.
		self.assertEqual(nodes[self.sub_item]["required_qty"], 10)
		self.assertEqual(nodes[self.sub_item]["net_consumed_qty"], 12)
		self.assertEqual(nodes[self.sub_item]["deviation_qty"], 2)
		self.assertEqual(nodes[self.sub_item]["status"], "Over-consumed")

	def test_actual_summary_rollup(self):
		self._make_production()
		summary = get_actual_summary(bom_no=self.parent_bom.name, company="_Test Company")

		self.assertEqual(summary["production_item"], self.fg_item)
		self.assertEqual(summary["work_orders"], 1)  # one parent Work Order used this BOM
		# Parent level: sub_item + raw3 both Match, plus the added extra.
		self.assertEqual(summary["counts"].get("Added (not in BOM)"), 1)
		self.assertEqual(summary["counts"].get("Match"), 2)
