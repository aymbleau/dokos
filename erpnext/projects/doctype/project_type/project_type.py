# Copyright (c) 2017, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt


import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint  # @dokos


class ProjectType(Document):
	def validate(self):
		self.validate_health_delays()  # @dokos
		if self.is_default:
			for project_type in frappe.get_all(
				"Project Type", filters={"is_default": 1, "name": ("!=", self.name)}
			):
				frappe.db.set_value("Project Type", project_type.name, "is_default", 0)

	def validate_health_delays(self):  # @dokos
		"""The idle delay starts where the active one ends (see erpnext.projects.project_health)."""
		active, idle = cint(self.health_active_days), cint(self.health_idle_days)
		if active and idle and idle < active:
			frappe.throw(_("The idle delay must be longer than the active delay"))
