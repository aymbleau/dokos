# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""@dokos: the control statement ("état de contrôle") of a French intra-EU declaration.

What the print format ``Intra-EU Control Statement`` shows: the header of the declaration, its
file and fingerprints, the declared lines with each invoice row they sum, the lines rounded to
zero, the late and regularisation rows, the excluded rows with their reason, the VIES
consultation numbers, the controls and the reconciliation with the VAT return.

The statement is kept with the acknowledgement of receipt of customs. It reads the stored
declaration: it never prepares it again. The rows come from
:func:`~erpnext.regional.france.intra_eu.declaration_summary.get_summary`, the view of the form;
this module only adds the labels and the formatting of a French paper document.
"""

import frappe
from frappe import _
from frappe.utils import cint, flt, fmt_money, formatdate

from erpnext.regional.france.controls import (
	LEVEL_BLOCKING,
	LEVEL_INFO,
	LEVEL_WARNING,
	STATUS_FAILED,
	sort_controls,
)
from erpnext.regional.france.intra_eu import catalogue, declaration_summary, reconciliation_view, scope

#: French amounts: a space between thousands, a comma before the cents.
NUMBER_FORMAT = "# ###,##"
DATE_FORMAT = "dd/MM/yyyy"
#: The article that sets the six-year retention of the statements.
RETENTION_REFERENCE = "cgi_289_b"

KIND_TITLES = {
	scope.DECLARATION_DES: "European Services Declaration (DES)",
	scope.DECLARATION_ERTVA: "Recapitulative VAT Statement",
}
LEVEL_LABELS = {
	LEVEL_BLOCKING: "Blocking",
	LEVEL_WARNING: "Warning",
	LEVEL_INFO: "Info",
}


def get_statement(doc) -> frappe._dict:
	"""Everything the control statement prints, from the stored declaration ``doc``."""
	summary = declaration_summary.get_summary(doc)
	return frappe._dict(
		title=_("Control Statement"),
		kind_title=_(KIND_TITLES.get(doc.declaration_kind, doc.declaration_kind)),
		name=doc.name,
		watermark=_("Draft", context="Watermark of a printed declaration") if doc.docstatus == 0 else "",
		shows_regime=doc.declaration_kind == scope.DECLARATION_ERTVA,
		header=get_header(doc),
		file=get_file(doc),
		totals=get_totals(summary["stats"]),
		lines=[get_line(line) for line in summary["lines"]],
		rounded_to_zero=[get_line(line) for line in summary["lines"] if line["rounded_to_zero"]],
		late=[get_late_row(row) for row in summary["late"]],
		excluded=[get_excluded_row(row) for row in summary["excluded"]],
		vies=get_vies(doc, summary["lines"]),
		controls=get_controls(doc),
		reconciliation=get_reconciliation(doc),
		footer=get_footer(doc),
	)


# ---------------------------------------------------------------------- formatting


def money(value, precision: int = 2) -> str:
	return fmt_money(flt(value, precision), precision=precision, currency="EUR", format=NUMBER_FORMAT)


def euros(value) -> str:
	"""A declared amount: whole euros."""
	return money(cint(value), precision=0)


def date(value) -> str:
	return formatdate(value, DATE_FORMAT) if value else ""


def compact(rows: list[tuple]) -> list[tuple]:
	"""The rows that have a value."""
	return [row for row in rows if row[1]]


# ---------------------------------------------------------------------- header and file


def get_header(doc) -> list[tuple[str, str]]:
	"""(label, value) pairs that identify the declaration and its declarant."""
	company_name = frappe.get_cached_value("Company", doc.company, "company_name") or doc.company
	rows = [
		(_("Company"), company_name),
		(_("VAT Number"), doc.declarant_vat_number),
		(_("Declaration"), _(KIND_TITLES.get(doc.declaration_kind, doc.declaration_kind))),
		(_("Month"), formatdate(doc.period_start, "MMMM yyyy")),
		(
			_("Period"),
			_("{0} to {1}", context="Dates of a period").format(date(doc.period_start), date(doc.period_end)),
		),
		(_("Deadline"), date(doc.due_date)),
		(_("Status"), _(doc.status or "Draft", context=scope.STATUS_CONTEXT)),
		(_("Filed On"), get_filing(doc)),
	]
	return compact(rows) + get_goods_declarant(doc)


def get_filing(doc) -> str:
	if not doc.filed_on:
		return ""
	if not doc.filing_reference:
		return date(doc.filed_on)
	return _("{0}, acknowledgement {1}").format(date(doc.filed_on), doc.filing_reference)


def get_goods_declarant(doc) -> list[tuple[str, str]]:
	"""The SIRET, habilitation and third-party filer of the goods statement."""
	if doc.declaration_kind != scope.DECLARATION_ERTVA:
		return []
	filer = doc.filer_name if doc.filer_role and doc.filer_role != "Company" else ""
	return compact(
		[
			(_("SIRET of the Declarant"), doc.declarant_siret),
			(_("Habilitation Number"), doc.habilitation_number),
			(_("Third-Party Filer"), filer and f"{filer} ({doc.filer_party_id or ''})"),
		]
	)


def get_file(doc) -> list[tuple[str, str]]:
	"""The file, its number and its fingerprints. Empty before the file is generated."""
	return compact(
		[
			(_("File Name"), doc.file_name),
			(_("DES Number"), doc.num_des),
			(_("Declaration Id"), doc.declaration_id),
			(_("SHA-256 of the File"), doc.file_hash),
			(_("Fingerprint of the Declared Lines"), doc.content_fingerprint),
		]
	)


def get_totals(stats: dict) -> list[tuple[str, str]]:
	return [
		(_("Declared Lines"), str(stats["line_count"])),
		(_("Declared Amount"), euros(stats["total_value"])),
		(_("Invoices"), str(stats["invoice_count"])),
		(_("Excluded Rows"), str(stats["excluded_count"])),
		(_("Lines Rounded to Zero"), str(stats["rounded_to_zero_count"])),
		(_("Late and Regularisation Rows"), str(stats["late_count"])),
	]


# ---------------------------------------------------------------------- lines


def get_line(line: dict) -> frappe._dict:
	"""A declared line, with the invoice rows it sums."""
	return frappe._dict(
		line_number=line["line_number"],
		partner_vat=line["partner_vat"],
		party_name=line["party_name"] or "",
		country=line["partner_country"] or "",
		regime=line["regime"] or "",
		value=euros(line["value"]),
		unrounded_value=money(line["unrounded_value"]),
		rounded_to_zero=line["rounded_to_zero"],
		invoices=[get_invoice(row) for row in line["computations"]],
	)


def get_invoice(row: dict) -> frappe._dict:
	"""An invoice row under its declared line."""
	return frappe._dict(
		source_name=row["source_name"],
		source_date=date(row["source_date"]),
		item_code=row["item_code"] or "",
		rule=row["rule"] or "",
		value=money(row["value"]),
		accessory=money(row["accessory_value"]) if row["accessory_value"] else "",
		note=", ".join(note for note in (get_late_note(row), get_extension_note(row)) if note),
	)


def get_extension_note(row: dict) -> str:
	"""The values of the columns the extensions add, as ``Label: value``."""
	return ", ".join(f"{_(label)}: {value}" for label, value in row.get("extensions") or [])


def get_late_note(row: dict) -> str:
	if row["regularisation_of"]:
		return _("Regularisation of {0}").format(row["regularisation_of"])
	if row["late"]:
		return _("Late, from {0}").format(row["original_period"] or "")
	return ""


def get_late_row(row: dict) -> frappe._dict:
	return frappe._dict(
		source_name=row["source_name"],
		source_date=date(row["source_date"]),
		party_name=row["party_name"] or "",
		value=money(row["value"]),
		note=get_late_note(row),
	)


def get_excluded_row(row: dict) -> frappe._dict:
	return frappe._dict(
		source_name=row["source_name"],
		source_date=date(row["source_date"]),
		party_name=row["party_name"] or "",
		item_code=row["item_code"] or "",
		value=money(row["base_value"]),
		reason=row["reason"],
		note=row["note"] or "",
		excluded_by=(row["excluded_by"] or "") if row["manual"] else "",
	)


# ---------------------------------------------------------------------- VIES


def get_vies(doc, lines: list[dict]) -> list[frappe._dict]:
	"""The last VIES consultation of each declared partner."""
	rows_by_line: dict[int, list] = {}
	for row in doc.computation_lines:
		if row.declaration_line:
			rows_by_line.setdefault(cint(row.declaration_line), []).append(row)
	partners = {}
	for line in lines:
		if line["partner_vat"] not in partners:
			partners[line["partner_vat"]] = get_vies_row(line, rows_by_line.get(line["idx"], []))
	return list(partners.values())


def get_vies_row(line: dict, rows: list) -> frappe._dict:
	checked = [row for row in rows if row.vies_checked_on]
	last = max(checked, key=lambda row: row.vies_checked_on) if checked else None
	return frappe._dict(
		partner_vat=line["partner_vat"],
		party_name=line["party_name"] or "",
		status=_(last.vies_status) if last and last.vies_status else _("Not checked"),
		request_identifier=(last.vies_request_identifier or "") if last else "",
		checked_on=date(last.vies_checked_on) if last else "",
	)


# ---------------------------------------------------------------------- controls, reconciliation


def get_controls(doc) -> list[frappe._dict]:
	return [get_control(row) for row in sort_controls(frappe.parse_json(doc.controls) or [])]


def get_control(row: dict) -> frappe._dict:
	failed = row.get("status") == STATUS_FAILED
	level = row.get("level")
	return frappe._dict(
		failed=failed,
		css=level.lower() if failed and level else "passed",
		result=_(LEVEL_LABELS.get(level, level)) if failed else _("Passed"),
		title=row.get("title") or "",
		detail=(row.get("detail") or "") if failed else "",
		reference=row.get("reference") or "",
	)


def get_reconciliation(doc) -> frappe._dict:
	"""The declared amount against the VAT returns that declared its invoices, then one row per
	VAT return and the invoices whose base differs. No rows before an invoice is in a return."""
	view = reconciliation_view.get_view(doc)
	if not view or not view["lines"]:
		note = (view or {}).get("note") or _("The declaration is not reconciled with a VAT return yet.")
		return frappe._dict(rows=[], returns=[], differences=[], note=note)
	return frappe._dict(
		rows=[(line["label"], money(line["amount"]), line["total"]) for line in view["lines"]],
		returns=[get_return_row(row) for row in view["returns"]],
		differences=[get_difference_row(row) for row in view["differences"]],
		note=view["note"].strip(),
	)


def get_return_row(row: dict) -> frappe._dict:
	return frappe._dict(
		vat_return=row["vat_return"],
		period=_("{0} to {1}", context="Dates of a period").format(
			date(row["period_start"]), date(row["period_end"])
		),
		invoice_count=row["invoice_count"],
		ca3_base=money(row["ca3_base"]),
		declared=money(row["declared"]),
		difference=money(row["difference"]),
		outside_scope=money(row["outside_scope"]) if row["outside_scope"] else "",
	)


def get_difference_row(row: dict) -> frappe._dict:
	return frappe._dict(
		invoice=row["invoice"],
		vat_return=row["vat_return"],
		line=row["line"] or "",
		ca3_base=money(row["ca3_base"]),
		declared=money(row["declared"]),
		difference=money(row["difference"]),
	)


def get_footer(doc) -> str:
	"""The retention mention, with the article in force for the declared month."""
	reference = catalogue.get_legal_reference(RETENTION_REFERENCE, doc.period_start)
	if not reference:
		return _(
			"Internal control document, to keep for six years with the acknowledgement of receipt. It does not replace the declaration filed on douane.gouv.fr."
		)
	return _(
		"Internal control document, to keep for six years with the acknowledgement of receipt ({0}). It does not replace the declaration filed on douane.gouv.fr."
	).format(_(reference["label"]))
