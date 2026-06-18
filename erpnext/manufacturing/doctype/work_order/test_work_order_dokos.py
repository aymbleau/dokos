# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

# @dokos
import frappe

from erpnext.manufacturing.doctype.production_plan.test_production_plan import make_bom
from erpnext.manufacturing.doctype.work_order.test_work_order import make_wo_order_test_record
from erpnext.manufacturing.doctype.work_order.work_order_dokos import (
	get_swappable_components,
	swap_component,
)
from erpnext.stock.doctype.item.test_item import make_item
from erpnext.stock.doctype.stock_entry.stock_entry_utils import make_stock_entry
from erpnext.tests.utils import ERPNextTestSuite

SOURCE = "Stores - _TC"
WIP = "_Test Warehouse - _TC"
REJECTED = "_Test Scrap Warehouse - _TC"


class TestWorkOrderComponentSwap(ERPNextTestSuite):
	def setUp(self):
		self.component = make_item(
			properties={
				"is_stock_item": 1,
				"has_serial_no": 1,
				"serial_no_series": "MIDI-BAT-.####",
				"valuation_rate": 500,
			}
		).name
		self.fg_item = make_item(properties={"is_stock_item": 1}).name
		self.bom = make_bom(item=self.fg_item, quantity=1, raw_materials=[self.component], rm_qty=1)

		# Receive two serials of the component into the source warehouse (auto-generated via series).
		make_stock_entry(
			item_code=self.component, target=SOURCE, qty=2, basic_rate=500, purpose="Material Receipt"
		)
		self.old_sn, self.new_sn = sorted(
			frappe.get_all("Serial No", filters={"item_code": self.component}, pluck="name")
		)

		self.wo = make_wo_order_test_record(
			production_item=self.fg_item,
			bom_no=self.bom.name,
			qty=1,
			wip_warehouse=WIP,
			source_warehouse=SOURCE,
		)

		# Transfer the (soon-to-be-defective) serial into WIP, as if issued for assembly.
		make_stock_entry(
			item_code=self.component,
			source=SOURCE,
			target=WIP,
			qty=1,
			serial_no=[self.old_sn],
			purpose="Material Transfer",
		)

	def test_get_swappable_components_lists_serialized_item(self):
		components = get_swappable_components(self.wo.name)
		self.assertEqual([c["item_code"] for c in components], [self.component])

	def test_swap_moves_serials_atomically(self):
		se_name = swap_component(
			work_order=self.wo.name,
			item_code=self.component,
			old_serial_no=self.old_sn,
			new_serial_no=self.new_sn,
			rejected_warehouse=REJECTED,
			source_warehouse=SOURCE,
			reason="Defective battery",
		)

		se = frappe.get_doc("Stock Entry", se_name)
		self.assertEqual(se.docstatus, 1)
		self.assertEqual(se.purpose, "Material Transfer")
		self.assertEqual(len(se.items), 2)

		# Defective serial parked in quarantine, replacement now in WIP.
		self.assertEqual(frappe.db.get_value("Serial No", self.old_sn, "warehouse"), REJECTED)
		self.assertEqual(frappe.db.get_value("Serial No", self.new_sn, "warehouse"), WIP)

	def test_swap_rejects_identical_serials(self):
		self.assertRaises(
			frappe.ValidationError,
			swap_component,
			work_order=self.wo.name,
			item_code=self.component,
			old_serial_no=self.old_sn,
			new_serial_no=self.old_sn,
			rejected_warehouse=REJECTED,
		)
