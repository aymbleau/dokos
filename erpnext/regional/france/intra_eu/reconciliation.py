# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""@dokos: the reconciliation of an intra-EU declaration with the VAT return (CA3 or CA12).

The comparison is made **per invoice**, on what the VAT return really declared, so it holds for
the monthly and quarterly CA3 and for the annual CA12 alike:

- **Which return.** The VAT return that declared an invoice is the one stamped on the party entry
  of the invoice (``GL Entry.vat_declaration`` on its receivable entry; see
  ``get_declared_vat_declaration``). An invoice without a stamp is *not yet in a VAT return*: this
  is normal until the return of its period is declared.
- **The return's base.** The base of an invoice in that return is the sum of its rows of the
  ``collected_vat`` table with ``tax_rate = 0`` (the operations without VAT,
  ``append_untaxed_operations``). Its line is the one the return gives it
  (:func:`~erpnext.regional.france.vat_lines.resolve_operation_line`): E2 for "EU services", F2
  for "EU goods", and F8 for a credit note of either (the return declares a credit note as a
  positive F8 base, never as a negative E2/F2). A stamp without such a row comes from the
  take-over of the VAT history or from the backfill of older returns: the return holds no detail,
  the invoice is listed apart and not compared.
- **The declaration's base.** The declared value of an invoice is the sum of the unrounded values
  of **all** its computation lines, included or excluded, in **every** intra-EU declaration that
  is not cancelled: this one and the other kind (an invoice with goods and services rows is split
  between the état récapitulatif TVA and the DES, while the return puts it on one line), and other
  months (a late row). The values are signed as the invoice: a DES credit note is negative, and a
  régime 25 line of the état récapitulatif TVA counts as minus its (positive) amount. The régime
  25 lines of a credit note are thus compared, as a positive amount, with its F8 base.
- **Difference.** ``difference = base in the return - declared base``, per invoice, in the sign of
  its line. On the declaration, ``ca3_reference_amount`` is E2 + F2 - F8 of the invoices in a
  return and ``reconciliation_delta`` is that amount minus their declared base (an F8 difference
  counts negatively).

The regularisation lines (an invoice cancelled after its declaration) are listed apart, with the
return that declared the cancelled invoice: the return corrects a cancelled invoice through its own
late entries, not through E2/F2. The E2 bases of the same returns that come from "Not taxable" and
"Domestic reverse charge" invoices are given per return as outside the scope of the declarations.

:func:`reconcile` runs at each preparation and stores the result on the declaration: the four
fields and the ``reconciliation`` JSON (:func:`build_detail`). The differences do not depend on
the rows the user excludes by hand afterwards: an excluded row stays in the declared base.
"""

from collections import defaultdict
from decimal import Decimal

import frappe
from frappe import _
from frappe.utils import flt

from erpnext.regional.france.intra_eu.aggregate import aggregate
from erpnext.regional.france.intra_eu.regimes import REGIME_MINORATION
from erpnext.regional.france.intra_eu.rounding import to_decimal
from erpnext.regional.france.vat_lines import (
	CLASS_DOMESTIC_REVERSE_CHARGE,
	CLASS_NOT_TAXABLE,
	EXONERATED_OPERATION_LINES,
	LINE_F8,
	resolve_operation_line,
)

INVOICE = "Sales Invoice"
DECLARATION = "France Intra-EU Declaration"
COMPUTATION_LINE = "France Intra-EU Computation Line"
VAT_RETURN = "France Tax Declaration Preparation"
VAT_RETURN_DETAIL = "France Tax Declaration Preparation Details"
#: The classifications that also land on E2 without being in the scope of the DES.
OUTSIDE_SCOPE_CLASSIFICATIONS = (CLASS_NOT_TAXABLE, CLASS_DOMESTIC_REVERSE_CHARGE)
#: A difference below half a cent is no difference.
TOLERANCE = 0.005

STATUS_NONE = "none"
STATUS_SINGLE = "single"
STATUS_SEVERAL = "several"


def reconcile(doc) -> None:
	"""Reconcile ``doc`` (a ``France Intra-EU Declaration``) with the VAT returns that declared its
	invoices, and store the result on it."""
	own, regularised = get_own_values(doc)
	declared = add_values(own, get_other_values(doc, own))
	stamps = get_stamps(sorted(set(declared) | set(regularised)))
	names = sorted(set(stamps.values()))
	detail = build_detail(
		declared=declared,
		regularised=regularised,
		stamps=stamps,
		bases=get_return_bases(names, sorted(declared)),
		lines=get_invoice_lines(sorted(declared)),
		returns=get_returns(names),
		outside_scope=get_outside_scope(names),
	)
	detail.update(get_preparation_split(doc))
	set_result(doc, detail)


# --- The declaration side ------------------------------------------------------------------------


def signed_value(value, regime: str | None) -> Decimal:
	"""A computation line value in the sign of its invoice: a régime 25 amount is positive."""
	value = to_decimal(value)
	return -value if regime == REGIME_MINORATION else value


def get_own_values(doc) -> tuple[dict[str, dict], dict[str, Decimal]]:
	"""The rows of ``doc``: ``invoice -> {(kind, source_row): value}``, and the regularisation
	lines as ``cancelled invoice -> value``."""
	own: dict[str, dict] = defaultdict(dict)
	regularised: dict[str, Decimal] = defaultdict(Decimal)
	for row in doc.computation_lines:
		value = signed_value(row.value, row.regime)
		if row.regularisation_of and not row.source_name:
			regularised[row.regularisation_of] += value
		elif row.source_name:
			key = (doc.declaration_kind, row.source_row or row.name)
			own[row.source_name][key] = own[row.source_name].get(key, Decimal(0)) + value
	return dict(own), dict(regularised)


def get_other_values(doc, own: dict[str, dict]) -> list[dict]:
	"""The rows of the same invoices in the other intra-EU declarations that are not cancelled."""
	if not own:
		return []
	line = frappe.qb.DocType(COMPUTATION_LINE)
	declaration = frappe.qb.DocType(DECLARATION)
	return (
		frappe.qb.from_(line)
		.inner_join(declaration)
		.on(declaration.name == line.parent)
		.select(
			declaration.declaration_kind.as_("kind"),
			line.source_name,
			line.source_row,
			line.value,
			line.regime,
			line.excluded,
		)
		.where(line.parenttype == DECLARATION)
		.where(declaration.company == doc.company)
		.where(declaration.docstatus < 2)
		.where(declaration.name != (doc.name or ""))
		.where(line.source_name.isin(list(own)))
		.orderby(line.excluded)
		.run(as_dict=True)
	)


def add_values(own: dict[str, dict], others: list[dict]) -> dict[str, dict]:
	"""``invoice -> {"own": value, "other": value}``. A row (kind, source row) counts once: the row
	of this declaration first, else the first included row of another declaration."""
	rows = {invoice: dict(values) for invoice, values in own.items()}
	other_keys: dict[str, set] = defaultdict(set)
	for row in others:
		key = (row.kind, row.source_row)
		if key in rows[row.source_name]:
			continue
		rows[row.source_name][key] = signed_value(row.value, row.regime)
		other_keys[row.source_name].add(key)
	return {
		invoice: {
			"own": sum((v for k, v in values.items() if k not in other_keys[invoice]), Decimal(0)),
			"other": sum((values[k] for k in other_keys[invoice]), Decimal(0)),
		}
		for invoice, values in rows.items()
	}


def get_preparation_split(doc) -> dict:
	"""The rounding difference and the excluded rows of ``doc`` when it was prepared."""
	lines = [
		{
			"partner_vat": row.partner_vat,
			"regime": row.regime,
			"value": to_decimal(row.value),
			"excluded": row.excluded,
		}
		for row in doc.computation_lines
	]
	declaration_lines, _links = aggregate(lines, doc.declaration_kind)
	return {
		"rounding": flt(rounding_difference(declaration_lines), 2),
		"excluded": flt(excluded_value(doc.computation_lines), 2),
	}


def rounding_difference(declaration_lines) -> Decimal:
	"""Unrounded minus declared value of the declaration lines, in the sign of the invoices. The
	lines rounded to zero are in it."""
	return sum(
		(
			signed_value(line.get("unrounded_value"), line.get("regime"))
			- signed_value(line.get("value"), line.get("regime"))
			for line in declaration_lines
		),
		Decimal(0),
	)


def excluded_value(computation_lines) -> Decimal:
	return sum(
		(
			signed_value(row.get("value"), row.get("regime"))
			for row in computation_lines
			if row.get("excluded")
		),
		Decimal(0),
	)


# --- The VAT return side -------------------------------------------------------------------------


def get_stamps(invoices: list[str]) -> dict[str, str]:
	"""``invoice -> VAT return`` stamped on its receivable entry. A cancelled invoice keeps the stamp
	of the return that declared it."""
	if not invoices:
		return {}
	gl_entry = frappe.qb.DocType("GL Entry")
	invoice = frappe.qb.DocType(INVOICE)
	rows = (
		frappe.qb.from_(gl_entry)
		.inner_join(invoice)
		.on(invoice.name == gl_entry.voucher_no)
		.select(gl_entry.voucher_no, gl_entry.vat_declaration)
		.distinct()
		.where(gl_entry.voucher_type == INVOICE)
		.where(gl_entry.voucher_no.isin(invoices))
		.where(gl_entry.account == invoice.debit_to)
		.where(gl_entry.vat_declaration.isnotnull())
		.where(gl_entry.vat_declaration != "")
		.orderby(gl_entry.is_cancelled, gl_entry.vat_declaration)
		.run(as_dict=True)
	)
	stamps: dict[str, str] = {}
	for row in rows:
		stamps.setdefault(row.voucher_no, row.vat_declaration)
	return stamps


def _untaxed_rows(names: list[str]):
	"""The rows without VAT of Sales Invoices in the ``collected_vat`` table of the returns."""
	detail = frappe.qb.DocType(VAT_RETURN_DETAIL)
	return (
		frappe.qb.from_(detail)
		.where(detail.parenttype == VAT_RETURN)
		.where(detail.parentfield == "collected_vat")
		.where(detail.parent.isin(names))
		.where(detail.voucher_type == INVOICE)
		.where(detail.tax_rate == 0)
	), detail


def get_return_bases(names: list[str], invoices: list[str]) -> dict[tuple[str, str], float]:
	"""``(VAT return, invoice) -> base`` of the invoice in that return, in the sign of the invoice.
	An invoice without a row in a return has no key."""
	if not (names and invoices):
		return {}
	query, detail = _untaxed_rows(names)
	rows = (
		query.select(detail.parent, detail.voucher_no, detail.taxable_amount)
		.where(detail.voucher_no.isin(invoices))
		.run(as_dict=True)
	)
	bases: dict[tuple[str, str], float] = defaultdict(float)
	for row in rows:
		bases[(row.parent, row.voucher_no)] += flt(row.taxable_amount)
	return dict(bases)


def get_outside_scope(names: list[str]) -> dict[str, float]:
	"""``VAT return -> E2 base`` of its "Not taxable" and "Domestic reverse charge" invoices."""
	if not names:
		return {}
	query, detail = _untaxed_rows(names)
	invoice = frappe.qb.DocType(INVOICE)
	category = frappe.qb.DocType("Tax Category")
	rows = (
		query.inner_join(invoice)
		.on(invoice.name == detail.voucher_no)
		.inner_join(category)
		.on(category.name == invoice.tax_category)
		.select(detail.parent, detail.taxable_amount)
		.where(invoice.is_return == 0)
		.where(category.vat_classification.isin(list(OUTSIDE_SCOPE_CLASSIFICATIONS)))
		.run(as_dict=True)
	)
	totals: dict[str, float] = defaultdict(float)
	for row in rows:
		totals[row.parent] += flt(row.taxable_amount)
	return dict(totals)


def get_invoice_lines(invoices: list[str]) -> dict[str, str]:
	"""``invoice -> line`` of the VAT return, as the return resolves it from the Tax Category and
	``is_return`` of the invoice (``get_invoice_facts``)."""
	if not invoices:
		return {}
	invoice = frappe.qb.DocType(INVOICE)
	category = frappe.qb.DocType("Tax Category")
	rows = (
		frappe.qb.from_(invoice)
		.left_join(category)
		.on(category.name == invoice.tax_category)
		.select(invoice.name, invoice.is_return, category.vat_classification)
		.where(invoice.name.isin(invoices))
		.run(as_dict=True)
	)
	return {row.name: return_line(row.vat_classification, row.is_return) for row in rows}


def return_line(classification: str | None, is_return) -> str:
	"""The line of a sale without VAT; a credit note of an operation without VAT goes to F8."""
	line = resolve_operation_line(classification, False, None)
	return LINE_F8 if is_return and line in EXONERATED_OPERATION_LINES else line


def get_returns(names: list[str]) -> dict[str, dict]:
	if not names:
		return {}
	rows = frappe.get_all(
		VAT_RETURN,
		filters={"name": ("in", names)},
		fields=["name", "declaration_type", "period_start", "period_end"],
	)
	return {row.name: row for row in rows}


# --- Result --------------------------------------------------------------------------------------


def line_sign(line: str | None) -> int:
	"""F8 declares a credit note as a positive amount: its sign is the opposite of the invoice's."""
	return -1 if line == LINE_F8 else 1


def build_detail(
	declared: dict[str, dict],
	regularised: dict[str, Decimal],
	stamps: dict[str, str],
	bases: dict[tuple[str, str], float],
	lines: dict[str, str],
	returns: dict[str, dict],
	outside_scope: dict[str, float],
) -> dict:
	"""The structured result, pure. Amounts are floats rounded to the cent; per invoice they are in
	the sign of its line of the return (F8 positive), per return and in total E2 + F2 - F8."""
	detail = {"returns": {}, "pending": [], "differences": [], "undetailed": [], "regularisations": []}
	detail["other_declarations"] = flt(sum((v["other"] for v in declared.values()), Decimal(0)), 2)
	for invoice in sorted(declared):
		_add_invoice(detail, invoice, declared[invoice], stamps.get(invoice), bases, lines.get(invoice))
	detail["regularisations"] = [
		{"invoice": invoice, "vat_return": stamps.get(invoice), "declared": flt(value, 2)}
		for invoice, value in sorted(regularised.items())
	]
	detail["returns"] = [
		_return_summary(name, totals, returns.get(name) or {}, outside_scope.get(name, 0.0))
		for name, totals in sorted(detail["returns"].items())
	]
	return detail


def _add_invoice(detail: dict, invoice: str, values: dict, vat_return, bases: dict, line) -> None:
	declared = flt(values["own"] + values["other"], 2)
	if not vat_return:
		detail["pending"].append({"invoice": invoice, "declared": declared})
		return
	if (vat_return, invoice) not in bases:
		detail["undetailed"].append({"invoice": invoice, "vat_return": vat_return, "declared": declared})
		return
	base = flt(bases[(vat_return, invoice)], 2)
	sign = line_sign(line)
	totals = detail["returns"].setdefault(vat_return, {"invoice_count": 0, "base": 0.0, "declared": 0.0})
	totals["invoice_count"] += 1
	totals["base"] += base
	totals["declared"] += declared
	if abs(base - declared) >= TOLERANCE:
		detail["differences"].append(
			{
				"invoice": invoice,
				"vat_return": vat_return,
				"line": line,
				"ca3_base": flt(sign * base, 2),
				"declared": flt(sign * declared, 2),
				"difference": flt(sign * (base - declared), 2),
			}
		)


def _return_summary(name: str, totals: dict, info: dict, outside_scope: float) -> dict:
	return {
		"vat_return": name,
		"declaration_type": info.get("declaration_type"),
		"period_start": str(info["period_start"]) if info.get("period_start") else None,
		"period_end": str(info["period_end"]) if info.get("period_end") else None,
		"invoice_count": totals["invoice_count"],
		"ca3_base": flt(totals["base"], 2),
		"declared": flt(totals["declared"], 2),
		"difference": flt(totals["base"] - totals["declared"], 2),
		"outside_scope": flt(outside_scope, 2),
	}


def set_result(doc, detail: dict) -> None:
	"""The four fields and the JSON of the reconciliation."""
	returns = detail["returns"]
	doc.vat_return = returns[0]["vat_return"] if len(returns) == 1 else None
	doc.ca3_reference_amount = flt(sum(row["ca3_base"] for row in returns), 2)
	doc.reconciliation_delta = flt(sum(row["difference"] for row in returns), 2)
	doc.reconciliation_note = get_note(detail)
	doc.reconciliation = frappe.as_json(detail, indent=None)


def get_status(detail: dict) -> str:
	count = len(detail.get("returns") or [])
	return STATUS_NONE if not count else STATUS_SINGLE if count == 1 else STATUS_SEVERAL


def get_note(detail: dict) -> str:
	"""A short sentence: which returns, how many invoices differ or wait for their return."""
	returns = detail["returns"]
	status = get_status(detail)
	if status == STATUS_NONE:
		parts = [_("No invoice of the declaration is in a declared VAT return yet.")]
	elif status == STATUS_SEVERAL:
		parts = [_("Several VAT returns: {0}.").format(", ".join(row["vat_return"] for row in returns))]
	else:
		parts = [_("VAT return {0}.").format(returns[0]["vat_return"])]
	if detail["differences"]:
		parts.append(_("{0} invoices differ from the VAT return.").format(len(detail["differences"])))
	if detail["pending"] and status != STATUS_NONE:
		parts.append(_("{0} invoices are not in a declared VAT return yet.").format(len(detail["pending"])))
	return " ".join(parts)


def get_detail(doc) -> dict | None:
	"""The stored result, or ``None`` before the first preparation."""
	return frappe.parse_json(doc.get("reconciliation")) or None
