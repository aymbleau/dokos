import frappe

import erpnext
from erpnext.tests.utils import ERPNextTestSuite


@erpnext.allow_regional
def test_method():
	return "original"


class TestInit(ERPNextTestSuite):
	def test_regional_overrides(self):
		frappe.flags.company = ""

		frappe.flags.country = "Maldives"
		self.assertEqual(test_method(), "original")

		frappe.flags.country = "France"  # @dokos
		self.assertEqual(test_method(), "overridden")
