# @dokos: Dokos-only file. Checks the shipped break-even workbook without Insights (CI has no Insights).
# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

import json
import os

import frappe

from erpnext.tests.utils import ERPNextTestSuite

WORKBOOK = os.path.join(os.path.dirname(__file__), "insights_workbook", "break_even", "break_even.json")


class TestBreakEvenWorkbook(ERPNextTestSuite):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		with open(WORKBOOK) as f:
			cls.workbook = json.load(f)

	def test_every_reference_names_a_member(self):
		# Insights drops a reference that matches no member without a word
		queries, charts = self.workbook["queries"], self.workbook["charts"]
		for query in queries.values():
			for operation in query["operations"]:
				table = operation.get("table") or {}
				if table.get("type") == "query":
					self.assertIn(table["query_name"], queries)
		for chart in charts.values():
			self.assertIn(chart["query"], queries)

		(dashboard,) = self.workbook["dashboards"].values()
		charts_on_dashboard = {item["chart"] for item in dashboard["items"] if item["type"] == "chart"}
		self.assertEqual(charts_on_dashboard, set(charts))
		filters = [item for item in dashboard["items"] if item["type"] == "filter"]
		self.assertEqual(len(filters), 1)
		company_filter = filters[0]
		self.assertEqual(
			set(company_filter["links"]), set(charts), "the Company filter must drive every chart"
		)
		for link in company_filter["links"].values():
			self.assertIn(link.split("`")[1], queries)

	def test_columns_read_exist(self):
		# the workbook reads these fields, a rename on the doctype must update it
		for doctype, fieldname in (
			("Account", "cost_behavior"),
			("Account", "root_type"),
			("Company", "default_finance_book"),
			("Company", "overhead_rate_per_hour"),
			("Timesheet", "start_date"),
			("Timesheet Detail", "hours"),
		):
			self.assertTrue(frappe.get_meta(doctype).has_field(fieldname), f"{doctype}.{fieldname}")

		variable = frappe.get_meta("Account").get_field("cost_behavior").options.split("\n")
		self.assertIn("Variable Cost", variable)
		self.assertIn("'Variable Cost'", json.dumps(self.workbook))
