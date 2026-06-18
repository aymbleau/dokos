# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

# @dokos
import frappe

from erpnext.manufacturing.report.operator_production_schedule.operator_production_schedule import (
	build_rows,
	get_chart,
)
from erpnext.tests.utils import ERPNextTestSuite


def _jc(name, **kwargs):
	base = {
		"name": name,
		"expected_start_date": "2026-09-19 08:00:00",
		"work_order": "WO-0001",
		"production_item": "VELO-01",
		"item_name": "Finished Good",
		"operation": "Assembly",
		"workstation": "Bench 1",
		"for_quantity": 1,
		"status": "Open",
	}
	base.update(kwargs)
	return frappe._dict(base)


class TestOperatorProductionSchedule(ERPNextTestSuite):
	def test_job_card_explodes_per_operator(self):
		job_cards = [_jc("JC-1")]
		employees_by_jc = {"JC-1": {"EMP-A", "EMP-B"}}

		rows = build_rows(job_cards, employees_by_jc, frappe._dict())

		self.assertEqual({r["employee"] for r in rows}, {"EMP-A", "EMP-B"})
		self.assertTrue(all(r["job_card"] == "JC-1" for r in rows))

	def test_unassigned_fallback(self):
		rows = build_rows([_jc("JC-2")], {}, frappe._dict())
		self.assertEqual(len(rows), 1)
		self.assertIsNone(rows[0]["employee"])
		self.assertEqual(rows[0]["employee_name"], "Unassigned")

	def test_operator_filter(self):
		job_cards = [_jc("JC-3")]
		employees_by_jc = {"JC-3": {"EMP-A", "EMP-B"}}
		rows = build_rows(job_cards, employees_by_jc, frappe._dict(employee="EMP-A"))

		self.assertEqual(len(rows), 1)
		self.assertEqual(rows[0]["employee"], "EMP-A")

	def test_chart_counts_per_operator(self):
		rows = [
			{"employee_name": "Alice"},
			{"employee_name": "Alice"},
			{"employee_name": "Bob"},
		]
		chart = get_chart(rows)
		counts = dict(zip(chart["data"]["labels"], chart["data"]["datasets"][0]["values"], strict=True))
		self.assertEqual(counts["Alice"], 2)
		self.assertEqual(counts["Bob"], 1)

	def test_chart_none_when_empty(self):
		self.assertIsNone(get_chart([]))
