# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

import frappe
from frappe import _

from erpnext.manufacturing.bom_history.changes import get_design_changes
from erpnext.manufacturing.bom_history.events import get_versions, make_event, sort_events
from erpnext.manufacturing.bom_history.replacements import ReplacementHistory

DESIGN_FIELDS = ["name", "revision", "status", "docstatus", "previous_revision", "creation", "owner"]
BOM_FIELDS = ["name", "item", "bom_creator", "is_default", "is_active", "total_cost", "currency"]
MAX_REVISIONS = 200


class DesignHistory:
	"""History of every revision of a BOM Creator design, read from existing records."""

	def __init__(self, design: str):
		self.designs = DesignChain(design).load()
		self.names = [design.name for design in self.designs]
		self.boms = frappe.get_list(
			"BOM",
			filters={"bom_creator": ("in", self.names), "docstatus": ("<", 2)},
			fields=[*BOM_FIELDS, "creation", "owner"],
			order_by="creation",
		)

	def get(self) -> dict:
		return {"revisions": self.get_revisions(), "events": sort_events(self.get_events())}

	def get_revisions(self) -> list[dict]:
		changes = {change.to_bom_creator: change for change in get_design_changes(self.names)}
		return [
			{
				**design,
				"boms": [bom for bom in self.boms if bom.bom_creator == design.name],
				"change": changes.get(design.name),
			}
			for design in self.designs
		]

	def get_events(self) -> list[dict]:
		return [
			*self.get_revision_events(),
			*DesignVersionEvents(self.designs).get_events(),
			*self.get_bom_events(),
			*ReplacementHistory([bom.name for bom in self.boms]).get_events(),
		]

	def get_revision_events(self) -> list[dict]:
		events = []
		for design in self.designs:
			title = _("Design created")
			if design.previous_revision:
				title = _("Revision {0} created from {1}").format(design.revision, design.previous_revision)

			events.append(
				make_event(
					design.creation,
					"change",
					title,
					user=design.owner,
					reference_doctype="BOM Creator",
					reference_name=design.name,
					design=design.name,
				)
			)
		return events

	def get_bom_events(self) -> list[dict]:
		return [
			make_event(
				bom.creation,
				"bom",
				_("BOM created"),
				detail=get_bom_detail(bom),
				user=bom.owner,
				reference_doctype="BOM",
				reference_name=bom.name,
				design=bom.bom_creator,
			)
			for bom in self.boms
		]


class DesignChain:
	"""Every revision linked to a design through Previous Revision, newest first."""

	def __init__(self, design: str):
		self.design = design

	def load(self) -> list:
		current = get_design({"name": self.design})
		if not current:
			return []

		older = self.get_older(current)
		newer = self.get_newer(current)
		return [*reversed(newer), current, *older]

	def get_older(self, design) -> list:
		designs = []
		while design.previous_revision and len(designs) < MAX_REVISIONS:
			design = get_design({"name": design.previous_revision})
			if not design:
				break
			designs.append(design)
		return designs

	def get_newer(self, design) -> list:
		designs = []
		while len(designs) < MAX_REVISIONS:
			design = get_design({"previous_revision": design.name, "docstatus": ("<", 2)})
			if not design:
				break
			designs.append(design)
		return designs


class DesignVersionEvents:
	"""Part, workflow and submission events found in the Version log of the designs."""

	def __init__(self, designs: list):
		self.designs = {design.name: design for design in designs}
		self.part_names = get_part_names(list(self.designs))

	def get_events(self) -> list[dict]:
		events = []
		for version in get_versions("BOM Creator", list(self.designs)):
			events.extend(self.get_version_events(version))
		return events

	def get_version_events(self, version) -> list[dict]:
		design = self.designs[version.docname]
		event = self.event_maker(version)
		events = []

		if parts := self.get_part_changes(version):
			events.append(event("change", _("Parts changed"), "; ".join(parts)))

		if workflow := version.get_change("workflow_state"):
			events.append(event("workflow", _("Workflow: {0} → {1}").format(*workflow)))

		docstatus = version.get_change("docstatus")
		if docstatus and str(docstatus[1]) == "1":
			events.append(event("change", _("Revision {0} submitted").format(design.revision)))
			if design.previous_revision:
				events.append(
					event("change", _("{0} superseded by {1}").format(design.previous_revision, design.name))
				)
		elif docstatus and str(docstatus[1]) == "2":
			events.append(event("failed", _("Revision {0} cancelled").format(design.revision)))

		return events

	def event_maker(self, version):
		def event(kind: str, title: str, detail: str = "") -> dict:
			return make_event(
				version.creation,
				kind,
				title,
				detail=detail,
				user=version.owner,
				reference_doctype="BOM Creator",
				reference_name=version.docname,
				design=version.docname,
			)

		return event

	def get_part_changes(self, version) -> list[str]:
		added = [_("added {0}").format(get_row_part(row)) for row in version.get_added_rows("items")]
		removed = [_("removed {0}").format(get_row_part(row)) for row in version.get_removed_rows("items")]
		quantities = [
			_("{0}: {1} → {2}").format(self.part_names.get(row_name, row_name), old, new)
			for row_name, old, new in version.get_row_changes("items", "qty")
		]
		return [*added, *removed, *quantities]


def get_design(filters: dict):
	designs = frappe.get_list(
		"BOM Creator", filters=filters, fields=DESIGN_FIELDS, order_by="creation desc", limit=1
	)
	return designs[0] if designs else None


def get_part_names(designs: list[str]) -> dict:
	if not designs:
		return {}

	rows = frappe.get_all(
		"BOM Creator Item",
		filters={"parenttype": "BOM Creator", "parent": ("in", designs)},
		fields=["name", "part_name", "part_number"],
	)
	return {row.name: row.part_name or row.part_number for row in rows}


def get_row_part(row: dict) -> str:
	name = row.get("part_name") or row.get("part_number") or row.get("item_code")
	return f"{name} ×{frappe.format(row.get('qty'), 'Float')}"


def get_bom_detail(bom) -> str:
	cost = frappe.format(bom.total_cost, {"fieldtype": "Currency", "options": bom.currency})
	detail = f"{bom.name} · {cost}"
	if bom.is_default:
		detail += " · " + _("default BOM")
	return detail
