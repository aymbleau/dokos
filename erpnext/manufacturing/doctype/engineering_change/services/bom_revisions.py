# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

from __future__ import annotations

import frappe
from frappe.utils import cint

from erpnext.manufacturing.doctype.bom_update_log.bom_updation_utils import (
	get_ancestor_boms,
	sort_children_first,
)

# Fields refetched from the replacement item when a component row is swapped.
COMPONENT_FIELDS_TO_RESET = (
	"item_name",
	"description",
	"image",
	"bom_no",
	"uom",
	"stock_uom",
	"conversion_factor",
	"rate",
	"base_rate",
	"amount",
	"base_amount",
)


class BOMRevisionService:
	"""Creates new, submitted BOM revisions. Existing BOMs are never edited."""

	def __init__(self, make_default: bool = True):
		self.make_default = cint(make_default)

	@staticmethod
	def get_affected_parents(bom: str) -> list[str]:
		"""Active, submitted ancestors of `bom`, children first."""
		ancestors = get_ancestor_boms(bom)
		if not ancestors:
			return []

		active = set(
			frappe.get_all(
				"BOM", filters={"name": ("in", ancestors), "docstatus": 1, "is_active": 1}, pluck="name"
			)
		)
		return [name for name in sort_children_first(ancestors) if name in active]

	def revise_component(self, bom: str, component: str, replacement: str) -> str:
		"Revision of `bom` where every row of `component` uses `replacement`."
		revision = self._copy(bom)
		rows = [row for row in revision.items if row.item_code == component]
		if not rows:
			frappe.throw(frappe._("Component {0} is not used in BOM {1}").format(frappe.bold(component), bom))

		for row in rows:
			for fieldname in COMPONENT_FIELDS_TO_RESET:
				row.set(fieldname, None)
			row.item_code = replacement

		return self._submit(revision)

	def revise_parent(self, bom: str, new_by_old: dict[str, str]) -> str:
		"Revision of `bom` where child BOM links follow `new_by_old`."
		revision = self._copy(bom)
		for row in [*revision.items, *revision.operations]:
			if row.bom_no in new_by_old:
				row.bom_no = new_by_old[row.bom_no]

		return self._submit(revision)

	def _copy(self, bom: str):
		revision = frappe.copy_doc(frappe.get_doc("BOM", bom))
		revision.is_active = 1
		revision.is_default = self.make_default
		revision.bom_creator = None
		revision.bom_creator_item = None
		return revision

	def _submit(self, revision) -> str:
		revision.insert()
		revision.submit()
		return revision.name
