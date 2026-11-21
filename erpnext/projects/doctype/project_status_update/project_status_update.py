# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
# @dokos
"""Weekly health of a project.

Every Monday ``record_week`` stores the computed health of the open projects (see
erpnext.projects.project_health), which keeps a history. That value is the health shown
for the whole week; the project manager can override it with ``set_project_status``. The
next Monday computes again, so an override never goes stale."""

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
	"""Health of the week of the readable ``projects``: the value stored on Monday by
	``record_week``, or the manager's override. ``computed_health`` and ``reasons`` are
	Monday's too. A project without a record this week (created since Monday, or the job
	has not run) gets the live value and ``weekly: False``. Task counts, hours and last log
	are always live."""
	live = get_projects_health(projects, date)
	updates = _week_updates(list(live), date)
	return {name: _merge(result, updates.get(name)) for name, result in live.items()}


@frappe.whitelist()
def set_project_status(project: str, health: str, note: str | None = None, date: str | None = None) -> dict:
	"""Set the health of ``project`` for the week of ``date`` (today by default). Monday's
	computed values are kept; setting the computed health without a note removes the
	override."""
	frappe.has_permission("Project", "write", project, throw=True)
	doc = _week_doc(project, date)
	if doc.is_new():  # no Monday record yet: this week starts from the live value
		_set_computed(doc, ProjectHealth([project], date).compute()[project])
	doc.health = health
	doc.note = note or None
	doc.save(ignore_permissions=True)  # Project write checked above; Projects User cannot write the doctype
	return get_projects_status([project], date)[project]


def record_week(date: str | None = None) -> None:
	"""Scheduled every Monday: store the computed health of every open project."""
	projects = frappe.get_all("Project", filters={"status": "Open"}, pluck="name")
	for project, computed in ProjectHealth(projects, date).compute().items():
		doc = _week_doc(project, date)
		_set_computed(doc, computed)
		doc.save(ignore_permissions=True)


def _week_doc(project: str, date: str | None) -> ProjectStatusUpdate:
	week_start = get_first_day_of_week(getdate(date))
	name = frappe.db.exists("Project Status Update", {"project": project, "week_start": week_start})
	if name:
		return frappe.get_doc("Project Status Update", name)
	return frappe.new_doc("Project Status Update", project=project, week_start=week_start)


def _set_computed(doc: ProjectStatusUpdate, computed: dict) -> None:
	"""Fresh computed values; an override is kept."""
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


def _week_updates(projects: list[str], date: str | None) -> dict:
	if not projects:
		return {}
	rows = frappe.get_all(
		"Project Status Update",
		filters={"project": ["in", projects], "week_start": get_first_day_of_week(getdate(date))},
		fields=[
			"project",
			"week_start",
			"health",
			"computed_health",
			"reasons",
			"is_overridden",
			"note",
			"overridden_by",
		],
	)
	return {r.project: r for r in rows}


def _merge(result: dict, update) -> dict:
	if not update:
		return {
			**result,
			"computed_health": result["health"],
			"overridden": False,
			"note": None,
			"overridden_by": None,
			"weekly": False,
			"week_start": None,
		}
	return {
		**result,
		"health": update.health,
		"computed_health": update.computed_health,
		"reasons": [{"code": None, "message": m} for m in (update.reasons or "").splitlines() if m],
		"overridden": bool(update.is_overridden),
		"note": update.note,
		"overridden_by": update.overridden_by,
		"weekly": True,
		"week_start": str(update.week_start),
	}
