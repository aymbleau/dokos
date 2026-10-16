# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""@dokos: what the form of a ``France Intra-EU Declaration`` shows above its controls.

One call gives the whole view: the counters, the declared lines with the invoice rows each one
sums, the late and regularisation rows, the excluded rows with their reason, and the
reconciliation with the VAT return. The child tables stay the data; this is how they read.
"""

import frappe
from frappe.utils import cint, flt

from erpnext.regional.france.intra_eu import extensions, reconciliation_view, scope

INVOICE = "Sales Invoice"


def get_summary(doc) -> dict:
	rows = list(doc.computation_lines)
	columns = extensions.get_columns(doc)
	names = get_customer_names({row.party for row in rows} | {row.party for row in doc.declaration_lines})
	by_line: dict[int, list] = {}
	for row in rows:
		if row.declaration_line:
			by_line.setdefault(cint(row.declaration_line), []).append(row)
	return {
		"stats": get_stats(doc, rows),
		"lines": [
			declared_line(line, by_line.get(line.idx, []), names, columns) for line in doc.declaration_lines
		],
		"extension_columns": columns,
		"late": [computation(row, names) for row in rows if row.late or row.regularisation_of],
		"excluded": [excluded(row, names) for row in rows if row.excluded],
		"reconciliation": reconciliation_view.get_view(doc),
		"can_edit": doc.docstatus == 0,
	}


def get_stats(doc, rows: list) -> dict:
	return {
		"line_count": cint(doc.line_count),
		"total_value": cint(doc.total_value),
		"invoice_count": len({row.source_name or row.regularisation_of for row in rows if not row.excluded}),
		"excluded_count": cint(doc.excluded_count),
		"rounded_to_zero_count": cint(doc.rounded_to_zero_count),
		"late_count": cint(doc.late_count) + cint(doc.regularisation_count),
	}


def declared_line(line, rows: list, names: dict, columns: list[dict] | None = None) -> dict:
	vies_status = next((row.vies_status for row in rows if row.vies_status), None)
	return {
		"idx": line.idx,
		"line_number": line.line_number,
		"partner_vat": line.partner_vat,
		"party": line.party,
		"party_name": names.get(line.party) or line.party,
		"partner_country": next((row.partner_country for row in rows if row.partner_country), None),
		"regime": line.regime,
		"value": cint(line.value),
		"unrounded_value": flt(line.unrounded_value, 2),
		"rounded_to_zero": cint(line.rounded_to_zero),
		"vies_status": vies_status,
		"computations": [computation(row, names, columns) for row in rows],
	}


def computation(row, names: dict, columns: list[dict] | None = None) -> dict:
	return {
		"name": row.name,
		# a regularisation names its cancelled invoice in regularisation_of only
		"source_doctype": row.source_doctype or (INVOICE if row.regularisation_of else None),
		"source_name": row.source_name or row.regularisation_of,
		"source_date": row.source_date,
		"party": row.party,
		"party_name": names.get(row.party) or row.party,
		"item_code": row.item_code,
		"item_nature": row.item_nature,
		"value": flt(row.value, 2),
		"accessory_value": flt(row.accessory_value, 2),
		"rule": row.rule,
		"late": cint(row.late),
		"original_period": row.original_period,
		"regularisation_of": row.regularisation_of,
		# [label, value] of the columns the extensions add (see :mod:`extensions`)
		"extensions": extensions.get_labelled_values(columns or [], row),
	}


def excluded(row, names: dict) -> dict:
	return {
		**computation(row, names),
		"base_value": flt(row.base_value, 2),
		"reason": scope.get_exclusion_message(row.exclusion_reason) if row.exclusion_reason else "",
		"note": row.exclusion_note,
		"manual": row.exclusion_reason == scope.REASON_MANUAL,
		"excluded_by": row.excluded_by,
	}


def get_customer_names(customers: set) -> dict[str, str]:
	customers = [name for name in customers if name]
	if not customers:
		return {}
	customer = frappe.qb.DocType("Customer")
	rows = (
		frappe.qb.from_(customer)
		.select(customer.name, customer.customer_name)
		.where(customer.name.isin(customers))
		.run(as_dict=True)
	)
	return {row.name: row.customer_name for row in rows}
