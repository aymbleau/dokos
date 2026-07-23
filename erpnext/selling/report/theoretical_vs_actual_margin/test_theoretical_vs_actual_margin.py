# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

"""Tests for the Theoretical vs Actual Margin report (@dokos #666).

Every scenario filters the report on its own Sales Invoice so the assertions
stay independent from other documents present on the site (delta principle).
"""

import frappe
from frappe.utils import flt, nowdate

from erpnext.selling.report.theoretical_vs_actual_margin.theoretical_vs_actual_margin import (
	execute,
)
from erpnext.stock.doctype.item.test_item import make_item
from erpnext.stock.doctype.stock_entry.stock_entry_utils import make_stock_entry
from erpnext.tests.utils import ERPNextTestSuite

COMPANY = "_Test Company"
WAREHOUSE = "_Test Warehouse - _TC"


class TestTheoreticalVsActualMargin(ERPNextTestSuite):
	def _run_report(self, **filters):
		base = {
			"company": COMPANY,
			"from_date": nowdate(),
			"to_date": nowdate(),
			"group_by": "Invoice Line",
		}
		base.update(filters)
		_columns, data = execute(frappe._dict(base))
		return data

	def _stocked_item(self, item_name, cost, qty=10):
		item = make_item(item_name, {"is_stock_item": 1})
		self._clear_stock(item.name)
		make_stock_entry(item_code=item.name, qty=qty, rate=cost, target=WAREHOUSE)
		return item

	def _clear_stock(self, item_code):
		actual_qty = frappe.db.get_value(
			"Bin", {"item_code": item_code, "warehouse": WAREHOUSE}, "actual_qty"
		)
		if flt(actual_qty) > 0:
			make_stock_entry(item_code=item_code, qty=actual_qty, source=WAREHOUSE)

	def test_zero_variance_when_actual_cost_matches_theoretical(self):
		from erpnext.accounts.doctype.sales_invoice.test_sales_invoice import create_sales_invoice

		item = self._stocked_item("_Test TvA Zero Variance Item", cost=100)
		si = create_sales_invoice(item=item.name, rate=300, qty=1, update_stock=1, warehouse=WAREHOUSE)

		data = self._run_report(sales_invoice=si.name)

		self.assertEqual(len(data), 1)
		row = data[0]
		self.assertAlmostEqual(row.theoretical_cost, 100, delta=0.01)
		self.assertAlmostEqual(row.theoretical_margin, 200, delta=0.01)
		self.assertAlmostEqual(row.actual_cost, 100, delta=0.01)
		self.assertAlmostEqual(row.actual_margin, 200, delta=0.01)
		self.assertAlmostEqual(row.variance, 0, delta=0.01)

	def test_variance_when_stock_is_replaced_at_higher_cost(self):
		from erpnext.selling.doctype.sales_order.sales_order import make_sales_invoice
		from erpnext.selling.doctype.sales_order.test_sales_order import make_sales_order

		item = self._stocked_item("_Test TvA Variance Item", cost=100)
		so = make_sales_order(item_code=item.name, qty=1, rate=300, warehouse=WAREHOUSE)
		self.assertAlmostEqual(so.items[0].unit_cost_price, 100, delta=0.01)

		# Replace the whole stock at a higher cost after the order was taken
		make_stock_entry(item_code=item.name, qty=10, source=WAREHOUSE)
		make_stock_entry(item_code=item.name, qty=10, rate=150, target=WAREHOUSE)

		si = make_sales_invoice(so.name)
		si.update_stock = 1
		si.insert()
		si.submit()

		data = self._run_report(sales_invoice=si.name)

		self.assertEqual(len(data), 1)
		row = data[0]
		self.assertEqual(row.sales_order, so.name)
		self.assertAlmostEqual(row.theoretical_margin, 200, delta=0.01)
		self.assertAlmostEqual(row.actual_cost, 150, delta=0.01)
		self.assertAlmostEqual(row.actual_margin, 150, delta=0.01)
		self.assertAlmostEqual(row.variance, -50, delta=0.01)
		self.assertAlmostEqual(row.variance_pct, -25, delta=0.1)

	def test_si_from_so_without_stock_update_gets_both_margins(self):
		from erpnext.selling.doctype.sales_order.sales_order import make_sales_invoice
		from erpnext.selling.doctype.sales_order.test_sales_order import make_sales_order

		item = self._stocked_item("_Test TvA No Stock Update Item", cost=100)
		so = make_sales_order(item_code=item.name, qty=2, rate=300, warehouse=WAREHOUSE)

		si = make_sales_invoice(so.name)
		si.insert()
		si.submit()

		data = self._run_report(sales_invoice=si.name)

		self.assertEqual(len(data), 1)
		row = data[0]
		# Theoretical side comes from the Sales Order snapshot
		self.assertAlmostEqual(row.theoretical_cost, 200, delta=0.01)
		self.assertAlmostEqual(row.theoretical_margin, 400, delta=0.01)
		# Actual side falls back to the stock valuation at posting date
		self.assertIsNotNone(row.actual_cost)
		self.assertAlmostEqual(row.actual_cost, 200, delta=0.01)
		self.assertAlmostEqual(row.variance, 0, delta=0.01)

	def test_group_by_item_aggregates_lines(self):
		from erpnext.accounts.doctype.sales_invoice.test_sales_invoice import create_sales_invoice

		item = self._stocked_item("_Test TvA Aggregate Item", cost=100)
		si = create_sales_invoice(
			item=item.name,
			rate=300,
			qty=1,
			update_stock=1,
			warehouse=WAREHOUSE,
			do_not_submit=True,
		)
		first = si.items[0]
		si.append(
			"items",
			{
				"item_code": item.name,
				"qty": 1,
				"rate": 200,
				"warehouse": WAREHOUSE,
				"income_account": first.income_account,
				"expense_account": first.expense_account,
				"cost_center": first.cost_center,
				"uom": first.uom,
				"stock_uom": first.stock_uom,
				"conversion_factor": 1,
			},
		)
		si.save()
		si.submit()

		data = self._run_report(sales_invoice=si.name, group_by="Item")

		self.assertEqual(len(data), 1)
		row = data[0]
		self.assertEqual(row.item_code, item.name)
		self.assertEqual(row.qty, 2)
		self.assertAlmostEqual(row.selling_amount, 500, delta=0.01)
		self.assertAlmostEqual(row.theoretical_cost, 200, delta=0.01)
		self.assertAlmostEqual(row.actual_cost, 200, delta=0.01)
		self.assertAlmostEqual(row.theoretical_margin, 300, delta=0.01)

	def test_customer_filter_excludes_other_customers(self):
		from erpnext.accounts.doctype.sales_invoice.test_sales_invoice import create_sales_invoice

		item = self._stocked_item("_Test TvA Customer Filter Item", cost=100)
		si = create_sales_invoice(item=item.name, rate=300, qty=1, update_stock=1, warehouse=WAREHOUSE)

		matching = self._run_report(sales_invoice=si.name, customer=si.customer)
		self.assertEqual(len(matching), 1)

		other = self._run_report(sales_invoice=si.name, customer="_Test Customer 2")
		self.assertEqual(len(other), 0)
