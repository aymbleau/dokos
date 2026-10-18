# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""The intra-EU declarations of each VAT return in the "VAT status" report.

A return covers one month (CA3 monthly), three months (CA3 quarterly) or a year (CA12). The DES
and the état récapitulatif TVA cover one month each: a return shows the declarations of the
months of its period, their status, their declared value and their difference with the return.

A month of the period without a declaration of an enabled kind is missing. A kind that the
company does not enable and never declared has no columns.
"""

import frappe
from frappe import _
from frappe.utils import flt, formatdate, get_first_day, getdate

from erpnext.regional.doctype.france_tax_settings.france_tax_settings import get_settings
from erpnext.regional.france.intra_eu.reminders import KIND_SETTINGS
from erpnext.regional.france.vat_lines import DECLARATION_TYPE_OPENING
from erpnext.regional.france.vat_lock import get_expected_periods

DOCTYPE = "France Intra-EU Declaration"
STATUS_FILED = "Filed"
#: the context of the status labels: a declaration is feminine in French
STATUS_CONTEXT = "Status of an intra-EU declaration"

#: the fieldname prefix of the columns of each kind
KIND_FIELDS = {"DES": "des", "ERTVA": "ertva"}
KIND_LABELS = {"DES": "DES", "ERTVA": "Recapitulative VAT Statement"}
KIND_AMOUNT_LABELS = {"DES": "DES Amount", "ERTVA": "Recapitulative VAT Statement Amount"}

#: above this number of missing months, the summary gives their number only
MAX_LISTED_MONTHS = 3


def set_intra_eu_figures(company: str, returns: list[dict]) -> list[dict]:
	"""Set the intra-EU figures on the periodic returns and return their columns.

	No column when no kind is enabled and no intra-EU declaration falls in the returns.
	"""
	periodic = [row for row in returns if is_periodic(row)]
	settings = get_settings(company)
	enabled = {kind for kind, field in KIND_SETTINGS.items() if settings.get(field)}
	declarations = get_declarations(company, periodic)
	declared_kinds = {kind for kind, _month in declarations}
	kinds = [kind for kind in KIND_FIELDS if kind in enabled or kind in declared_kinds]
	if not kinds:
		return []

	for row in periodic:
		set_row_figures(row, kinds, enabled, declarations)
	return get_columns(kinds)


def is_periodic(row: dict) -> bool:
	"""A return of a period: not the take-over, not the "not yet declared" row."""
	return bool(
		row.get("declaration")
		and row.get("period_start")
		and row.get("period_end")
		and row.get("declaration_type") != DECLARATION_TYPE_OPENING
	)


def get_declarations(company: str, returns: list[dict]) -> dict[tuple, dict]:
	"""``(kind, first day of the month) -> declaration`` of the months of the returns, cancelled
	ones aside: one query for the whole report."""
	if not returns:
		return {}

	start = get_first_day(min(getdate(row["period_start"]) for row in returns))
	end = max(getdate(row["period_end"]) for row in returns)
	doc = frappe.qb.DocType(DOCTYPE)
	rows = (
		frappe.qb.from_(doc)
		.select(
			doc.name,
			doc.declaration_kind,
			doc.period_start,
			doc.status,
			doc.total_value,
			doc.reconciliation_delta,
			doc.filed_on,
		)
		.where(doc.company == company)
		.where(doc.docstatus < 2)
		.where(doc.period_start >= start)
		.where(doc.period_start <= end)
		.run(as_dict=True)
	)
	return {(row.declaration_kind, getdate(row.period_start)): row for row in rows}


def set_row_figures(row: dict, kinds: list[str], enabled: set[str], declarations: dict) -> None:
	months = [start for start, _end in get_expected_periods(row["period_start"], row["period_end"], 1)]
	difference = 0.0
	for kind in kinds:
		found = [declarations[(kind, month)] for month in months if (kind, month) in declarations]
		missing = [month for month in months if kind in enabled and (kind, month) not in declarations]
		prefix = KIND_FIELDS[kind]
		row[f"{prefix}_status"] = summarize(found, len(months), missing)
		row[f"{prefix}_amount"] = flt(sum(flt(declaration.total_value) for declaration in found), 2)
		row[f"{prefix}_declaration"] = found[0].name if len(found) == 1 else None
		row[f"{prefix}_missing"] = [formatdate(month, "MM-yyyy") for month in missing]
		difference += sum(flt(declaration.reconciliation_delta) for declaration in found)
	row["intra_eu_difference"] = flt(difference, 2)


def summarize(found: list[dict], month_count: int, missing: list) -> str:
	"""The status of the month, or for several months the filed ones and the missing ones."""
	if month_count == 1:
		if found:
			return get_status_label(found[0])
		return _("Missing", context=STATUS_CONTEXT) if missing else ""
	if not (found or missing):
		return ""

	filed = sum(declaration.status == STATUS_FILED for declaration in found)
	summary = _("{0}/{1} filed").format(filed, month_count)
	if missing:
		summary = _("{0}, {1} missing").format(summary, len(missing))
		if len(missing) <= MAX_LISTED_MONTHS:
			summary += " ({})".format(", ".join(formatdate(month, "MM-yyyy") for month in missing))
	return summary


def get_status_label(declaration: dict) -> str:
	if declaration.status == STATUS_FILED and declaration.filed_on:
		return _("Filed on {0}").format(formatdate(declaration.filed_on))
	return _(declaration.status or "Draft", context=STATUS_CONTEXT)


def get_columns(kinds: list[str]) -> list[dict]:
	columns = []
	for kind in kinds:
		prefix = KIND_FIELDS[kind]
		columns += [
			{
				"label": _(KIND_LABELS[kind]),
				"fieldname": f"{prefix}_status",
				"fieldtype": "Data",
				"width": 150,
			},
			{
				"label": _(KIND_AMOUNT_LABELS[kind]),
				"fieldname": f"{prefix}_amount",
				"fieldtype": "Currency",
				"width": 120,
			},
		]
	columns.append(
		{
			"label": _("Intra-EU Difference"),
			"fieldname": "intra_eu_difference",
			"fieldtype": "Currency",
			"width": 120,
		}
	)
	return columns
