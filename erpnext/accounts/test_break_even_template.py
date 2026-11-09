# @dokos: Dokos-only file. Checks the break-even workbook template shipped to Insights 3.x without Insights
# (CI has no Insights).
# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

import json
import os

import frappe

from erpnext.tests.utils import ERPNextTestSuite

TEMPLATE = os.path.join(frappe.get_app_path("erpnext"), "workbook_templates", "break_even")


class TestBreakEvenWorkbookTemplate(ERPNextTestSuite):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		with open(os.path.join(TEMPLATE, "workbook.json")) as f:
			cls.workbook = json.load(f)
		with open(os.path.join(TEMPLATE, "manifest.json")) as f:
			cls.manifest = json.load(f)

	def test_hook_points_at_the_templates(self):
		self.assertIn("workbook_templates", frappe.get_hooks("insights_workbooks", app_name="erpnext"))

	def test_manifest_has_the_keys_insights_requires(self):
		# Insights skips a template whose manifest misses one of these
		for key in ("title", "description", "required_apps", "source_doctypes"):
			self.assertIn(key, self.manifest)
		self.assertIsInstance(self.manifest["required_apps"], list)
		self.assertIsInstance(self.manifest["source_doctypes"], list)
		self.assertIsInstance(self.manifest["version"], int)

	def test_every_reference_names_a_member(self):
		# the import drops a reference that matches no member without a word
		dependencies = self.workbook["dependencies"]
		queries, charts = dependencies["queries"], dependencies["charts"]
		for query in queries.values():
			for operation in query["operations"]:
				table = operation.get("table") or {}
				if table.get("type") == "query":
					self.assertIn(table["query_name"], queries)
		for chart in charts.values():
			self.assertIn(chart["query"], queries)

		(dashboard,) = dependencies["dashboards"].values()
		self.assertEqual({i["chart"] for i in dashboard["items"] if i["type"] == "chart"}, set(charts))
		filters = [item for item in dashboard["items"] if item["type"] == "filter"]
		self.assertEqual(len(filters), 1)
		self.assertEqual(set(filters[0]["links"]), set(charts), "the Company filter must drive every chart")
		for chart, link in filters[0]["links"].items():
			self.assertEqual(link.split("`")[1], charts[chart]["query"])

	def test_columns_read_exist(self):
		for doctype, fieldname in (
			("Account", "cost_behavior"),
			("Account", "root_type"),
			("Company", "default_finance_book"),
			("Company", "overhead_rate_per_hour"),
			("Timesheet", "start_date"),
			("Timesheet Detail", "hours"),
		):
			self.assertTrue(frappe.get_meta(doctype).has_field(fieldname), f"{doctype}.{fieldname}")
		self.assertIn(
			"Variable Cost", frappe.get_meta("Account").get_field("cost_behavior").options.split("\n")
		)
