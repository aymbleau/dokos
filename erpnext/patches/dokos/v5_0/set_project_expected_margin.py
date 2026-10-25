# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

"""@dokos: fill the expected margin of existing projects: sales amount minus estimated cost."""

import frappe
from frappe.query_builder import Case


def execute():
	project = frappe.qb.DocType("Project")
	expected_margin = project.total_sales_amount - project.estimated_costing
	(
		frappe.qb.update(project)
		.set(project.expected_margin, expected_margin)
		.set(
			project.expected_margin_percentage,
			Case()
			.when(project.total_sales_amount != 0, expected_margin * 100 / project.total_sales_amount)
			.else_(0),
		)
	).run()
