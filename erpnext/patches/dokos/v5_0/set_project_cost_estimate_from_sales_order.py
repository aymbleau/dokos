# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

"""@dokos: give older projects made from a Sales Order the cost estimate of its lines.

Before, a project made from a Sales Order got the selling grand total, tax included, as its
estimated cost, and no cost estimate table. This patch fills the table from the order lines
and sets the estimated cost to its total.

A project is left alone when it already has a cost estimate, or when its estimated cost is
neither 0 nor the order grand total: then a user typed it.
"""

import frappe
from frappe.utils import flt

# v5-dev has no sales_order.mapper (develop-only module): the helper lives in sales_order.py
from erpnext.selling.doctype.sales_order.sales_order import get_cost_estimate


def execute():
	project = frappe.qb.DocType("Project")
	sales_order = frappe.qb.DocType("Sales Order")
	estimate = frappe.qb.DocType("Project Cost Estimate")

	projects = (
		frappe.qb.from_(project)
		.join(sales_order)
		.on(sales_order.name == project.sales_order)
		.left_join(estimate)
		.on((estimate.parent == project.name) & (estimate.parenttype == "Project"))
		.select(project.name, project.sales_order, project.estimated_costing, sales_order.base_grand_total)
		.where((sales_order.docstatus == 1) & estimate.name.isnull())
	).run(as_dict=True)

	precision = frappe.get_precision("Project", "estimated_costing")
	for row in projects:
		estimated_costing = flt(row.estimated_costing, precision)
		if estimated_costing and estimated_costing != flt(row.base_grand_total, precision):
			continue

		set_cost_estimate(row.name, get_cost_estimate(frappe.get_doc("Sales Order", row.sales_order)))


def set_cost_estimate(project: str, rows: list[dict]):
	for idx, row in enumerate(rows, start=1):
		frappe.get_doc(
			{
				"doctype": "Project Cost Estimate",
				"parent": project,
				"parenttype": "Project",
				"parentfield": "cost_estimate",
				"idx": idx,
				**row,
			}
		).db_insert()

	frappe.db.set_value(
		"Project",
		project,
		"estimated_costing",
		sum(flt(row["estimated_amount"]) for row in rows),
		update_modified=False,
	)
