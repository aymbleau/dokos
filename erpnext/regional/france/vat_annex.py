# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""@dokos: the annex 3310-A of a French VAT return: the taxes assimilées.

The annex declares taxes that are not VAT: the taxes on company vehicles (lines 117 and 118),
the tax on the employers of foreign workers (61), the taxes on precious metals (91 to 94)…
The accountant computes them outside the ledger and types them on the return, as manual lines
of form ``3310A``: a line code, its base (or its quantity: vehicles, hectolitres…) and the tax.

The total of the annex is line 29 of the CA3: it is added to the total to pay. The return entry
debits each tax on the account of its row and credits the VAT payable account with the total,
which the payment of the return then clears.

The catalogue holds the lines whose EDI-TVA zone is public. A tax that needs more than an
amount (a commune, a département, the name of a wind farm) is not supported, and the lines
created after the last public specification (51, 56A, 56B, 98A, 107D, 131 and 133 in 2026)
are not in it: declare them on impots.gouv.fr.
"""

from collections import defaultdict

import frappe
from frappe import _
from frappe.utils import flt

from erpnext.regional.france.vat_forms.catalogue import FORM_ANNEX, Form, get_form

#: the box of the annex that holds its total, line 29 of the CA3
BOX_TOTAL = "total"
#: length of the label of a line of the return
LABEL_LENGTH = 140


def is_annex_row(row) -> bool:
	return row.get("form") == FORM_ANNEX


def get_annex_form(doc) -> Form:
	return get_form(FORM_ANNEX, doc.period_end)


def get_annex_rows(doc) -> list:
	"""The rows of the return that declare a tax of the annex."""
	return [row for row in doc.get("manual_lines") or [] if is_annex_row(row)]


def get_line_boxes(form: Form, line_code: str | None) -> tuple | None:
	"""``(base box, tax box)`` a row of ``line_code`` fills; either may be ``None``.

	``None`` when the annex has no such line, or Dokos cannot fill it: a total, an unsupported
	tax, a text.
	"""
	single = form.get(line_code or "")
	if single:
		if single.get("source") in ("total", "unsupported"):
			return None
		if single.get("kind") == "quantity" or single.get("part") == "base":
			return (single, None)
		if single.get("kind") == "amount":
			return (None, single)
		return None

	base, tax = form.get(f"{line_code}-base"), form.get(f"{line_code}-tax")
	if not (base or tax) or (tax or base).get("source") in ("total", "unsupported"):
		return None
	return (base, tax)


def validate_annex_row(form: Form, row) -> None:
	"""A row of the annex sits on a line of the annex, with a base and a tax where it has them."""
	row.source = "Manual"
	boxes = get_line_boxes(form, row.line_code)
	if not boxes:
		frappe.throw(
			_(
				"Manual lines, row #{0}: {1} is not a line of the 3310A annex that Dokos can declare. Declare this tax on impots.gouv.fr."
			).format(row.idx, frappe.bold(row.line_code))
		)
	base_box, tax_box = boxes
	if flt(row.base_amount) and not base_box:
		frappe.throw(
			_("Manual lines, row #{0}: line {1} of the 3310A has no base.").format(
				row.idx, frappe.bold(row.line_code)
			)
		)
	if flt(row.tax_amount) and not tax_box:
		frappe.throw(
			_(
				"Manual lines, row #{0}: line {1} of the 3310A has no tax amount, only a base or a number."
			).format(row.idx, frappe.bold(row.line_code))
		)
	if flt(row.base_amount) < 0 or flt(row.tax_amount) < 0:
		frappe.throw(_("Manual lines, row #{0}: an amount of the 3310A is never negative.").format(row.idx))
	if not row.label:
		row.label = (tax_box or base_box)["label"][:LABEL_LENGTH]


def get_annex_values(form: Form, rows) -> dict:
	"""Box key -> value of every box the rows fill, totals included. Amounts are in whole euros,
	quantities as typed. Empty without a row."""
	amounts, quantities = defaultdict(float), defaultdict(float)
	for row in rows:
		base_box, tax_box = get_line_boxes(form, row.get("line_code")) or (None, None)
		if base_box and flt(row.get("base_amount")):
			target = quantities if base_box.get("kind") == "quantity" else amounts
			target[base_box.key] += flt(row.get("base_amount"))
		if tax_box and flt(row.get("tax_amount")):
			amounts[tax_box.key] += flt(row.get("tax_amount"))
	if not amounts and not quantities:
		return {}

	values = {key: value for key, value in form.evaluate(amounts).items() if value}
	for key, value in quantities.items():
		value = flt(value, 3)
		# a number of vehicles is a whole number; hectolitres may have decimals
		values[key] = int(value) if value == int(value) else value
	return values


def get_annex(doc) -> frappe._dict | None:
	"""The annex of ``doc``: its form, the value of its boxes (``box_values``) and its total (line 29)."""
	rows = get_annex_rows(doc)
	if not rows:
		return None
	form = get_annex_form(doc)
	values = get_annex_values(form, rows)
	return frappe._dict(form=form, box_values=values, total=values.get(BOX_TOTAL, 0))


def get_annex_total(doc) -> int:
	annex = get_annex(doc)
	return annex.total if annex else 0


def get_annex_amounts(doc) -> dict[str, float]:
	"""``account -> debit`` of the taxes of the annex in the return entry."""
	amounts = defaultdict(float)
	for row in get_annex_rows(doc):
		if not flt(row.tax_amount):
			continue
		if not row.account:
			frappe.throw(
				_(
					"Manual lines, row #{0}: set the account of the tax of line {1} of the 3310A to book it in the VAT return entry."
				).format(row.idx, frappe.bold(row.line_code))
			)
		amounts[row.account] += flt(row.tax_amount)
	return amounts


def get_annex_lines(doc) -> list[frappe._dict]:
	"""The lines of the annex for the worksheet: line, label, base (or number) and tax."""
	annex = get_annex(doc)
	if not annex:
		return []
	lines = []
	for row in get_annex_rows(doc):
		base_box, tax_box = get_line_boxes(annex.form, row.line_code) or (None, None)
		lines.append(
			frappe._dict(
				code=row.line_code,
				label=row.label or (tax_box or base_box or {}).get("label"),
				base=flt(row.base_amount),
				is_quantity=bool(base_box and base_box.get("kind") == "quantity"),
				tax=flt(row.tax_amount),
			)
		)
	return lines
