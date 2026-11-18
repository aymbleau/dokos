# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

import frappe
from frappe import _

from erpnext.manufacturing.bom_history.events import get_versions, make_event, sort_events
from erpnext.manufacturing.bom_history.replacements import ReplacementHistory


class BOMHistory:
	"""History of one BOM: its creation, its replacements and the sub-assembly BOMs replaced in it."""

	def __init__(self, bom: str):
		self.bom = frappe.db.get_value(
			"BOM", bom, ["name", "bom_creator", "creation", "owner", "total_cost", "currency"], as_dict=True
		)

	def get_events(self) -> list[dict]:
		return sort_events(
			[
				self.get_creation_event(),
				*self.get_version_events(),
				*ReplacementHistory([self.bom.name]).get_events(),
			]
		)

	def get_creation_event(self) -> dict:
		detail = ""
		if self.bom.bom_creator:
			revision = frappe.db.get_value("BOM Creator", self.bom.bom_creator, "revision")
			detail = _("From design {0}, revision {1}").format(self.bom.bom_creator, revision)

		return make_event(
			self.bom.creation,
			"bom",
			_("BOM created"),
			detail=detail,
			user=self.bom.owner,
			reference_doctype="BOM Creator" if self.bom.bom_creator else "BOM",
			reference_name=self.bom.bom_creator or self.bom.name,
			design=self.bom.bom_creator,
		)

	def get_version_events(self) -> list[dict]:
		events = []
		for version in get_versions("BOM", [self.bom.name]):
			events.extend(get_bom_version_events(version))
		return events


def get_bom_version_events(version) -> list[dict]:
	reference = version.updater_reference

	def event(kind: str, title: str, detail: str = "") -> dict:
		return make_event(
			version.creation,
			kind,
			title,
			detail=detail,
			user=version.owner,
			reference_doctype=reference.get("doctype") or "BOM",
			reference_name=reference.get("docname") or version.docname,
		)

	events = []
	cost = version.get_change("total_cost")
	cost_detail = _("cost {0} → {1}").format(*cost) if cost else ""
	if replaced := get_replaced_sub_assemblies(version):
		events.append(
			event(
				"bom",
				_("Sub-assembly BOM replaced"),
				" · ".join(detail for detail in (replaced, cost_detail) if detail),
			)
		)
	elif cost:
		events.append(event("bom", _("Cost updated"), cost_detail))

	if default := version.get_change("is_default"):
		title = _("Set as default BOM") if is_checked(default[1]) else _("No longer the default BOM")
		events.append(event("bom", title))

	if active := version.get_change("is_active"):
		title = _("BOM activated") if is_checked(active[1]) else _("BOM deactivated")
		events.append(event("bom", title))

	docstatus = version.get_change("docstatus")
	if docstatus and str(docstatus[1]) == "2":
		events.append(event("failed", _("BOM cancelled")))

	return events


def get_replaced_sub_assemblies(version) -> str:
	changes = version.get_row_changes("items", "bom_no") + version.get_row_changes("operations", "bom_no")
	return ", ".join(f"{old} → {new}" for _row, old, new in changes)


def is_checked(value) -> bool:
	# Version keeps a raw 0 for an unchecked box and a formatted label for a checked one.
	return bool(value) and str(value) != "0"
