# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

# @dokos
import frappe
from frappe.utils import add_months, nowdate

from erpnext.manufacturing.report.non_quality_cost.non_quality_cost import (
	execute,
	get_period,
	get_warehouses,
)
from erpnext.stock.doctype.item.test_item import make_item
from erpnext.stock.doctype.stock_entry.stock_entry_utils import make_stock_entry
from erpnext.tests.utils import ERPNextTestSuite

SCRAP = "_Test Scrap Warehouse - _TC"


class TestNonQualityCost(ERPNextTestSuite):
	def test_aggregates_scrap_value_by_period(self):
		item = make_item(properties={"is_stock_item": 1, "valuation_rate": 100}).name
		make_stock_entry(item_code=item, target=SCRAP, qty=3, basic_rate=100, purpose="Material Receipt")

		data = execute(
			{
				"company": "_Test Company",
				"warehouse": SCRAP,
				"from_date": add_months(nowdate(), -1),
				"to_date": nowdate(),
				"range": "Monthly",
			}
		)[1]

		row = next(r for r in data if r["item_code"] == item)
		self.assertEqual(row["qty"], 3)
		self.assertEqual(row["value"], 300)

	def test_get_period_buckets(self):
		# Stable sort keys keep periods ordered; labels are human-readable.
		self.assertEqual(get_period("2026-09-19", "Daily")[0], "2026-09-19")
		self.assertEqual(get_period("2026-09-19", "Monthly")[0], "2026-09-01")
		self.assertEqual(get_period("2026-09-19", "Yearly"), ("2026", "2026"))
		# 2026-09-19 is a Saturday -> week starts Monday 2026-09-14.
		self.assertEqual(get_period("2026-09-19", "Weekly")[0], "2026-09-14")

	def test_requires_warehouse_or_company_default(self):
		previous = frappe.db.get_value("Company", "_Test Company", "default_scrap_warehouse")
		frappe.db.set_value("Company", "_Test Company", "default_scrap_warehouse", None)
		try:
			self.assertRaises(frappe.ValidationError, get_warehouses, frappe._dict(company="_Test Company"))
		finally:
			frappe.db.set_value("Company", "_Test Company", "default_scrap_warehouse", previous)
