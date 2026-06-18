# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

# @dokos
"""Dokos-specific Work Order helpers, kept out of the upstream controller to avoid
merge collisions when porting upstream ERPNext PRs.

Guided defective-component swap: during assembly of an in-progress Work Order, a
serial-numbered component (battery, motor, VCU, chassis...) is found defective and must
be replaced by another serial without disturbing the rest of the order. Implemented as a
single atomic Material Transfer Stock Entry with two rows:
  - the defective serial moves WIP -> quarantine/rejected warehouse (for non-quality handling)
  - the replacement serial moves source -> WIP
Net WIP quantity is unchanged and both serials stay fully traceable to the Work Order.
"""

import frappe
from frappe import _
from frappe.utils import flt


@frappe.whitelist()
def get_swappable_components(work_order: str) -> list[dict]:
	"""Return the serial-tracked required items of a Work Order, for the swap dialog."""
	wo = frappe.get_doc("Work Order", work_order)
	wo.check_permission("read")

	serialized = set(
		frappe.get_all(
			"Item",
			filters={"name": ["in", [d.item_code for d in wo.required_items]], "has_serial_no": 1},
			pluck="name",
		)
	)

	return [
		{
			"item_code": d.item_code,
			"item_name": d.item_name,
			"source_warehouse": d.source_warehouse or wo.source_warehouse,
			"required_qty": d.required_qty,
		}
		for d in wo.required_items
		if d.item_code in serialized
	]


@frappe.whitelist()
def swap_component(
	work_order: str,
	item_code: str,
	old_serial_no: str,
	new_serial_no: str,
	qty: float = 1,
	rejected_warehouse: str | None = None,
	source_warehouse: str | None = None,
	reason: str | None = None,
) -> str:
	"""Swap a defective serialized component on an in-progress Work Order.

	Returns the name of the submitted Material Transfer Stock Entry.
	"""
	wo = frappe.get_doc("Work Order", work_order)
	wo.check_permission("write")

	if wo.docstatus != 1:
		frappe.throw(_("Work Order {0} must be submitted to swap a component.").format(work_order))

	wo_item = next((d for d in wo.required_items if d.item_code == item_code), None)
	if not wo_item:
		frappe.throw(_("Item {0} is not a component of Work Order {1}.").format(item_code, work_order))

	old_serial_no = (old_serial_no or "").strip()
	new_serial_no = (new_serial_no or "").strip()
	if not old_serial_no or not new_serial_no:
		frappe.throw(_("Both the defective and the replacement serial number are required."))
	if old_serial_no == new_serial_no:
		frappe.throw(_("The replacement serial number must differ from the defective one."))

	qty = flt(qty) or 1
	wip = wo.wip_warehouse
	if not wip:
		frappe.throw(_("Work Order {0} has no Work-in-Progress warehouse.").format(work_order))

	rejected = rejected_warehouse or wo.scrap_warehouse
	if not rejected:
		frappe.throw(_("Select a quarantine/rejected warehouse to receive the defective component."))

	source = source_warehouse or wo_item.source_warehouse or wo.source_warehouse
	if not source:
		frappe.throw(_("Select the source warehouse holding the replacement component."))

	remark = _("Component swap for Work Order {0}").format(work_order)
	if reason:
		remark = f"{remark}: {reason}"

	se = frappe.new_doc("Stock Entry")
	se.purpose = "Material Transfer"
	se.stock_entry_type = "Material Transfer"
	se.company = wo.company
	se.work_order = work_order
	se.remarks = remark

	# Defective serial out of WIP, into quarantine.
	se.append(
		"items",
		{
			"item_code": item_code,
			"qty": qty,
			"s_warehouse": wip,
			"t_warehouse": rejected,
			"use_serial_batch_fields": 1,
			"serial_no": old_serial_no,
		},
	)
	# Replacement serial from source into WIP.
	se.append(
		"items",
		{
			"item_code": item_code,
			"qty": qty,
			"s_warehouse": source,
			"t_warehouse": wip,
			"use_serial_batch_fields": 1,
			"serial_no": new_serial_no,
		},
	)

	se.check_permission("submit")
	se.insert()
	se.submit()
	return se.name
