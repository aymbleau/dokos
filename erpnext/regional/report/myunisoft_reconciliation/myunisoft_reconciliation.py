# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

import frappe
from frappe import _

from erpnext.regional.france.integrations.myunisoft.connection import check_access
from erpnext.regional.france.integrations.myunisoft.reconciliation import (
	MODE_CUMULATIVE,
	reconcile,
)


def get_diagnosis_labels() -> dict[str, str]:
	# Built per call so labels follow the current user's language.
	return {
		"balanced": _("Balanced"),
		"rounding": _("Rounding"),
		"accountant_entry": _("Accountant entry"),
		"not_pushed": _("Not pushed"),
		"skipped": _("Skipped"),
		"unmapped_journal": _("Unmapped journal"),
		"missing_in_myunisoft": _("Missing in MyUnisoft"),
		"missing_in_dokos": _("Missing in Dokos"),
		"opening_mismatch": _("Opening mismatch"),
		"unexplained": _("Unexplained"),
	}


#: Neither an error nor something to act on — expected divergence or noise.
BENIGN = ("balanced", "rounding", "accountant_entry")


def execute(filters=None):
	filters = frappe._dict(filters or {})
	if not filters.company:
		frappe.throw(_("{0} is mandatory").format(_("Company")))
	check_access(filters.company)

	result = reconcile(
		filters.company,
		from_date=filters.get("from_date"),
		to_date=filters.get("to_date"),
		fiscal_year=filters.get("fiscal_year"),
		mode=filters.get("mode") or MODE_CUMULATIVE,
		fold_auxiliaries=bool(filters.get("compare_at_collective_level", 1)),
	)

	rows = result["rows"]
	if filters.get("only_discrepancies"):
		rows = [row for row in rows if row["diagnosis"] not in ("balanced", "rounding")]

	return (
		get_columns(),
		[_format(row) for row in rows],
		get_message(result),
		None,
		get_summary(result),
	)


def get_columns():
	return [
		{"label": _("Diagnosis"), "fieldname": "diagnosis", "fieldtype": "Data", "width": 170},
		{
			"label": _("Account"),
			"fieldname": "myunisoft_account_number",
			"fieldtype": "Data",
			"width": 140,
		},
		{
			"label": _("Dokos"),
			"fieldname": "dokos_balance",
			"fieldtype": "Currency",
			"width": 130,
		},
		{
			"label": _("MyUnisoft"),
			"fieldname": "myunisoft_balance",
			"fieldtype": "Currency",
			"width": 130,
		},
		{"label": _("Difference"), "fieldname": "difference", "fieldtype": "Currency", "width": 130},
		{"label": _("Details"), "fieldname": "message", "fieldtype": "Data", "width": 420},
	]


def _format(row: dict) -> dict:
	return {
		**row,
		"diagnosis": get_diagnosis_labels().get(row["diagnosis"], row["diagnosis"]),
		"diagnosis_key": row["diagnosis"],
	}


def get_message(result: dict) -> str:
	"""Banner above the rows carrying the two gates.

	A failed control total or a disagreeing opening makes every row below unreliable, so
	neither may be something the reader has to go looking for.
	"""
	totals, opening = result["totals"], result["opening"]
	blocks = []

	if not totals["dokos_balanced"] or not totals["myunisoft_balanced"]:
		blocks.append(
			f"""<div class="alert alert-danger">
				<b>{_("Control totals do not balance")}</b><br>
				{_("Dokos")}: {totals["dokos_total"]} — {_("MyUnisoft")}: {totals["myunisoft_total"]}<br>
				<small>{_("The account lines below cannot be trusted until this is resolved.")}</small>
			</div>"""
		)

	opening_style = {
		"ok": "alert-success",
		"not_applicable": "alert-info",
		"missing": "alert-warning",
		"differs": "alert-danger",
		"doubled": "alert-danger",
	}.get(opening["status"], "alert-info")
	blocks.append(
		f"""<div class="alert {opening_style}">
			<b>{_("Opening balances")}</b>: {frappe.utils.escape_html(opening["message"])}
		</div>"""
	)

	period = result["period"]
	blocks.append(
		f"""<div class="text-muted small">{_("Comparing")} {period["mode"]} — """
		f"""{period["from_date"]} → {period["to_date"]}. """
		f"""<i>{_("MyUnisoft excludes extra-accounting (OD_EXC) journals from its balances.")}</i></div>"""
	)
	return "".join(blocks)


def get_summary(result: dict) -> list[dict]:
	rows = result["rows"]
	actionable = [row for row in rows if row["diagnosis"] not in BENIGN]
	total_difference = sum(abs(row["difference"]) for row in actionable)
	balanced = result["status"] == "Balanced"

	return [
		{
			"value": _("Balanced") if balanced else _("Discrepancies"),
			"label": _("Verdict"),
			"datatype": "Data",
			"indicator": "Green" if balanced else "Red",
		},
		{
			"value": total_difference,
			"label": _("Unexplained difference"),
			"datatype": "Currency",
			"indicator": "Green" if not total_difference else "Red",
		},
		{
			"value": len(actionable),
			"label": _("Accounts to review"),
			"datatype": "Int",
			"indicator": "Green" if not actionable else "Orange",
		},
		{
			"value": len([row for row in rows if row["diagnosis"] == "accountant_entry"]),
			"label": _("Accountant entries"),
			"datatype": "Int",
			"indicator": "Blue",
		},
	]
