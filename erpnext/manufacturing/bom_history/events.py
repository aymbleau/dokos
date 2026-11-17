# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

import json

import frappe


def make_event(timestamp, kind: str, title: str, **details) -> dict:
	"""kind is one of change, workflow, bom or failed: the client picks the marker colour from it."""
	return {
		"timestamp": str(timestamp),
		"kind": kind,
		"title": title,
		"detail": details.get("detail", ""),
		"user": details.get("user"),
		"reference_doctype": details.get("reference_doctype"),
		"reference_name": details.get("reference_name"),
		"design": details.get("design"),
	}


def sort_events(events: list[dict]) -> list[dict]:
	return sorted(events, key=lambda event: event["timestamp"], reverse=True)


def get_versions(doctype: str, names: list[str]) -> list["VersionChanges"]:
	"""Read the Version rows of documents the caller already checked."""
	if not names:
		return []

	rows = frappe.get_all(
		"Version",
		filters={"ref_doctype": doctype, "docname": ("in", names)},
		fields=["docname", "data", "owner", "creation"],
		order_by="creation",
	)
	return [VersionChanges(row) for row in rows]


def get_versions_by_updater(doctype: str, updater_doctype: str, updater_name: str) -> list["VersionChanges"]:
	rows = frappe.get_all(
		"Version",
		filters={"ref_doctype": doctype, "data": ("like", f'%"docname":"{updater_name}"%')},
		fields=["docname", "data", "owner", "creation"],
		order_by="creation",
	)
	versions = [VersionChanges(row) for row in rows]
	return [version for version in versions if version.updated_by(updater_doctype, updater_name)]


class VersionChanges:
	"""One Version row, read as field changes and child row changes."""

	def __init__(self, row):
		self.docname = row.docname
		self.owner = row.owner
		self.creation = row.creation
		self.data = json.loads(row.data or "{}")

	def updated_by(self, doctype: str, name: str) -> bool:
		reference = self.data.get("updater_reference") or {}
		return reference.get("doctype") == doctype and reference.get("docname") == name

	@property
	def updater_reference(self) -> dict:
		return self.data.get("updater_reference") or {}

	def get_change(self, fieldname: str) -> tuple | None:
		for field, old, new in self.data.get("changed") or []:
			if field == fieldname:
				return old, new
		return None

	def get_added_rows(self, table: str) -> list[dict]:
		return [row for parentfield, row in self.data.get("added") or [] if parentfield == table]

	def get_removed_rows(self, table: str) -> list[dict]:
		return [row for parentfield, row in self.data.get("removed") or [] if parentfield == table]

	def get_row_changes(self, table: str, fieldname: str) -> list[tuple]:
		"""Return (row name, old value, new value) for one field of a child table."""
		changes = []
		for parentfield, _idx, row_name, fields in self.data.get("row_changed") or []:
			if parentfield != table:
				continue
			for field, old, new in fields:
				if field == fieldname:
					changes.append((row_name, old, new))
		return changes
