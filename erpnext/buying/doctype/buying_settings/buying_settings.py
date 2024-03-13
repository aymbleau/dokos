# Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors
# License: GNU General Public License v3. See license.txt

# For license information, please see license.txt

import frappe
from frappe.model.document import Document


class BuyingSettings(Document):
	def validate(self):
		for key in ["supplier_group", "supp_master_name", "maintain_same_rate", "buying_price_list"]:
			frappe.db.set_default(key, self.get(key, ""))

		from erpnext.utilities.naming import set_by_naming_series

		set_by_naming_series(
			"Supplier",
			"supplier_name",
			self.get("supp_master_name") == "Naming Series",
			hide_name_field=False,
		)

		set_search_fields("Supplier", "supplier_name", self.get("supp_master_name") == "Naming Series")

	def before_save(self):
		self.check_maintain_same_rate()

	def check_maintain_same_rate(self):
		if self.maintain_same_rate:
			self.set_landed_cost_based_on_purchase_invoice_rate = 0


def set_search_fields(doctype, fieldname, naming_series):
	"""Change a doctype's naming to user naming series"""
	from frappe.custom.doctype.property_setter.property_setter import make_property_setter

	searchfields = frappe.get_meta(doctype).get_search_fields()

	if naming_series:
		if fieldname not in searchfields:
			searchfields.append(fieldname)
	else:
		if fieldname in searchfields:
			searchfields.remove(fieldname)

	make_property_setter(
		doctype,
		"",
		"search_fields",
		", ".join(searchfields),
		"Data",
		for_doctype=True,
		validate_fields_for_doctype=False,
	)
