# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

# @dokos: Dokos-only doctype. Revises a BOM and creates new revisions of its parent BOMs
# (the BOM Update Tool edits parents in place and keeps no audit trail).

from __future__ import annotations

from contextlib import contextmanager

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, get_link_to_form

from erpnext.manufacturing.doctype.engineering_change.services.bom_revisions import BOMRevisionService
from erpnext.manufacturing.doctype.engineering_change.services.work_orders import WorkOrderImpact

SAVEPOINT = "engineering_change_step"


class EngineeringChange(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		from erpnext.manufacturing.doctype.engineering_change_parent.engineering_change_parent import (
			EngineeringChangeParent,
		)
		from erpnext.manufacturing.doctype.engineering_change_work_order.engineering_change_work_order import (
			EngineeringChangeWorkOrder,
		)

		affected_parents: DF.Table[EngineeringChangeParent]
		affected_work_orders: DF.Table[EngineeringChangeWorkOrder]
		amended_from: DF.Link | None
		change_type: DF.Literal["Replace BOM", "Replace Component"]
		component: DF.Link | None
		current_bom: DF.Link
		effective_date: DF.Date | None
		error_log: DF.LongText | None
		execution_status: DF.Literal["Not Applied", "Queued", "In Progress", "Applied", "Failed"]
		item: DF.Link | None
		make_new_boms_default: DF.Check
		new_bom: DF.Link | None
		new_component: DF.Link | None
		reason: DF.SmallText
		requested_by: DF.Link
		update_draft_work_orders: DF.Check
	# end: auto-generated types

	def validate(self):
		self._validate_boms()
		if self.docstatus == 0:
			self.refresh_impact()

	def before_submit(self):
		# Approval is the submit action, reserved to Manufacturing Manager by permissions.
		self.refresh_impact()

	def on_submit(self):
		self.db_set("execution_status", "Queued")
		self._enqueue()

	def before_cancel(self):
		if self.execution_status in ("In Progress", "Applied"):
			frappe.throw(
				_(
					"An Engineering Change that created BOM revisions cannot be cancelled. "
					"Create a new Engineering Change to go back."
				)
			)

	@frappe.whitelist()
	def retry(self) -> None:
		"Resume a failed change. Rows that already have a new BOM are kept."
		if self.docstatus != 1 or self.execution_status != "Failed":
			frappe.throw(_("Only a failed Engineering Change can be retried"))
		frappe.has_permission(self.doctype, "submit", doc=self, throw=True)
		self.db_set({"execution_status": "Queued", "error_log": None})
		self._enqueue()

	def apply(self) -> None:
		"Background job. Each BOM revision is committed with its mapping row, so a rerun resumes."
		self.db_set("execution_status", "In Progress")
		try:
			self._apply()
		except Exception:
			self.db_set({"execution_status": "Failed", "error_log": frappe.get_traceback()})
			frappe.log_error(title=_("Engineering Change failed: {0}").format(self.name))
			self._commit()
			return

		self.db_set({"execution_status": "Applied", "error_log": None})
		self._commit()

	def refresh_impact(self) -> None:
		"Fill the preview tables. Creates nothing."
		parents = BOMRevisionService.get_affected_parents(self.current_bom) if self.current_bom else []
		self.set("affected_parents", [])
		for bom in parents:
			self.append("affected_parents", {"bom": bom, "is_default": self._is_default(bom)})

		old_boms = [self.current_bom, *parents] if self.current_bom else []
		self.set("affected_work_orders", [])
		for work_order in WorkOrderImpact.find(old_boms) if old_boms else []:
			self.append(
				"affected_work_orders",
				{
					"work_order": work_order.work_order,
					"bom_no": work_order.bom_no,
					"work_order_status": work_order.status,
					"planned_start_date": work_order.planned_start_date,
				},
			)

	def _apply(self) -> None:
		service = BOMRevisionService(self.make_new_boms_default)
		self._ensure_new_bom(service)
		new_by_old = {self.current_bom: self.new_bom}

		for row in self.affected_parents:
			if not row.new_bom:
				with self._step():
					row.db_set("new_bom", service.revise_parent(row.bom, new_by_old))
			new_by_old[row.bom] = row.new_bom

		self._update_work_orders(new_by_old)

	def _ensure_new_bom(self, service: BOMRevisionService) -> None:
		if self.new_bom:
			return
		with self._step():
			self.new_bom = service.revise_component(self.current_bom, self.component, self.new_component)
			self.db_set("new_bom", self.new_bom)

	def _update_work_orders(self, new_by_old: dict[str, str]) -> None:
		impact = WorkOrderImpact(new_by_old, self.effective_date)
		for row in self.affected_work_orders:
			if row.outcome:
				continue
			with self._step():
				if cint(self.update_draft_work_orders):
					impact.apply_to(row)
				else:
					row.outcome = "Left Unchanged"
				row.db_set("outcome", row.outcome)

	def _validate_boms(self) -> None:
		current = frappe.db.get_value(
			"BOM", self.current_bom, ["item", "docstatus", "is_active"], as_dict=True
		)
		if not current or current.docstatus != 1 or not current.is_active:
			frappe.throw(_("BOM {0} must be submitted and active").format(frappe.bold(self.current_bom)))

		if self.change_type == "Replace Component":
			self._validate_component_change()
		else:
			self._validate_bom_change(current.item)

	def _validate_bom_change(self, item: str) -> None:
		if self.new_bom == self.current_bom:
			frappe.throw(_("The new BOM must differ from the current BOM"))

		new = frappe.db.get_value("BOM", self.new_bom, ["item", "docstatus", "is_active"], as_dict=True)
		if not new or new.docstatus != 1 or not new.is_active:
			frappe.throw(_("BOM {0} must be submitted and active").format(frappe.bold(self.new_bom)))
		if new.item != item:
			frappe.throw(_("The selected BOMs are not for the same item"))
		if self.new_bom in BOMRevisionService.get_affected_parents(self.current_bom):
			frappe.throw(_("BOM recursion: {0} is a parent of {1}").format(self.new_bom, self.current_bom))

	def _validate_component_change(self) -> None:
		if self.component == self.new_component:
			frappe.throw(_("The replacement component must differ from the component to replace"))
		if not frappe.db.exists("BOM Item", {"parent": self.current_bom, "item_code": self.component}):
			frappe.throw(
				_("Component {0} is not used in BOM {1}").format(
					frappe.bold(self.component), get_link_to_form("BOM", self.current_bom)
				)
			)
		if self.new_component == self.item:
			frappe.throw(_("A BOM cannot use its own item as a component"))

	def _is_default(self, bom: str) -> int:
		return cint(frappe.db.get_value("BOM", bom, "is_default"))

	def _enqueue(self) -> None:
		frappe.enqueue_doc(
			self.doctype,
			self.name,
			"apply",
			queue="long",
			timeout=3600,
			enqueue_after_commit=True,
			now=frappe.in_test,
		)

	@contextmanager
	def _step(self):
		"One unit of work: a new BOM and its mapping row are committed together, or not at all."
		frappe.db.savepoint(SAVEPOINT)
		try:
			yield
		except Exception:
			frappe.db.rollback(save_point=SAVEPOINT)
			raise
		self._commit()

	def _commit(self) -> None:
		if not frappe.in_test:
			frappe.db.commit()  # nosemgrep
