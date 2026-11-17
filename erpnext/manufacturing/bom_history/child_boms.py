# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

import frappe

MAX_DEPTH = 10


class ChildBOMTree:
	"""Sub-assembly BOMs used by a BOM, depth first, with a flag when a newer default BOM exists."""

	def __init__(self, bom: str):
		self.bom = bom
		self.rows = []

	def get(self) -> list[dict]:
		self.visit(self.bom, 0, {self.bom})
		return self.rows

	def visit(self, parent_bom: str, level: int, path: set):
		if level >= MAX_DEPTH:
			return

		items = get_sub_assembly_rows(parent_bom)
		boms = get_readable_boms([row.bom_no for row in items])
		defaults = get_default_boms([row.item_code for row in items])
		revisions = get_revisions([bom.bom_creator for bom in boms.values() if bom.bom_creator])

		for row in items:
			bom = boms.get(row.bom_no)
			self.rows.append(get_tree_row(row, bom, level, parent_bom, defaults, revisions))
			# A BOM inside its own tree would loop: stop at the repeat.
			if bom and row.bom_no not in path:
				self.visit(row.bom_no, level + 1, path | {row.bom_no})


def get_tree_row(row, bom, level: int, parent_bom: str, defaults: dict, revisions: dict) -> dict:
	default_bom = defaults.get(row.item_code)
	return {
		"bom": row.bom_no,
		"item_code": row.item_code,
		"item_name": row.item_name,
		"qty": row.qty,
		"uom": row.uom,
		"level": level,
		"parent_bom": parent_bom,
		"readable": bool(bom),
		"is_default": bool(bom and bom.is_default),
		"is_active": bool(bom and bom.is_active),
		"design": bom.bom_creator if bom else None,
		"revision": revisions.get(bom.bom_creator) if bom else None,
		"default_bom": default_bom,
		"outdated": bool(default_bom and default_bom != row.bom_no),
	}


def get_sub_assembly_rows(bom: str) -> list:
	return frappe.get_all(
		"BOM Item",
		filters={"parenttype": "BOM", "parent": bom, "bom_no": ("is", "set")},
		fields=["item_code", "item_name", "qty", "uom", "bom_no"],
		order_by="idx",
	)


def get_readable_boms(names: list[str]) -> dict:
	if not names:
		return {}

	boms = frappe.get_list(
		"BOM",
		filters={"name": ("in", names)},
		fields=["name", "is_default", "is_active", "bom_creator"],
	)
	return {bom.name: bom for bom in boms}


def get_default_boms(items: list[str]) -> dict:
	if not items:
		return {}

	return dict(
		frappe.get_all(
			"BOM",
			filters={"item": ("in", items), "is_default": 1, "is_active": 1, "docstatus": 1},
			fields=["item", "name"],
			as_list=True,
		)
	)


def get_revisions(designs: list[str]) -> dict:
	if not designs:
		return {}

	return dict(
		frappe.get_all(
			"BOM Creator", filters={"name": ("in", designs)}, fields=["name", "revision"], as_list=True
		)
	)
