# Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors
# License: GNU General Public License v3. See license.txt


import frappe
from frappe import _
from frappe.utils import flt
from frappe.utils.nestedset import NestedSet

from erpnext.setup.doctype.target_detail.target_detail import validate_targets
from erpnext.setup.utils import set_root_as_default_parent


class Territory(NestedSet):
	nsm_parent_field = "parent_territory"

	def validate(self):
		validate_targets(self.get("targets"))
		set_root_as_default_parent(self)

		for d in self.get("targets") or []:
			if not flt(d.target_qty) and not flt(d.target_amount):
				frappe.throw(_("Either target qty or target amount is mandatory"))

	def on_update(self):
		super(Territory, self).on_update()
		self.validate_one_root()


def on_doctype_update():
	frappe.db.add_index("Territory", ["lft", "rgt"])
