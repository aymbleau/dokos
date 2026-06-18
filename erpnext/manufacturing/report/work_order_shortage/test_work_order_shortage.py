# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

# @dokos
from frappe.utils import add_days, nowdate

from erpnext.manufacturing.doctype.production_plan.test_production_plan import make_bom
from erpnext.manufacturing.doctype.work_order.test_work_order import make_wo_order_test_record
from erpnext.manufacturing.report.work_order_shortage.work_order_shortage import (
	execute as work_order_shortage,
)
from erpnext.stock.doctype.item.test_item import make_item
from erpnext.tests.utils import ERPNextTestSuite

SOURCE_WAREHOUSE = "_Test Warehouse - _TC"


class TestWorkOrderShortage(ERPNextTestSuite):
	def setUp(self):
		# One component stocked at 60, consumed 5 per finished good.
		self.rm_item = make_item(
			properties={
				"is_stock_item": 1,
				"valuation_rate": 100,
				"opening_stock": 60,
				"item_defaults": [{"company": "_Test Company", "default_warehouse": SOURCE_WAREHOUSE}],
			}
		).name
		self.fg_item = make_item(properties={"is_stock_item": 1}).name
		self.bom = make_bom(item=self.fg_item, quantity=1, raw_materials=[self.rm_item], rm_qty=5)

		# Two orders for 10 FG each => 50 required each. Earlier one drains the stock.
		self.wo_early = make_wo_order_test_record(
			production_item=self.fg_item,
			bom_no=self.bom.name,
			qty=10,
			source_warehouse=SOURCE_WAREHOUSE,
			planned_start_date=add_days(nowdate(), 1),
			skip_transfer=1,
		)
		self.wo_late = make_wo_order_test_record(
			production_item=self.fg_item,
			bom_no=self.bom.name,
			qty=10,
			source_warehouse=SOURCE_WAREHOUSE,
			planned_start_date=add_days(nowdate(), 3),
			skip_transfer=1,
		)

	def test_time_phased_shortage(self):
		rows = work_order_shortage(
			filters={
				"company": "_Test Company",
				"from_date": nowdate(),
				"to_date": add_days(nowdate(), 7),
			}
		)[1]

		by_wo = {row["work_order"]: row for row in rows if row["item_code"] == self.rm_item}

		# Earlier order is fully covered (60 on hand >= 50 required) => no shortage row.
		self.assertNotIn(self.wo_early.name, by_wo)

		# Later order sees only the 10 left after the earlier order consumed 50.
		late = by_wo[self.wo_late.name]
		self.assertEqual(late["required_qty"], 50)
		self.assertEqual(late["available_qty"], 10)
		self.assertEqual(late["shortage_qty"], 40)

	def test_show_all_includes_covered_order(self):
		rows = work_order_shortage(
			filters={
				"company": "_Test Company",
				"from_date": nowdate(),
				"to_date": add_days(nowdate(), 7),
				"show_all": 1,
			}
		)[1]

		covered = next(
			row
			for row in rows
			if row["work_order"] == self.wo_early.name and row["item_code"] == self.rm_item
		)
		self.assertEqual(covered["shortage_qty"], 0)
