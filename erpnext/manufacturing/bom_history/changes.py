# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

import frappe

CHANGE_FIELDS = ["name", "title", "status", "to_bom_creator", "from_bom", "to_bom", "modified"]


def get_bom_changes(bom: str, bom_creator: str | None = None) -> list[dict]:
	"""Engineering changes that replaced this BOM, created it, or updated it as a parent BOM."""
	names = frappe.get_all(
		"BOM Engineering Change Impact",
		filters={"parenttype": "BOM Engineering Change", "parent_bom": bom},
		pluck="parent",
		distinct=True,
	)
	or_filters = {"from_bom": bom, "to_bom": bom}
	if names:
		or_filters["name"] = ("in", names)
	if bom_creator:
		or_filters["to_bom_creator"] = bom_creator

	return get_changes(or_filters=or_filters)


def get_design_changes(designs: list[str]) -> list[dict]:
	if not designs:
		return []

	return get_changes(filters={"to_bom_creator": ("in", designs)})


def get_changes(**filters) -> list[dict]:
	if not frappe.has_permission("BOM Engineering Change", "read"):
		return []

	return frappe.get_list(
		"BOM Engineering Change", fields=CHANGE_FIELDS, order_by="creation desc", **filters
	)
