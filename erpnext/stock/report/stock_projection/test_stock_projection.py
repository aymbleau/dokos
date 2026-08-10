# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

# @dokos
"""Tests for the Stock Projection report.

The engine is tested in ``erpnext.stock.tests.test_projection``; these assert the *presentation*
— that buckets become columns, that a shortage is visible, and that the filters do what they say.

Assertions are scoped to an item created inside the test rather than to report totals: this report
runs over every item on the site, so any absolute total would depend on unrelated fixtures.
"""

from frappe.utils import add_days, getdate, nowdate

from erpnext.stock.doctype.item.test_item import make_item
from erpnext.stock.doctype.warehouse.test_warehouse import create_warehouse
from erpnext.stock.report.stock_projection.stock_projection import execute
from erpnext.stock.tests.test_projection import purchase_order_arriving
from erpnext.tests.utils import ERPNextTestSuite


class TestStockProjectionReport(ERPNextTestSuite):
	def setUp(self):
		# In setUp, not setUpClass: tearDown rolls the transaction back after every test.
		self.warehouse = create_warehouse("_Test Projection Report WH", company="_Test Company")
		self.item = make_item(properties={"is_stock_item": 1}).name

	def _run(self, **overrides):
		filters = {
			"from_date": nowdate(),
			"to_date": add_days(nowdate(), 27),
			"bucket_size": "Weekly",
			"warehouse": self.warehouse,
			"item_code": self.item,
		}
		filters.update(overrides)
		return execute(filters)

	def _row(self, data):
		return next(row for row in data if row["item_code"] == self.item)

	def test_returns_the_four_tuple_the_desk_expects(self):
		result = self._run()
		self.assertEqual(len(result), 4, "a script report must return columns, data, message, chart")

	def test_every_bucket_becomes_a_column(self):
		columns, _data, _msg, _chart = self._run()
		period_columns = [c for c in columns if c["fieldname"].count("-") == 2]
		# 8 Aug + 27 days spans four Monday-aligned weeks, sometimes five depending on the weekday.
		self.assertIn(len(period_columns), (4, 5))
		for column in period_columns:
			self.assertEqual(column["fieldtype"], "Float")

	def test_incoming_stock_raises_the_closing_balance(self):
		purchase_order_arriving(self.item, self.warehouse, 12, add_days(nowdate(), 3))

		columns, data, _msg, _chart = self._run()
		row = self._row(data)
		period_keys = [c["fieldname"] for c in columns if c["fieldname"].count("-") == 2]

		self.assertEqual(row["opening"], 0)
		# The last period closes at twelve, whatever the bucket boundaries turned out to be.
		self.assertEqual(row[period_keys[-1]], 12)

	def test_coverage_date_is_reported_when_stock_runs_out(self):
		from erpnext.selling.doctype.sales_order.test_sales_order import make_sales_order

		make_sales_order(item_code=self.item, warehouse=self.warehouse, qty=5)

		_columns, data, _msg, _chart = self._run()
		row = self._row(data)
		self.assertIsNotNone(row["coverage_date"], "an item that goes negative must report a cover date")
		self.assertLessEqual(getdate(row["coverage_date"]), getdate(add_days(nowdate(), 27)))

	def test_only_shortages_filter_hides_healthy_items(self):
		purchase_order_arriving(self.item, self.warehouse, 12, add_days(nowdate(), 3))

		_columns, data, _msg, _chart = self._run(only_shortages=1)
		self.assertEqual(
			[row for row in data if row["item_code"] == self.item],
			[],
			"an item that never goes negative must not appear under Only Shortages",
		)

	def test_chart_reports_incoming_and_outgoing(self):
		purchase_order_arriving(self.item, self.warehouse, 12, add_days(nowdate(), 3))

		_columns, _data, _msg, chart = self._run()
		self.assertIsNotNone(chart)
		names = [dataset["name"] for dataset in chart["data"]["datasets"]]
		self.assertEqual(len(names), 2)
		self.assertEqual(sum(chart["data"]["datasets"][0]["values"]), 12)

	def test_empty_result_does_not_produce_a_chart(self):
		_columns, data, _msg, chart = self._run(item_code=make_item().name)
		self.assertEqual(data, [])
		self.assertIsNone(chart)
