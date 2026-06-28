# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

# @dokos
"""Engineering Change: a controlled BOM revision.

Closes the gap "mettre à jour les nomenclatures avant ou pendant la production": a
technician prepares a new BOM version, an Engineering Change records the reason and is
approved (submitted), then `apply()` drives the native BOM Update Tool to replace the old
BOM with the new one in every parent BOM (logged in a BOM Update Log) and, for a component
substitution, optionally swaps the component on open Work Orders still to be issued.

The heavy lifting is delegated to native tooling (enqueue_replace_bom) rather than
re-implemented here, keeping this self-owned doctype thin and upstream-safe.
"""

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import now

from erpnext.manufacturing.doctype.bom_update_tool.bom_update_tool import enqueue_replace_bom

OPEN_WORK_ORDER_STATUSES = ("Completed", "Stopped", "Closed")


class EngineeringChange(Document):
	def validate(self):
		self.change_type = "Component Substitution"
		self._set_status()

		# Auto-set item_code from BOM
		if self.bom:
			self.item_code = frappe.db.get_value("BOM", self.bom, "item")

		self._validate_substitution()
		# Automatically duplicate old BOM and substitute component if new_bom is not yet set
		if self.bom and self.current_item and self.new_item and not self.new_bom:
			self._create_new_bom()

		self._validate_boms()

	def on_submit(self):
		# Submission is the approval step.
		self.db_set("status", "Approved")

	def on_cancel(self):
		self.db_set("status", "Cancelled")

	def _set_status(self):
		if self.status == "Applied":
			return
		self.status = {0: "Draft", 1: "Approved", 2: "Cancelled"}.get(self.docstatus, "Draft")

	def _validate_boms(self):
		if not self.new_bom:
			return

		if self.bom == self.new_bom:
			frappe.throw(_("The new BOM must differ from the current BOM."))

		current_item = frappe.db.get_value("BOM", self.bom, "item")
		new_item = frappe.db.get_value("BOM", self.new_bom, "item")
		if current_item != self.item_code:
			frappe.throw(_("Current BOM {0} does not belong to item {1}.").format(self.bom, self.item_code))
		if new_item != self.item_code:
			frappe.throw(_("New BOM {0} does not belong to item {1}.").format(self.new_bom, self.item_code))

	def _validate_substitution(self):
		if not self.current_item or not self.new_item:
			frappe.throw(_("Component Substitution requires both the current and the new component."))
		if self.current_item == self.new_item:
			frappe.throw(_("The new component must differ from the current one."))

	def _create_new_bom(self):
		"""Duplicate the current BOM and replace the current_item with new_item."""
		bom_doc = frappe.get_doc("BOM", self.bom)
		new_bom = frappe.copy_doc(bom_doc)

		replaced = False
		for item in new_bom.items:
			if item.item_code == self.current_item:
				item.item_code = self.new_item
				replaced = True
				# Fetch correct raw material details like UOM and conversion factor
				item_details = new_bom.get_bom_material_detail(
					{
						"item_code": self.new_item,
						"qty": item.qty,
						"bom_no": "",
						"fetch_rate": 1,
					}
				)
				for key, val in item_details.items():
					if key in item.as_dict():
						item.set(key, val)

		if not replaced:
			frappe.throw(
				_("Component {0} was not found inside Current BOM {1}.").format(self.current_item, self.bom)
			)

		new_bom.insert()
		new_bom.submit()
		self.new_bom = new_bom.name

	@frappe.whitelist()
	def apply(self):
		"""Replace the current BOM by the new one in all parent BOMs (and open Work Orders)."""
		self.check_permission("submit")

		if self.docstatus != 1:
			frappe.throw(_("Approve (submit) the Engineering Change before applying it."))
		if self.status == "Applied":
			frappe.throw(_("This Engineering Change has already been applied."))
		if self.status != "Approved":
			frappe.throw(_("Only an approved Engineering Change can be applied."))

		update_log = enqueue_replace_bom({"current_bom": self.bom, "new_bom": self.new_bom})

		patched = []
		if self.apply_to_work_orders:
			patched = self._swap_component_on_open_work_orders()

		self.db_set(
			{
				"bom_update_log": update_log.name,
				"applied_on": now(),
				"status": "Applied",
				"patched_work_orders": ", ".join(patched) if patched else None,
			}
		)
		return update_log.name

	def _swap_component_on_open_work_orders(self):
		"""Swap current_item -> new_item on open Work Orders whose material is not yet issued.

		Bounded to a 1:1 substitution of components still in the source warehouse
		(transferred_qty == 0); already-issued material is left untouched.
		"""
		rows = frappe.get_all(
			"Work Order Item",
			filters={"item_code": self.current_item, "transferred_qty": 0, "docstatus": 1},
			fields=["name", "parent"],
		)
		if not rows:
			return []

		new_item_name = frappe.db.get_value("Item", self.new_item, "item_name")
		patched = set()
		for row in rows:
			wo = frappe.db.get_value("Work Order", row.parent, ["status", "docstatus"], as_dict=True)
			if not wo or wo.docstatus != 1 or wo.status in OPEN_WORK_ORDER_STATUSES:
				continue
			frappe.db.set_value(
				"Work Order Item",
				row.name,
				{"item_code": self.new_item, "item_name": new_item_name},
				update_modified=False,
			)
			patched.add(row.parent)

		return sorted(patched)


@frappe.whitelist()
def get_bom_materials(
	doctype: str,
	txt: str,
	searchfield: str,
	start: int,
	page_len: int,
	filters: dict | None = None,
):
	bom = filters.get("bom") if filters else None
	if not bom:
		return []
	return frappe.db.sql(
		"""
		select item_code, item_name from `tabBOM Item`
		where parent = %s and (item_code like %s or item_name like %s)
		order by item_code limit %s, %s
		""",
		(bom, f"%{txt}%", f"%{txt}%", start, page_len),
	)
