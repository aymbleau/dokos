# Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors and Contributors
# See license.txt

import frappe
from frappe.utils import flt

from erpnext.projects.doctype.activity_cost.activity_cost import DuplicationError
from erpnext.setup.doctype.employee.test_employee import make_employee
from erpnext.tests.utils import ERPNextTestSuite


class TestActivityCost(ERPNextTestSuite):
	def test_duplication(self):
		employee = frappe.db.get_all("Employee", filters={"first_name": "_Test Employee"})[0].name
		activity_type = frappe.db.get_all(
			"Activity Type", filters={"activity_type": "_Test Activity Type 1"}
		)[0].name

		activity_cost1 = frappe.new_doc("Activity Cost")
		activity_cost1.update(
			{
				"employee": employee,
				"employee_name": employee,
				"activity_type": activity_type,
				"billing_rate": 100,
				"costing_rate": 50,
			}
		)
		activity_cost1.insert()
		activity_cost2 = frappe.copy_doc(activity_cost1)
		self.assertRaises(DuplicationError, activity_cost2.insert)

	def test_default_activity_cost_title_and_duplication(self):
		activity_type = "_Test Activity Type"

		default_cost = frappe.get_doc(
			{
				"doctype": "Activity Cost",
				"activity_type": activity_type,
				"billing_rate": 80,
				"costing_rate": 40,
			}
		).insert()
		# without an employee, the title is just the activity type
		self.assertEqual(default_cost.title, activity_type)

		duplicate = frappe.copy_doc(default_cost)
		self.assertRaises(DuplicationError, duplicate.insert)

	def test_employee_name_and_title_are_set(self):
		activity_type = "_Test Activity Type"
		employee = frappe.db.get_all("Employee", filters={"first_name": "_Test Employee"})[0].name
		employee_name = frappe.db.get_value("Employee", employee, "employee_name")

		# employee_name is left blank so set_title has to fetch it
		cost = frappe.get_doc(
			{
				"doctype": "Activity Cost",
				"employee": employee,
				"activity_type": activity_type,
				"billing_rate": 60,
				"costing_rate": 30,
			}
		).insert()
		self.assertEqual(cost.employee_name, employee_name)
		self.assertEqual(cost.title, f"{employee_name} for {activity_type}")

	def test_duplication_is_checked_per_employee(self):
		first = make_employee("_test_namesake_1@example.com", "_Test Company", first_name="_Test Namesake")
		second = make_employee("_test_namesake_2@example.com", "_Test Company", first_name="_Test Namesake")
		make_activity_cost(first)
		cost = make_activity_cost(second)

		cost.employee = first
		self.assertRaises(DuplicationError, cost.save)

	# --- @dokos: costing rate calculated from the annual employer cost --------

	def test_costing_rate_from_employer_cost_and_own_hours(self):
		# a default cost (no employee) is unique per activity type
		frappe.db.delete(
			"Activity Cost", {"activity_type": "_Test Activity Type 1", "employee": ("is", "not set")}
		)
		cost = make_hourly_cost(annual_employer_cost=42600, annual_productive_hours=1400)
		self.assertEqual(cost.costing_rate, flt(42600 / 1400, cost.precision("costing_rate")))

	def test_costing_rate_uses_the_company_hours(self):
		self.set_company_productive_hours(1500)
		employee = make_employee("_test_hourly_cost_company@example.com", "_Test Company")

		cost = make_hourly_cost(employee=employee, annual_employer_cost=45000)

		self.assertEqual(cost.costing_rate, 30)

	def test_costing_rate_stays_manual_without_employer_cost(self):
		employee = make_employee("_test_hourly_cost_manual@example.com", "_Test Company")
		cost = make_hourly_cost(employee=employee, costing_rate=35)
		self.assertEqual(cost.costing_rate, 35)

	def test_employer_cost_without_hours_is_refused(self):
		self.set_company_productive_hours(0)
		employee = make_employee("_test_hourly_cost_no_hours@example.com", "_Test Company")

		with self.assertRaisesRegex(frappe.ValidationError, "Annual Productive Hours"):
			make_hourly_cost(employee=employee, annual_employer_cost=45000)

	def set_company_productive_hours(self, hours):
		previous = frappe.db.get_value("Company", "_Test Company", "annual_productive_hours")
		frappe.db.set_value("Company", "_Test Company", "annual_productive_hours", hours)
		self.addCleanup(frappe.db.set_value, "Company", "_Test Company", "annual_productive_hours", previous)


def make_hourly_cost(**kwargs):
	return frappe.get_doc(
		{"doctype": "Activity Cost", "activity_type": "_Test Activity Type 1", **kwargs}
	).insert()


def make_activity_cost(employee):
	return frappe.get_doc(
		{
			"doctype": "Activity Cost",
			"employee": employee,
			"activity_type": "_Test Activity Type",
			"billing_rate": 100,
			"costing_rate": 50,
		}
	).insert()
