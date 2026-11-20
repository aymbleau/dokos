# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
# @dokos
"""Weekly health of a project.

Every Monday ``record_week`` stores the computed health of the open projects (see
erpnext.projects.project_health), which keeps a history. The project manager can
override the week's health with ``set_project_status``; the next week starts from the
computed health again, so an override never goes stale."""

import frappe
from frappe.model.document import Document
from frappe.utils import get_first_day_of_week, getdate

from erpnext.projects.project_health import ProjectHealth, get_projects_health


class ProjectStatusUpdate(Document):
	def validate(self):
		if not self.flags.ignore_permissions:
			# a direct save follows the linked project (user permissions included)
			frappe.has_permission("Project", "write", self.project, throw=True)
		self.week_start = get_first_day_of_week(self.week_start)
		self.is_overridden = int(bool(self.computed_health) and self.health != self.computed_health)
		self.set_overridden_by()

	def set_overridden_by(self):
		"""Always the user who changed the health or the note, never a client value."""
		if not (self.is_overridden or self.note):
			self.overridden_by = None
		elif self.is_new() or self.has_value_changed("health") or self.has_value_changed("note"):
			self.overridden_by = frappe.session.user
		else:
			self.overridden_by = self.get_db_value("overridden_by")


@frappe.whitelist()
def get_projects_status(projects: str | list, date: str | None = None) -> dict[str, dict]:
	"""Live health of the readable ``projects`` (``get_projects_health``), with the week's
	override when there is one: ``health`` is the override, ``computed_health`` the live
	value, plus ``overridden``, ``note`` and ``overridden_by``."""
	live = get_projects_health(projects, date)
	updates = _week_updates(list(live), date)
	return {name: _merge(result, updates.get(name)) for name, result in live.items()}


@frappe.whitelist()
def set_project_status(project: str, health: str, note: str | None = None, date: str | None = None) -> dict:
	"""Set the health of ``project`` for the week of ``date`` (today by default). Setting
	the computed health without a note removes the override."""
	frappe.has_permission("Project", "write", project, throw=True)
	computed = ProjectHealth([project], date).compute()[project]
	doc = _record(project, date, computed)
	doc.health = health
	doc.note = note or None
	doc.save(ignore_permissions=True)  # Project write checked above; Projects User cannot write the doctype
	return get_projects_status([project], date)[project]


def record_week(date: str | None = None) -> None:
	"""Scheduled every Monday: store the computed health of every open project."""
	projects = frappe.get_all("Project", filters={"status": "Open"}, pluck="name")
	for project, computed in ProjectHealth(projects, date).compute().items():
		_record(project, date, computed).save(ignore_permissions=True)


def _record(project: str, date: str | None, computed: dict) -> ProjectStatusUpdate:
	"""The week's update of ``project`` with fresh computed values; an override is kept."""
	week_start = get_first_day_of_week(getdate(date))
	name = frappe.db.exists("Project Status Update", {"project": project, "week_start": week_start})
	doc = (
		frappe.get_doc("Project Status Update", name)
		if name
		else frappe.new_doc("Project Status Update", project=project, week_start=week_start)
	)
	doc.update(
		{
			"computed_health": computed["health"],
			"reasons": "\n".join(r["message"] for r in computed["reasons"]) or None,
			"hours": computed["hours"],
			"last_log": computed["last_log"],
		}
	)
	if not doc.is_overridden:
		doc.health = computed["health"]
	return doc


def _week_updates(projects: list[str], date: str | None) -> dict:
	if not projects:
		return {}
	rows = frappe.get_all(
		"Project Status Update",
		filters={"project": ["in", projects], "week_start": get_first_day_of_week(getdate(date))},
		fields=["project", "health", "is_overridden", "note", "overridden_by"],
	)
	return {r.project: r for r in rows}


def _merge(result: dict, update) -> dict:
	overridden = bool(update and update.is_overridden)
	return {
		**result,
		"computed_health": result["health"],
		"health": update.health if overridden else result["health"],
		"overridden": overridden,
		"note": update.note if update else None,
		"overridden_by": update.overridden_by if update else None,
	}
