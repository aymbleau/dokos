# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

import frappe

from erpnext.buying.doctype.purchase_order.test_purchase_order import create_purchase_order
from erpnext.projects.doctype.project.test_project import make_project
from erpnext.projects.report.job_profitability.job_profitability import execute
from erpnext.stock.doctype.item.test_item import make_item
from erpnext.tests.utils import ERPNextTestSuite


class TestJobProfitability(ERPNextTestSuite):
	def test_margins_variances_and_progress_of_a_project(self):
		frappe.db.set_value("Company", "_Test Company", "overhead_rate_per_hour", 5)
		project = make_project({"project_name": f"_Test Job Profitability {frappe.generate_hash(length=6)}"})
		project.append("cost_estimate", {"cost_type": "Materials", "estimated_amount": 900})
		project.append(
			"cost_estimate", {"cost_type": "Labour", "estimated_hours": 10, "estimated_amount": 300}
		)
		project.save()

		# the sources of these totals are tested on Project: here only the report matters
		project.db_set(
			{
				"total_sales_amount": 2000,
				"expected_margin": 800,
				"expected_margin_percentage": 40,
				"total_billed_amount": 1000,
				"actual_time": 12,
				"total_costing_amount": 420,
				"total_consumed_material_cost": 700,
			}
		)
		order = create_purchase_order(
			item_code=make_item(properties={"is_stock_item": 1}).name, qty=3, rate=100, do_not_save=True
		)
		order.items[0].project = project.name
		order.insert()
		order.submit()

		_columns, data, _message, _chart, summary = execute(
			{"company": "_Test Company", "project": project.name, "show_cost_types": 1}
		)

		self.assertEqual(len(data), 1)
		row = data[0]
		self.assertEqual(row["estimated_cost"], 1200)
		self.assertEqual(row["committed_cost"], 300)
		self.assertEqual(row["committed_materials"], 300)
		self.assertEqual(row["actual_overhead"], 12 * 5)
		self.assertEqual(row["actual_cost"], 700 + 420 + 60)
		self.assertEqual(row["expected_margin"], 800)
		self.assertEqual(row["actual_margin"], 1000 - 1180)
		self.assertEqual(row["actual_margin_percentage"], -18)
		# labour: 10 h at 30 estimated, 12 h at 35 actual
		self.assertEqual(row["labour_volume_variance"], 2 * 30)
		self.assertEqual(row["labour_rate_variance"], 5 * 12)
		self.assertEqual(row["materials_variance"], 700 + 300 - 900)
		self.assertAlmostEqual(row["per_estimate_consumed"], 1180 / 1200 * 100)
		self.assertEqual(row["per_billed"], 50)
		self.assertEqual({item["label"]: item["value"] for item in summary}["Actual Margin"], -180)
