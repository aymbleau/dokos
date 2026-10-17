# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""@dokos: the CSV / Excel export of the computation lines of an intra-EU declaration.

One row per computation line, with the invoice row it reads, how the engine classified it, its
exclusion, its VIES check, the declaration line it adds to and the columns of the extensions
(:mod:`~erpnext.regional.france.intra_eu.extensions`). For the accountant who checks the
declaration in a spreadsheet, and for the apps that read it again.
"""

import frappe
from frappe import _
from frappe.utils import cint, flt
from frappe.utils.csvutils import build_csv_response
from frappe.utils.xlsxutils import build_xlsx_response

from erpnext.regional.france.intra_eu import extensions, scope

FORMAT_CSV = "CSV"
FORMAT_EXCEL = "Excel"
FORMATS = (FORMAT_CSV, FORMAT_EXCEL)

#: (field of the computation line, label of the column)
COLUMNS = (
	("source_name", "Source Document"),
	("source_row", "Source Row"),
	("source_date", "Posting Date"),
	("party", "Customer"),
	("partner_vat", "Partner VAT Number"),
	("partner_country", "Partner Country"),
	("item_code", "Item"),
	("item_nature", "Item Nature"),
	("value", "Value"),
	("regime", "Régime"),
	("rule", "Rule"),
	("late", "Late"),
	("original_period", "Original Period"),
	("regularisation_of", "Regularisation Of"),
	("excluded", "Excluded"),
	("exclusion_reason", "Exclusion Reason"),
	("exclusion_note", "Exclusion Note"),
	("vies_status", "VIES Status"),
	("vies_request_identifier", "VIES Consultation Number"),
	("line_number", "Declaration Line"),
)


def export_lines(doc, file_format: str = FORMAT_CSV) -> None:
	"""Send the computation lines of ``doc`` as a CSV or an Excel file."""
	if file_format not in FORMATS:
		frappe.throw(_("Choose the CSV or the Excel format."))
	data = get_data(doc)
	if file_format == FORMAT_EXCEL:
		build_xlsx_response(data, doc.name)
	else:
		build_csv_response(data, doc.name)


def get_data(doc) -> list[list]:
	"""The header, then one row per computation line."""
	columns = extensions.get_columns(doc)
	header = [_(label) for _field, label in COLUMNS] + [_(column["label"]) for column in columns]
	line_numbers = {row.idx: row.line_number for row in doc.declaration_lines}
	return [header] + [get_row(row, columns, line_numbers) for row in doc.computation_lines]


def get_row(row, columns: list[dict], line_numbers: dict[int, int]) -> list:
	values = {
		**{field: row.get(field) for field, _label in COLUMNS},
		"source_name": row.source_name or row.regularisation_of,
		"value": flt(row.value, 2),
		"late": cint(row.late),
		"excluded": cint(row.excluded),
		"exclusion_reason": get_reason(row),
		"line_number": line_numbers.get(cint(row.declaration_line)) if row.declaration_line else None,
	}
	extension_values = extensions.get_values(row)
	return [values[field] for field, _label in COLUMNS] + [
		extension_values.get(column["fieldname"]) for column in columns
	]


def get_reason(row) -> str:
	return scope.get_exclusion_message(row.exclusion_reason) if row.exclusion_reason else ""
