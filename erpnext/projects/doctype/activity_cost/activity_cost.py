# Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors and contributors
# For license information, please see license.txt


import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt

import erpnext


class DuplicationError(frappe.ValidationError):
	pass


class ActivityCost(Document):
	def validate(self):
		self.set_title()
		self.check_unique()
		self.set_costing_rate()  # @dokos

	def set_title(self):
		if self.employee:
			self.title = _("{0} for {1}").format(self.employee_name, self.activity_type)
		else:
			self.title = self.activity_type

	def check_unique(self):
		if self.employee:
			if frappe.db.exists(
				"Activity Cost",
				{
					"employee": self.employee,
					"activity_type": self.activity_type,
					"name": ["!=", self.name],
				},
			):
				frappe.throw(
					_("Activity Cost exists for Employee {0} against Activity Type - {1}").format(
						self.employee, self.activity_type
					),
					DuplicationError,
				)
		else:
			if frappe.db.sql(
				"""select name from `tabActivity Cost` where ifnull(employee, '')='' and activity_type= %s and name != %s""",
				(self.activity_type, self.name),
			):
				frappe.throw(
					_("Default Activity Cost exists for Activity Type - {0}").format(self.activity_type),
					DuplicationError,
				)

	# @dokos
	def set_costing_rate(self):
		"""Calculate the costing rate from the annual employer cost, when it is set."""
		if not flt(self.annual_employer_cost):
			return

		hours = flt(self.annual_productive_hours) or get_company_productive_hours(self.get_company())
		if not hours:
			frappe.throw(
				_(
					"Set the Annual Productive Hours on this Activity Cost or on Company {0} to calculate the costing rate."
				).format(frappe.bold(self.get_company())),
				title=_("Annual Productive Hours missing"),
			)

		self.costing_rate = flt(self.annual_employer_cost / hours, self.precision("costing_rate"))

	def get_company(self) -> str | None:
		if self.employee:
			return frappe.db.get_value("Employee", self.employee, "company")
		return erpnext.get_default_company()


# @dokos
def get_company_productive_hours(company: str | None) -> float:
	if not company:
		return 0.0
	return flt(frappe.db.get_value("Company", company, "annual_productive_hours"))
