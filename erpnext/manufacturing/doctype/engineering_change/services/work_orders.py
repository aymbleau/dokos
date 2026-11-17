# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

from __future__ import annotations

import frappe
from frappe.utils import get_datetime

CLOSED_STATUSES = ("Completed", "Closed", "Stopped", "Cancelled")


class WorkOrderImpact:
	"Finds the open Work Orders on old BOMs and moves the draft ones."

	@staticmethod
	def find(boms: list[str]) -> list[dict]:
		return frappe.get_all(
			"Work Order",
			filters={"bom_no": ("in", boms), "docstatus": ("<", 2), "status": ("not in", CLOSED_STATUSES)},
			fields=["name as work_order", "bom_no", "status", "planned_start_date"],
			order_by="planned_start_date asc, name asc",
		)

	def __init__(self, new_by_old: dict[str, str], effective_date=None):
		self.new_by_old = new_by_old
		self.effective_date = get_datetime(effective_date) if effective_date else None

	def apply_to(self, row) -> None:
		"Set `row.outcome`; only draft orders that start on or after the effective date are moved."
		if self._can_update(row):
			self._move_to_new_bom(row.work_order)
			row.outcome = "Updated"
		else:
			row.outcome = "Left Unchanged"

	def _can_update(self, row) -> bool:
		if row.work_order_status != "Draft" or row.bom_no not in self.new_by_old:
			return False
		if not (self.effective_date and row.planned_start_date):
			return True
		return get_datetime(row.planned_start_date) >= self.effective_date

	def _move_to_new_bom(self, work_order: str) -> None:
		doc = frappe.get_doc("Work Order", work_order)
		doc.bom_no = self.new_by_old[doc.bom_no]
		doc.get_items_and_operations_from_bom()
		doc.save()
