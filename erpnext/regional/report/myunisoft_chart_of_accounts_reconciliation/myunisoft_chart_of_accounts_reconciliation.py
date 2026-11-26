# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

import frappe
from frappe import _

from erpnext.regional.france.integrations.myunisoft.coa import compare
from erpnext.regional.france.integrations.myunisoft.connection import check_access


# Rendered in the row so the operator sees the verdict, not a slug.
def get_diagnosis_labels() -> dict[str, str]:
	# Built per call so labels follow the current user's language.
	return {
		"match": _("Match"),
		"consolidated": _("Consolidated"),
		"label_differs": _("Label differs"),
		"missing_in_myunisoft": _("Missing in MyUnisoft"),
		"missing_in_dokos": _("Missing in Dokos"),
		"blocked_in_myunisoft": _("Blocked in MyUnisoft"),
		"invalid_number": _("Invalid number"),
		"missing_number": _("No account number"),
	}


#: Diagnoses that need the operator to do something.
ACTIONABLE = (
	"invalid_number",
	"missing_number",
	"missing_in_myunisoft",
	"missing_in_dokos",
	"blocked_in_myunisoft",
)


def execute(filters=None):
	filters = frappe._dict(filters or {})
	if not filters.company:
		frappe.throw(_("{0} is mandatory").format(_("Company")))
	check_access(filters.company)

	comparison = compare(filters.company)
	rows = comparison["rows"]

	if filters.get("only_differences"):
		rows = [row for row in rows if row["diagnosis"] != "match"]

	if filters.get("account_class"):
		prefix = str(filters.account_class)
		rows = [row for row in rows if (row.get("myunisoft_account_number") or "").startswith(prefix)]

	return get_columns(), [_format(row) for row in rows], None, None, get_summary(comparison)


def get_columns():
	return [
		{"label": _("Diagnosis"), "fieldname": "diagnosis", "fieldtype": "Data", "width": 170},
		{
			"label": _("MyUnisoft Number"),
			"fieldname": "myunisoft_account_number",
			"fieldtype": "Data",
			"width": 160,
		},
		{
			"label": _("Dokos Account"),
			"fieldname": "account",
			"fieldtype": "Link",
			"options": "Account",
			"width": 260,
		},
		{"label": _("Dokos Label"), "fieldname": "account_name", "fieldtype": "Data", "width": 220},
		{"label": _("MyUnisoft Label"), "fieldname": "myunisoft_label", "fieldtype": "Data", "width": 220},
		{"label": _("Details"), "fieldname": "message", "fieldtype": "Data", "width": 380},
	]


def _format(row: dict) -> dict:
	return {
		"diagnosis": get_diagnosis_labels().get(row["diagnosis"], row["diagnosis"]),
		"diagnosis_key": row["diagnosis"],
		"myunisoft_account_number": row.get("myunisoft_account_number"),
		"account": row.get("account"),
		"account_name": row.get("account_name"),
		"myunisoft_label": row.get("myunisoft_label"),
		"message": row.get("message"),
	}


def get_summary(comparison: dict) -> list[dict]:
	"""Headline counters, so the state of the chart is visible without reading the rows."""
	summary = comparison["summary"]
	actionable = sum(summary.get(key, 0) for key in ACTIONABLE)
	return [
		{
			"value": summary.get("match", 0) + summary.get("consolidated", 0),
			"label": _("Aligned"),
			"datatype": "Int",
			"indicator": "Green",
		},
		{
			"value": actionable,
			"label": _("Need action"),
			"datatype": "Int",
			"indicator": "Red" if actionable else "Green",
		},
		{
			"value": summary.get("label_differs", 0),
			"label": _("Label differs"),
			"datatype": "Int",
			"indicator": "Orange" if summary.get("label_differs") else "Green",
		},
		{
			"value": comparison["remote_account_count"],
			"label": _("Accounts in MyUnisoft"),
			"datatype": "Int",
		},
	]
