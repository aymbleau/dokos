# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt, now_datetime

CHANGE_TYPES = {"added": "Added", "removed": "Removed", "quantity_changed": "Quantity Changed"}


class BOMEngineeringChange(Document):
	"""One change to a BOM. Only the tracker writes it: users read it."""

	def add_event(
		self, event_type: str, message: str, reference_doctype: str | None = None, reference_name=None
	):
		self.append(
			"events",
			{
				"timestamp": now_datetime(),
				"event_type": event_type,
				"message": message,
				"user": frappe.session.user,
				"reference_doctype": reference_doctype,
				"reference_name": reference_name,
			},
		)

	def set_parts(self, changes: dict) -> bool:
		"""Replace the part changes with the latest diff. Return True when the diff changed."""
		rows = get_part_rows(changes)
		if [get_part_key(row) for row in rows] == [get_part_key(row) for row in self.parts]:
			return False

		self.set("parts", rows)
		return True

	def get_parts_summary(self) -> str:
		counts = {change_type: 0 for change_type in CHANGE_TYPES.values()}
		for row in self.parts:
			counts[row.change_type] += 1

		return _("{0} added, {1} removed, {2} quantity changed").format(*counts.values())

	def get_open_work_orders(self, bom: str) -> int:
		return frappe.db.count(
			"Work Order",
			{"bom_no": bom, "docstatus": ("<", 2), "status": ("not in", ("Completed", "Stopped", "Closed"))},
		)

	def save_change(self):
		self.flags.ignore_permissions = True
		self.save()


def get_part_rows(changes: dict) -> list[dict]:
	return [
		{
			"change_type": change_type,
			"part_number": part["part_number"],
			"part_name": part["part_name"],
			"path": part["path"],
			"qty_before": part["previous_quantity"],
			"qty_after": part["quantity"],
		}
		for key, change_type in CHANGE_TYPES.items()
		for part in changes.get(key) or []
	]


def get_part_key(row) -> tuple:
	return (row.get("change_type"), row.get("path"), flt(row.get("qty_before")), flt(row.get("qty_after")))
