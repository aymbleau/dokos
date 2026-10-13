# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

"""Tests of the report view of the cash flow forecast."""

import frappe
from frappe.utils import add_days, add_months, flt, nowdate

from erpnext.accounts.doctype.sales_invoice.test_sales_invoice import create_sales_invoice
from erpnext.accounts.report.cash_flow_budget.cash_flow_budget import execute
from erpnext.tests.utils import ERPNextTestSuite

COMPANY = "_Test Company"


class TestCashFlowBudget(ERPNextTestSuite):
	def setUp(self):
		frappe.db.delete("Cash Flow Forecast Entry")
		frappe.get_doc(
			doctype="Cash Flow Forecast Entry",
			description="Report test outflow",
			date=add_days(nowdate(), 5),
			amount=1234,
			category="Outflow",
			company=COMPANY,
		).insert()
		create_sales_invoice(rate=1000, qty=1)

	def run_report(self, **filters):
		filters = {
			"company": COMPANY,
			"period_end_date": add_months(nowdate(), 3),
			"granularity": "Monthly",
			"history_months": 0,
			"apply_confidence": 0,
			**filters,
		}
		columns, rows, _message, chart = execute(filters)
		return columns, rows, chart

	def test_rows_by_category(self):
		columns, rows, chart = self.run_report()

		labels = [row.get("label") for row in rows if row]
		self.assertEqual(labels[0], "Opening Balance")
		self.assertEqual(labels[-2:], ["Net Cash Flow", "Closing Balance"])
		self.assertIn("Total Inflows", labels)
		self.assertEqual(len(chart["data"]["labels"]), len(columns) - 1)

	def test_rows_by_source_add_up_to_the_section_totals(self):
		columns, rows, _chart = self.run_report(group_by="Source")
		period_keys = [column["fieldname"] for column in columns[1:]]

		for flow in ("Inflow", "Outflow"):
			sources = [row for row in rows if row.get("flow") == flow and row.get("indent") == 1]
			total = next(row for row in rows if row.get("flow") == flow and row.get("is_total"))
			self.assertTrue(sources)
			for key in period_keys:
				self.assertAlmostEqual(sum(flt(row[key]) for row in sources), flt(total[key]), places=2)

		outflows = {row["label"]: row for row in rows if row.get("flow") == "Outflow"}
		self.assertEqual(sum(flt(outflows["Forecast Entries"][key]) for key in period_keys), -1234)
		inflows = {row["label"]: row for row in rows if row.get("flow") == "Inflow"}
		self.assertGreaterEqual(sum(flt(inflows["Receivables"][key]) for key in period_keys), 1000)

	def test_both_views_share_the_same_totals(self):
		_columns, by_category, _chart = self.run_report()
		_columns, by_source, _chart = self.run_report(group_by="Source")

		def totals(rows):
			return [row for row in rows if row.get("is_total")]

		self.assertEqual(totals(by_category), totals(by_source))
