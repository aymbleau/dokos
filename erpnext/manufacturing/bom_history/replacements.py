# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

import frappe
from frappe import _

from erpnext.manufacturing.bom_history.events import get_versions_by_updater, make_event


class ReplacementHistory:
	"""Events of the BOM Update Tool replacements that use or replace the given BOMs."""

	def __init__(self, boms: list[str]):
		self.boms = boms

	def get_events(self) -> list[dict]:
		return [self.get_log_event(log) for log in self.get_logs()]

	def get_logs(self) -> list:
		if not self.boms:
			return []

		return frappe.get_list(
			"BOM Update Log",
			filters={"update_type": "Replace BOM", "docstatus": 1},
			or_filters={"current_bom": ("in", self.boms), "new_bom": ("in", self.boms)},
			fields=["name", "current_bom", "new_bom", "status", "owner", "creation", "modified"],
			order_by="creation",
		)

	def get_log_event(self, log) -> dict:
		parents = [get_parent_change(version) for version in get_parent_versions(log.name)]
		detail = _("{0} replaced by {1}").format(log.current_bom, log.new_bom)
		if parents:
			detail += " · " + " · ".join(parents)

		return make_event(
			log.modified if log.status in ("Completed", "Failed") else log.creation,
			"failed" if log.status == "Failed" else "bom",
			get_log_title(log.status),
			detail=detail,
			user=log.owner,
			reference_doctype="BOM Update Log",
			reference_name=log.name,
		)


def get_log_title(status: str) -> str:
	titles = {
		"In Progress": _("BOM replacement in progress"),
		"Completed": _("BOM replaced in parent BOMs"),
		"Failed": _("BOM replacement failed"),
		"Cancelled": _("BOM replacement cancelled"),
	}
	return titles.get(status) or _("BOM replacement queued")


def get_parent_versions(log_name: str) -> list:
	versions = get_versions_by_updater("BOM", "BOM Update Log", log_name)
	return [version for version in versions if frappe.has_permission("BOM", "read", doc=version.docname)]


def get_parent_change(version) -> str:
	cost = version.get_change("total_cost")
	if not cost:
		return version.docname

	return _("{0}: cost {1} → {2}").format(version.docname, cost[0], cost[1])
