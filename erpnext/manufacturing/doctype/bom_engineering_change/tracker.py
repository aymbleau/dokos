# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

"""Record every step of a BOM change in a BOM Engineering Change.

The manufacturing controllers call these functions. Tracking must never stop the manufacturing
flow, so each call runs in a savepoint: on error it is rolled back and logged.
"""

import functools
from contextlib import suppress

import frappe
from frappe import _
from frappe.model.workflow import get_workflow_name

DOCTYPE = "BOM Engineering Change"
SAVEPOINT = "bom_engineering_change"


def tracked(method):
	@functools.wraps(method)
	def wrapper(*args, **kwargs):
		frappe.db.savepoint(SAVEPOINT)
		try:
			method(*args, **kwargs)
		except Exception:
			# A commit inside the flow releases the savepoint: there is then nothing to roll back.
			with suppress(Exception):
				frappe.db.rollback(save_point=SAVEPOINT)
			frappe.log_error(title="BOM Engineering Change")

	return wrapper


@tracked
def design_saved(design):
	"""Called on every save of a BOM Creator: opens the change of a revision, logs parts and workflow."""
	if not design.previous_revision:
		return

	change = get_design_change(design.name) or open_design_change(design)
	if change.set_parts(design.get_revision_changes()):
		change.add_event("Parts Changed", change.get_parts_summary(), design.doctype, design.name)

	if transition := get_workflow_transition(design):
		change.workflow_state = transition[1]
		change.add_event(
			"Workflow Transition", _("{0} → {1}").format(*transition), design.doctype, design.name
		)

	change.save_change()


@tracked
def design_submitted(design):
	change = design.previous_revision and get_design_change(design.name)
	if not change:
		return

	change.update({"status": "Approved", "reason": design.remarks or change.reason})
	set_design_item(change, design)
	change.add_event(
		"Design Submitted", _("Revision {0} submitted").format(design.revision), design.doctype, design.name
	)
	change.add_event(
		"Previous Revision Superseded",
		_("{0} superseded by {1}").format(design.previous_revision, design.name),
		design.doctype,
		design.previous_revision,
	)
	change.save_change()


@tracked
def design_cancelled(design):
	change = design.previous_revision and get_design_change(design.name)
	if not change:
		return

	change.status = "Cancelled"
	change.add_event(
		"Design Cancelled", _("Revision {0} cancelled").format(design.revision), design.doctype, design.name
	)
	change.save_change()


@tracked
def bom_submitted(bom):
	change = bom.bom_creator and get_design_change(bom.bom_creator)
	if not change:
		return

	change.add_event("BOM Created", _("{0} for {1}").format(bom.name, bom.item), bom.doctype, bom.name)
	if bom.item == change.item:
		change.update({"to_bom": bom.name, "cost_after": bom.total_cost})

	if bom.is_default:
		add_default_event(change, bom)

	if change.status == "Approved":
		change.status = "BOM Created"

	change.save_change()


@tracked
def bom_default_changed(bom):
	if not (bom.is_default and bom.has_value_changed("is_default")):
		return

	if change := find_bom_change(bom.name, bom.bom_creator):
		add_default_event(change, bom)
		change.save_change()


@tracked
def replacement_queued(log):
	bom_creator = frappe.db.get_value("BOM", log.new_bom, "bom_creator")
	change = find_bom_change(log.new_bom, bom_creator) or open_replacement_change(log)
	change.bom_update_log = log.name
	if not change.from_bom:
		change.update({"from_bom": log.current_bom, "cost_before": get_bom_cost(log.current_bom)})

	change.add_event(
		"Replacement Queued",
		_("{0} replaced by {1} in parent BOMs").format(log.current_bom, log.new_bom),
		log.doctype,
		log.name,
	)
	change.save_change()


@tracked
def replaced_in_parents(log_name: str, impacts: list[dict]):
	if change := get_log_change(log_name):
		for impact in impacts:
			change.append("impacts", {**impact, "bom_update_log": log_name})
		change.save_change()


@tracked
def replacement_completed(log):
	change = get_log_change(log.name)
	if not change:
		return

	parents = len([row for row in change.impacts if row.bom_update_log == log.name])
	change.update({"status": "Rolled Out", "open_work_orders": change.get_open_work_orders(log.current_bom)})
	change.add_event(
		"Replacement Completed",
		_("{0} parent BOMs updated. {1} open work orders still use {2}.").format(
			parents, change.open_work_orders, log.current_bom
		),
		log.doctype,
		log.name,
	)
	change.save_change()


@tracked
def replacement_failed(log):
	if change := get_log_change(log.name):
		change.status = "Failed"
		change.add_event(
			"Replacement Failed", _("See the BOM Update Log for the error."), log.doctype, log.name
		)
		change.save_change()


def get_design_change(design: str):
	name = frappe.db.get_value(DOCTYPE, {"to_bom_creator": design})
	return frappe.get_doc(DOCTYPE, name) if name else None


def find_bom_change(bom: str, bom_creator: str | None = None):
	if bom_creator and (change := get_design_change(bom_creator)):
		return change

	name = frappe.db.get_value(
		DOCTYPE, {"to_bom": bom, "status": ("not in", ("Rolled Out", "Cancelled"))}, order_by="creation desc"
	)
	return frappe.get_doc(DOCTYPE, name) if name else None


def get_log_change(log_name: str):
	"""The change that queued this replacement: one change can queue several of them."""
	name = frappe.db.get_value(
		"BOM Engineering Change Event",
		{"parenttype": DOCTYPE, "reference_doctype": "BOM Update Log", "reference_name": log_name},
		"parent",
	)
	return frappe.get_doc(DOCTYPE, name) if name else None


def open_design_change(design):
	change = frappe.new_doc(DOCTYPE)
	change.update(
		{
			"status": "Open",
			"company": design.company,
			"currency": design.currency,
			"from_bom_creator": design.previous_revision,
			"to_bom_creator": design.name,
			"revision": design.revision,
			"reason": design.remarks,
		}
	)
	set_design_item(change, design)
	change.add_event(
		"Revision Created",
		_("Revision {0} created from {1}").format(design.revision, design.previous_revision),
		design.doctype,
		design.name,
	)
	return change


def set_design_item(change, design):
	"""The item can be set after the revision is created, for example by a design file import."""
	if change.item or not design.item_code:
		return

	from_bom = frappe.db.get_value("Item", design.item_code, "default_bom")
	change.update(
		{
			"item": design.item_code,
			"title": _("{0}: revision {1}").format(design.design_name or design.item_code, design.revision),
			"from_bom": from_bom,
			"cost_before": get_bom_cost(from_bom),
		}
	)


def open_replacement_change(log):
	bom = frappe.db.get_value("BOM", log.new_bom, ["item", "company", "currency", "total_cost"], as_dict=True)
	change = frappe.new_doc(DOCTYPE)
	change.update(
		{
			"status": "Open",
			"title": _("{0}: {1} replaced by {2}").format(bom.item, log.current_bom, log.new_bom),
			"item": bom.item,
			"company": bom.company,
			"currency": bom.currency,
			"to_bom": log.new_bom,
			"cost_after": bom.total_cost,
		}
	)
	return change


def add_default_event(change, bom):
	change.add_event(
		"Default BOM Changed",
		_("{0} is the default BOM of {1}").format(bom.name, bom.item),
		bom.doctype,
		bom.name,
	)


def get_workflow_transition(doc) -> tuple | None:
	workflow = get_workflow_name(doc.doctype, doc)
	before = doc.get_doc_before_save()
	if not (workflow and before):
		return None

	field = frappe.get_cached_value("Workflow", workflow, "workflow_state_field")
	if before.get(field) == doc.get(field):
		return None

	return before.get(field), doc.get(field)


def get_bom_cost(bom: str | None) -> float:
	if not bom:
		return 0

	return frappe.db.get_value("BOM", bom, "total_cost") or 0
