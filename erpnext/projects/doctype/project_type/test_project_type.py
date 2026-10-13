# Copyright (c) 2017, Frappe Technologies Pvt. Ltd. and Contributors
# See license.txt

import frappe

from erpnext.selling.doctype.sales_order.sales_order import make_project
from erpnext.selling.doctype.sales_order.test_sales_order import make_sales_order
from erpnext.tests.utils import ERPNextTestSuite


class TestProjectType(ERPNextTestSuite):
	def test_project_from_sales_order_without_external_project_type(self):
		frappe.db.delete("Project Type", "External")
		project = make_project(make_sales_order().name)
		project.insert()
		# @dokos: the project takes the default Project Type, not "External"
		self.assertEqual(project.project_type, frappe.db.get_value("Project Type", {"is_default": 1}))
