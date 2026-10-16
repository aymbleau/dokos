# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""@dokos: the extension point of the intra-EU declarations.

An app adds columns to the computation lines through the hook list
``france_intra_eu_line_extensions`` of its ``hooks.py``. Each entry is the dotted path of a
function called at each preparation as ``extension(declaration, computation_lines)``. It returns::

    {
        "columns": [{"fieldname": "entrepreneur", "label": "Entrepreneur"}],
        "values": {source_row: {"entrepreneur": "ENT-001"}},
    }

The values go to the ``extension_values`` (JSON) of each line, matched on ``source_row``; the
columns are kept on the declaration (``extension_columns``), so the form, the control statement
and the export show them. An extension that fails is logged and the preparation goes on without
it: the declaration is erpnext's, the extra columns are the app's.
"""

import frappe

HOOK = "france_intra_eu_line_extensions"


def apply_extensions(doc) -> None:
	"""Run the extensions on the computation lines of ``doc`` and store what they return."""
	columns: list[dict] = []
	values: dict[str, dict] = {}
	for path in frappe.get_hooks(HOOK) or []:
		result = run_extension(path, doc)
		if result:
			merge(columns, values, result)
	doc.extension_columns = frappe.as_json(columns, indent=None) if columns else None
	for row in doc.computation_lines:
		row_values = values.get(row.source_row) if row.source_row else None
		row.extension_values = frappe.as_json(row_values, indent=None) if row_values else None


def run_extension(path: str, doc) -> dict | None:
	"""The result of one extension, or ``None`` when it fails (the error is logged)."""
	try:
		result = frappe.get_attr(path)(doc, doc.computation_lines)
		return normalise(result)
	except Exception:
		frappe.log_error(
			title=f"Intra-EU line extension failed: {path}",
			reference_doctype=doc.doctype,
			reference_name=doc.name,
		)
		return None


def normalise(result) -> dict | None:
	"""Columns with a field name and a label, and values limited to these columns."""
	if not result:
		return None
	columns = [
		{"fieldname": column["fieldname"], "label": column.get("label") or column["fieldname"]}
		for column in result.get("columns") or []
	]
	fieldnames = {column["fieldname"] for column in columns}
	values = {
		source_row: {field: value for field, value in (row_values or {}).items() if field in fieldnames}
		for source_row, row_values in (result.get("values") or {}).items()
	}
	return {"columns": columns, "values": values}


def merge(columns: list[dict], values: dict[str, dict], result: dict) -> None:
	"""Add the columns and the values of one extension; the first one to name a column keeps it."""
	known = {column["fieldname"] for column in columns}
	new = [column for column in result["columns"] if column["fieldname"] not in known]
	columns.extend(new)
	new_fields = {column["fieldname"] for column in new}
	for source_row, row_values in result["values"].items():
		kept = {field: value for field, value in row_values.items() if field in new_fields}
		if kept:
			values.setdefault(source_row, {}).update(kept)


def get_columns(doc) -> list[dict]:
	"""The extension columns stored on the declaration."""
	return frappe.parse_json(doc.get("extension_columns") or "[]") or []


def get_values(row) -> dict:
	"""The extension values of a computation line."""
	return frappe.parse_json(row.get("extension_values") or "{}") or {}


def get_labelled_values(columns: list[dict], row) -> list[list]:
	"""``[label, value]`` of each extension column that has a value on ``row``, in column order."""
	row_values = get_values(row)
	return [
		[column["label"], row_values[column["fieldname"]]]
		for column in columns
		if row_values.get(column["fieldname"]) not in (None, "")
	]
