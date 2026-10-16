# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""@dokos: how the form and the control statement show the reconciliation with the VAT return.

The lines walk from the declared amount to the base declared for the invoices that are in a VAT
return, then compare it with the base of the same invoices in the return (as in the approved
mockup):

    declared amount
    + rounding differences (the lines rounded to zero included)
    + excluded rows
    + rows of the same invoices in other declarations (the other kind, other months)
    - invoices not yet in a declared VAT return
    - invoices of a VAT return without detail (take-over of the VAT history)
    - regularisations of cancelled invoices
    = declared base of the invoices in a VAT return
    base of the same invoices in the VAT return (E2 + F2 - F8)
    difference

The first three amounts are read from the declaration as it stands, so a row excluded by hand
moves from the declared amount to the excluded rows at once; the others come from the stored
reconciliation (:mod:`erpnext.regional.france.intra_eu.reconciliation`).
"""

from frappe import _
from frappe.utils import cint, flt

from erpnext.regional.france.intra_eu import reconciliation, scope


def optional_lines() -> tuple[tuple[str, int, str], ...]:
	"""The lines shown when their amount is not zero: (key of the detail, sign, label)."""
	return (
		("other_declarations", 1, _("+ rows of the same invoices in other declarations")),
		("pending", -1, _("- invoices not yet in a declared VAT return")),
		("undetailed", -1, _("- invoices of a VAT return without detail (take-over)")),
		("regularisations", -1, _("- regularisations of cancelled invoices")),
	)


def get_view(doc) -> dict | None:
	"""The reconciliation of ``doc`` for display, or ``None`` before its first preparation."""
	detail = reconciliation.get_detail(doc)
	if detail is None:
		return None
	status = reconciliation.get_status(detail)
	return {
		"status": status,
		"vat_return": doc.vat_return,
		"lines": get_lines(doc, detail) if status != reconciliation.STATUS_NONE else [],
		"returns": detail["returns"],
		"differences": detail["differences"],
		"pending": detail["pending"],
		"note": doc.reconciliation_note or "",
	}


def get_lines(doc, detail: dict) -> list[dict]:
	"""``{label, amount, total}`` from the declared amount to the difference."""
	declared_label = (
		_("DES declared") if doc.declaration_kind == scope.DECLARATION_DES else _("Statement declared")
	)
	lines = [
		_line(declared_label, cint(doc.total_value)),
		_line(_("+ rounding differences (lines rounded to zero included)"), _rounding(doc)),
		_line(_("+ excluded rows"), flt(reconciliation.excluded_value(doc.computation_lines), 2)),
	]
	for key, sign, label in optional_lines():
		amount = _optional_amount(detail[key])
		if amount:
			lines.append(_line(label, sign * amount))
	declared = flt(sum(row["declared"] for row in detail["returns"]), 2)
	lines += [
		_line(_("= declared base of the invoices in a VAT return"), declared),
		_line(_return_label(doc), flt(doc.ca3_reference_amount, 2)),
		_line(_("Difference"), flt(doc.reconciliation_delta, 2), total=True),
	]
	return lines


def _line(label: str, amount, total: bool = False) -> dict:
	return {"label": label, "amount": amount, "total": total}


def _rounding(doc) -> float:
	lines = [row.as_dict() for row in doc.declaration_lines]
	return flt(reconciliation.rounding_difference(lines), 2)


def _optional_amount(value) -> float:
	if isinstance(value, list):
		return flt(sum(flt(row.get("declared")) for row in value), 2)
	return flt(value, 2)


def _return_label(doc) -> str:
	if doc.vat_return:
		return _("Base of the same invoices in the VAT return {0} (E2 + F2 - F8)").format(doc.vat_return)
	return _("Base of the same invoices in the VAT returns (E2 + F2 - F8)")
