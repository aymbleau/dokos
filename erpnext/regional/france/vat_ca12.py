# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""@dokos: the CA12 (form 3517-S), the annual VAT return of the simplified regime.

It declares the operations of the CA3 under other rules (notice 3517-S-NOT-SD):

* a rate line (5A, 06, 6C, 09) holds sales only. A reverse-charged purchase has a line of its own,
  with its base and its VAT: AB, AC or 13.
* the instalments are no deductible VAT: line 30 takes them off the result.
* no line regularises a base: a credit note to a customer gives its VAT back on line 25.
* the return is due in May, or three months after a closing in the course of the year.

The boxes are in the catalogue (``vat_forms/3517S_<millésime>.json``). The regime ends with 2026:
the last CA12 is filed in 2027.
"""

from datetime import timedelta

import frappe
from frappe.utils import add_months, flt, get_last_day, getdate

from erpnext.regional.france.vat_forms.catalogue import FORM_CA12, Form, get_form
from erpnext.regional.france.vat_lines import (
	CA12_RETURN_LINES,
	EXONERATED_OPERATION_LINES,
	LINE_15,
	LINE_19,
	LINE_20,
	LINE_21,
	LINE_A1,
	LINE_A2,
	LINE_A3,
	LINE_A4,
	LINE_B2,
	LINE_B4,
	LINE_E1,
	LINE_E2,
	LINE_E3,
	LINE_F2,
	LINE_F6,
	LINE_UNMAPPED,
	UNTAXED_PURCHASE_LINES,
	_Accumulator,
	get_inputs,
	resolve_deductible_line,
	resolve_operation_line,
)

LINE_13 = "13"
LINE_PARTICULAR_RATE = "09"
LINE_18 = "18"
LINE_25 = "25"
LINE_INSTALMENTS = "30"

#: Rates of line 09 in metropolitan France.
PARTICULAR_RATES = (2.1,)

#: CA3 operation -> CA12 line of an operation without VAT.
UNTAXED_LINES: dict[str, str] = {
	LINE_E1: "02",
	LINE_E2: "03",
	LINE_E3: "3A",
	LINE_F2: "04",
	LINE_F6: "01",
}

#: CA3 operation -> CA12 line of a purchase whose VAT the buyer owes.
REVERSE_CHARGE_LINES: dict[str, str] = {
	LINE_A2: LINE_13,
	LINE_A3: "AC",
	LINE_B4: "AB",
	# no line of its own: see OUTSIDE_FORM_OPERATIONS
	LINE_B2: LINE_13,
	LINE_A4: LINE_13,
}

#: Operations the form has no line for. An importer must file a CA3 (CGI, art. 287).
OUTSIDE_FORM_OPERATIONS = (LINE_B2, LINE_A4)

#: CA3 line -> CA12 line of the deductible VAT.
DEDUCTIBLE_LINES: dict[str, str] = {LINE_19: "23", LINE_20: "20", LINE_21: LINE_25}

#: CA3 line -> CA12 line of a late entry. A deduction left out of an earlier return is on line 25.
LATE_LINES: dict[str, str] = {
	"08": "5A",
	"09": "06",
	"9B": "6C",
	"T6": LINE_PARTICULAR_RATE,
	LINE_15: LINE_18,
	LINE_19: LINE_25,
	LINE_20: LINE_25,
	LINE_21: LINE_25,
}


def evaluate_ca12(context: frappe._dict) -> frappe._dict:
	"""The CA12 counterpart of :func:`erpnext.regional.france.vat_lines.evaluate_return`.

	``context`` also carries ``instalments``, the amount of line 30. The result also has
	``outside_form``: the VAT of the operations the form has no line for.
	"""
	form = get_form(FORM_CA12, context.get("period_end"))
	acc = _Accumulator()
	outside_form = 0.0

	for row in context.get("collected") or []:
		outside_form += _add_collected_row(acc, frappe._dict(row), form)
	for row in context.get("deductible") or []:
		_add_deductible_row(acc, frappe._dict(row))
	for row in context.get("untaxed_purchases") or []:
		if line := UNTAXED_PURCHASE_LINES.get(row.get("classification")):
			acc.add(UNTAXED_LINES[line], base=flt(row.get("taxable_amount")))
	if context.get("instalments"):
		acc.add(LINE_INSTALMENTS, tax=flt(context.instalments))

	inputs, unmapped = get_inputs(form, acc, context.get("manual"))
	lines = CA12_RETURN_LINES
	inputs[lines.credit_in] = flt(inputs.get(lines.credit_in)) + flt(context.get("credit_carried_in"))
	inputs[lines.refund] = flt(inputs.get(lines.refund)) + flt(context.get("refund_requested"))
	return frappe._dict(
		form=form,
		lines=lines,
		amounts=form.evaluate(inputs, additions={lines.tax_due: unmapped[1]}),
		unmapped=unmapped,
		outside_form=flt(outside_form, 2),
	)


def get_due_date(period_end):
	"""Second working day after 1 May for a closing on 31 December, else three months after it."""
	period_end = getdate(period_end)
	if (period_end.month, period_end.day) != (12, 31):
		return getdate(get_last_day(add_months(period_end, 3)))

	day, working_days = period_end.replace(year=period_end.year + 1, month=5, day=1), 0
	while working_days < 2:
		day += timedelta(days=1)
		working_days += day.weekday() < 5
	return day


def _add_collected_row(acc: _Accumulator, row: frappe._dict, form: Form) -> float:
	"""Place one collected row; returns its VAT when the form has no line for the operation."""
	base, tax = flt(row.get("taxable_amount")), flt(row.get("tax_amount"))
	if not base and not tax:
		return 0.0

	operation = resolve_operation_line(
		row.get("classification"), bool(row.get("autoliquidation")), row.get("account_number")
	)
	if operation in EXONERATED_OPERATION_LINES:
		# no line regularises a base: a credit note takes it off its own line
		acc.add(UNTAXED_LINES[operation], base=base)
		if tax:
			acc.add(LINE_UNMAPPED, tax=tax)
		return 0.0

	line = _get_taxed_line(operation, row.get("tax_rate"), form)
	if line == LINE_UNMAPPED:
		acc.add(LINE_UNMAPPED, base=base, tax=tax)
	elif row.get("credit_note"):
		acc.add(LINE_25, tax=-tax)
	else:
		acc.add(line, base=base, tax=tax)
	return tax if operation in OUTSIDE_FORM_OPERATIONS else 0.0


def _get_taxed_line(operation: str, tax_rate, form: Form) -> str:
	if operation != LINE_A1:
		return REVERSE_CHARGE_LINES.get(operation, LINE_UNMAPPED)
	rate = round(flt(tax_rate), 2)
	if rate in PARTICULAR_RATES:
		return LINE_PARTICULAR_RATE
	return form.rate_lines().get(rate, LINE_UNMAPPED)


def _add_deductible_row(acc: _Accumulator, row: frappe._dict) -> None:
	tax = flt(row.get("tax_amount"))
	if not tax:
		return
	if row.get("credit_note"):
		acc.add(LINE_18, tax=-tax)
		return
	line = row.get("line_code") or resolve_deductible_line(row.get("account_number"))
	acc.add(DEDUCTIBLE_LINES[line], tax=tax)
