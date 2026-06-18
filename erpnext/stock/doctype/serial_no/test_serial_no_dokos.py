# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

# @dokos
import frappe

from erpnext.manufacturing.doctype.production_plan.test_production_plan import make_bom
from erpnext.manufacturing.doctype.work_order.test_work_order import make_wo_order_test_record
from erpnext.manufacturing.doctype.work_order.work_order import make_stock_entry as make_wo_stock_entry
from erpnext.stock.doctype.item.test_item import make_item
from erpnext.stock.doctype.serial_no.serial_no_dokos import (
	assemble_components,
	get_serial_passport,
)
from erpnext.stock.doctype.stock_entry.stock_entry_utils import make_stock_entry
from erpnext.tests.utils import ERPNextTestSuite


class TestSerialPassport(ERPNextTestSuite):
	def test_assemble_components_from_bundle(self):
		rows = [
			{
				"item_code": "BAT",
				"item_name": "Battery",
				"qty": 2,
				"serial_and_batch_bundle": "BUNDLE-1",
			}
		]
		entries = {"BUNDLE-1": [{"serial_no": "SN1", "qty": -1}, {"serial_no": "SN2", "qty": -1}]}

		components = assemble_components(rows, entries)
		self.assertEqual([c["serial_no"] for c in components], ["SN1", "SN2"])
		self.assertTrue(all(c["item_code"] == "BAT" and c["qty"] == 1 for c in components))

	def test_assemble_components_legacy_serial_field(self):
		rows = [{"item_code": "MOT", "item_name": "Motor", "qty": 2, "serial_no": "M1\nM2"}]
		components = assemble_components(rows, {})
		self.assertEqual([c["serial_no"] for c in components], ["M1", "M2"])

	def test_assemble_components_plain_qty(self):
		rows = [{"item_code": "BOLT", "item_name": "Bolt", "qty": 6}]
		components = assemble_components(rows, {})
		self.assertEqual(len(components), 1)
		self.assertIsNone(components[0]["serial_no"])
		self.assertEqual(components[0]["qty"], 6)

	def test_passport_header_without_work_order(self):
		item = make_item(
			properties={"is_stock_item": 1, "has_serial_no": 1, "serial_no_series": "PASS-.####"}
		).name
		make_stock_entry(
			item_code=item, target="Stores - _TC", qty=1, basic_rate=10, purpose="Material Receipt"
		)
		serial = frappe.get_all("Serial No", filters={"item_code": item}, pluck="name")[0]

		passport = get_serial_passport(serial)
		self.assertEqual(passport["serial_no"], serial)
		self.assertEqual(passport["item_code"], item)
		self.assertEqual(passport["components"], [])

	def test_passport_lists_consumed_component_serials(self):
		component = make_item(
			properties={
				"is_stock_item": 1,
				"has_serial_no": 1,
				"serial_no_series": "PASS-BAT-.####",
				"valuation_rate": 500,
			}
		).name
		product = make_item(
			properties={"is_stock_item": 1, "has_serial_no": 1, "serial_no_series": "PASS-PRD-.####"}
		).name
		bom = make_bom(item=product, quantity=1, raw_materials=[component], rm_qty=1)
		make_stock_entry(
			item_code=component, target="Stores - _TC", qty=1, basic_rate=500, purpose="Material Receipt"
		)
		component_serial = frappe.get_all("Serial No", filters={"item_code": component}, pluck="name")[0]

		wo = make_wo_order_test_record(
			production_item=product,
			bom_no=bom.name,
			qty=1,
			source_warehouse="Stores - _TC",
			skip_transfer=1,
		)
		manufacture = frappe.get_doc(make_wo_stock_entry(wo.name, "Manufacture", 1))
		manufacture.insert()
		manufacture.submit()

		product_serial = frappe.get_all("Serial No", filters={"item_code": product}, pluck="name")[0]
		passport = get_serial_passport(product_serial)

		self.assertEqual(passport["work_order"], wo.name)
		self.assertEqual(
			[(c["item_code"], c["serial_no"]) for c in passport["components"]],
			[(component, component_serial)],
		)
