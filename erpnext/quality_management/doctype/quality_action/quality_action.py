# Copyright (c) 2018, Frappe and contributors
# For license information, please see license.txt


import frappe
from frappe.model.document import Document


class QualityAction(Document):
	def validate(self):
		is_completed = self.resolutions and all(d.status == "Completed" for d in self.resolutions)
		self.status = "Completed" if is_completed else "Open"
